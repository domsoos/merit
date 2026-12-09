#!/usr/bin/env python3
"""Forward-only original Min-K%++ 20% statistic on labeled/unlabeled target text.

This script MUST execute only inside an approved allocated GPU Slurm job.
No training-data membership claim is made by score alone.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path


def preflight(inputs):
    data = []
    with Path(inputs).open(encoding='utf-8') as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict) or not isinstance(row.get('text'), str) or len(row['text']) < 36:
                raise ValueError('each probe must have >=36 characters of text')
            if 'sha256' in row:
                actual = hashlib.sha256(row['text'].encode()).hexdigest()
                if row['sha256'] != actual:
                    raise ValueError('probe SHA256 mismatch')
            data.append(row)
    if not data:
        raise ValueError('no nonempty probes')
    return data


def minkpp_torch(logits, input_ids, ratio=0.20):
    """Matches Min-K%++ standardized log-probability statistic in authors' run.py."""
    import torch
    import torch.nn.functional as F
    if input_ids.shape[1] < 3:
        raise ValueError('too few tokens')
    lp = F.log_softmax(logits[0, :-1].float(), dim=-1)
    probs = lp.exp()
    target_ids = input_ids[0, 1:].view(-1, 1).to(lp.device)
    target_lp = lp.gather(-1, target_ids).squeeze(-1)
    mu = (probs * lp).sum(-1)
    var = ((probs * lp.square()).sum(-1) - mu.square()).clamp_min(1e-12)
    z = (target_lp - mu) / var.sqrt()
    k = max(1, int(z.numel() * ratio))
    result = torch.topk(z, k, largest=False).values.mean()
    return float(result.item()), float(target_lp.mean().item()), int(z.numel())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--inputs', type=Path, required=True)
    ap.add_argument('--model', type=Path, required=True)
    ap.add_argument('--revision', required=True)
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--max-length', type=int, default=512)
    ap.add_argument('--max-rows', type=int, default=3)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()
    rows = preflight(args.inputs)
    if not args.model.joinpath('config.json').is_file():
        ap.error('model checkpoint/config.json not found')
    if args.max_length < 32 or args.max_length > 1024:
        ap.error('max-length must be between 32 and 1024')
    if args.max_rows <= 0:
        ap.error('max-rows must be positive')
    if args.output.exists():
        ap.error('output already exists; refusing to overwrite')
    print('PROBES_FOUND=' + str(len(rows)))
    print('PROBES_TO_SCORE=' + str(min(len(rows), args.max_rows)))
    print('MODEL=' + str(args.model))
    print('REVISION_DECLARED=' + args.revision)
    if args.dry_run:
        print('DRY_RUN=TRUE; NO_MODEL_LOADED; NO_GPU_ALLOCATED')
        return

    import torch
    from transformers import AutoTokenizer, MuseGlimmerForConditionalGeneration
    if not torch.cuda.is_available():
        ap.error('CUDA is unavailable: do not run 30B scoring on a login node')
    if torch.cuda.device_count() < 2:
        ap.error('expected >=2 allocated GPUs for 30B checkpoint; refusing one-GPU attempt')
    tokenizer = AutoTokenizer.from_pretrained(str(args.model), local_files_only=True)
    model = MuseGlimmerForConditionalGeneration.from_pretrained(
        str(args.model), local_files_only=True, device_map='auto',
        dtype=torch.bfloat16, low_cpu_mem_usage=True, trust_remote_code=False
    )
    model.eval()
    input_device = model.get_input_embeddings().weight.device
    if input_device.type != 'cuda':
        ap.error('model input embedding was not placed on CUDA')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as out, torch.inference_mode():
        for item in rows[:args.max_rows]:
            toks = tokenizer(item['text'], return_tensors='pt', truncation=True,
                             max_length=args.max_length, add_special_tokens=True)
            ids = toks['input_ids'].to(input_device)
            outputs = model(input_ids=ids, use_cache=False)
            score, avg_logp, n = minkpp_torch(outputs.logits, ids)
            if not math.isfinite(score):
                raise ValueError('nonfinite Min-K++ score')
            result = {k: item.get(k) for k in ('id', 'sample_id', 'doi', 'kind', 'sha256')}
            result.update({'minkpp_20_score_higher_member_signal': score,
                           'avg_log_likelihood': avg_logp, 'scored_tokens': n,
                           'truncated': bool(len(tokenizer.encode(item['text'], add_special_tokens=True)) > args.max_length),
                           'model_path': str(args.model), 'model_revision_declared': args.revision,
                           'training_membership_established': False})
            out.write(json.dumps(result, ensure_ascii=False) + '\n')
            out.flush()
            print('SCORED=' + str(item.get('id')) + ' TOKENS=' + str(n))
            del outputs
    print('SCORING_DONE=' + str(args.output))
    print('WARNING=NO_MIA_LABEL_OR_CALIBRATION; SCORES_ARE_NOT_PROOF_OF_CONTAMINATION')


if __name__ == '__main__':
    main()
