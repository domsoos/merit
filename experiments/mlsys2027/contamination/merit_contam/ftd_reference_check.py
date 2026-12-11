#!/usr/bin/env python3
"""Safe CPU-only inspection of FTD bundled *labeled* score artifact.

No FDR claims, no sample cleaning; verify labels/features and compute AUC of
published Mink++_20% Prob statistic on labeled reference cases only.
"""
import argparse
import ast
import json
import math
from collections import Counter
from pathlib import Path

FEATURES = ('ppl', 'ppl/lowercase_ppl', 'ppl/zlib', 'grad', 'Min_20% Prob', 'Mink++_20% Prob')


class OnlyInf(ast.NodeTransformer):
    def visit_Name(self, node):
        if node.id == 'inf':
            return ast.copy_location(ast.Constant(value=1e100), node)
        raise ValueError(f'unsupported name in literal: {node.id}')


def load_safe_stats(path):
    data = Path(path).read_text(encoding='utf-8')
    if len(data) > 60 * 1024 * 1024:
        raise ValueError('refusing statistics file over 60MiB; inspect explicitly')
    # Their repository stores repr(list[dict]) rather than JSON.
    parsed = ast.parse(data, mode='eval')
    result = ast.literal_eval(OnlyInf().visit(parsed))
    if not isinstance(result, list):
        raise ValueError('expected a list of records')
    return result


def auc_rank(scores, labels):
    """AUROC using average ranks for ties; positives mean train-members."""
    if len(scores) != len(labels):
        raise ValueError('length mismatch')
    p = sum(x == 1 for x in labels)
    n = sum(x == 0 for x in labels)
    if not p or not n:
        return None
    ordered = sorted(zip(scores, labels), key=lambda x: x[0])
    rank_sum = 0.0
    i = 0
    while i < len(ordered):
        j = i + 1
        while j < len(ordered) and ordered[j][0] == ordered[i][0]:
            j += 1
        avg_rank = (i + 1 + j) / 2
        rank_sum += sum(label == 1 for _, label in ordered[i:j]) * avg_rank
        i = j
    return (rank_sum - p * (p + 1) / 2) / (p * n)


def inspect(records):
    labels = []
    scores = []
    features_complete = 0
    missing = Counter()
    for n, item in enumerate(records, 1):
        if not isinstance(item, dict) or not isinstance(item.get('pred'), dict):
            raise ValueError(f'invalid record {n}')
        for feat in FEATURES:
            if feat not in item['pred']:
                missing[feat] += 1
        if all(f in item['pred'] for f in FEATURES):
            features_complete += 1
        label = item.get('label')
        if label not in (0, 1):
            raise ValueError(f'missing/unexpected binary label on record {n}')
        labels.append(int(label))
        score = item['pred'].get('Mink++_20% Prob')
        if score is not None:
            if not isinstance(score, (float, int)) or not math.isfinite(score):
                raise ValueError(f'invalid Min-K++ score on record {n}')
        scores.append(score)
    # FTD uses NEGATIVE of Mink++ z-scores; reverse orientation to evaluate member detection.
    valid = [(float(-s), lab) for s, lab in zip(scores, labels) if s is not None]
    auc = auc_rank([x for x, _ in valid], [y for _, y in valid]) if valid else None
    return {'status': 'LABELED_REFERENCE_DIAGNOSTIC_ONLY', 'records': len(records),
            'label_counts': dict(Counter(labels)), 'complete_ftd_feature_records': features_complete,
            'missing_features': dict(missing), 'minkpp_member_auroc': auc,
            'minkpp_auc_orientation': 'higher = member; negated FTD Mink++_20% Prob',
            'fdr_validated': False, 'applies_to_glimmer': False}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--statistics', type=Path, required=True)
    ap.add_argument('--output', type=Path, required=True)
    args = ap.parse_args()
    if not args.statistics.is_file():
        ap.error(f'statistics file not found: {args.statistics}')
    if args.output.exists():
        ap.error('output exists; refusing to overwrite')
    report = inspect(load_safe_stats(args.statistics))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    print('SAVED=' + str(args.output))


if __name__ == '__main__':
    main()
