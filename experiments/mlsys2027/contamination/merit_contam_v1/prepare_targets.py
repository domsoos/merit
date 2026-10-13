#!/usr/bin/env python3
"""Prepare ResearchBench *evaluation-only* contamination probes; never model prompts.

Only text of an actual target-paper abstract counts as a paper-text probe. Gold
hypotheses are useful additional probes, but are not equivalent to pretraining
membership of the target paper. All rows are unlabeled by design.
"""
import argparse
import hashlib
import json
from pathlib import Path


def digest(s):
    return hashlib.sha256(s.encode('utf-8')).hexdigest()


def doi_key(s):
    return str(s or '').strip().lower().removeprefix('https://doi.org/').removeprefix('http://doi.org/').removeprefix('doi:')


def read_jsonl(path):
    with Path(path).open(encoding='utf-8') as file:
        for n, line in enumerate(file, 1):
            if line.strip():
                try:
                    value = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f'{path}:{n}: invalid JSON: {exc}') from exc
                if not isinstance(value, dict):
                    raise ValueError(f'{path}:{n}: expected object')
                yield value


def string_field(row, fields):
    for key in fields:
        s = row.get(key)
        if isinstance(s, str) and len(s.strip()) > 35:
            return s.strip(), key
    return None, None


def prepare(generation, papers, discipline):
    targets = list(read_jsonl(generation))
    if papers is not None:
        papers_by_doi = {doi_key(x.get('doi')): x for x in read_jsonl(papers) if doi_key(x.get('doi'))}
    else:
        papers_by_doi = {}
    rows = []
    audit = []
    for task in targets:
        if discipline and task.get('discipline') != discipline:
            continue
        sample_id = str(task.get('sample_id') or '')
        doi = doi_key(task.get('doi'))
        if not sample_id or not doi:
            raise ValueError(f'missing sample_id or DOI: {sample_id!r} {doi!r}')
        paper = papers_by_doi.get(doi)
        paper_text, paper_field = string_field(paper or {}, ['abstract', 'abstract_text', 'paper_abstract', 'abstract_clean', 'abstract_plaintext'])
        audit.append({'sample_id': sample_id, 'doi': doi, 'paper_match': paper is not None,
                      'paper_text_field': paper_field, 'abstract_available': paper_text is not None})
        if paper_text:
            rows.append({'id': sample_id + '/paper_abstract', 'sample_id': sample_id,
                         'doi': doi, 'kind': 'paper_abstract', 'source_field': paper_field,
                         'text': paper_text, 'sha256': digest(paper_text),
                         'membership_label': None, 'label_status': 'UNKNOWN'})
        gold, field = string_field(task, ['gold_hypothesis', 'fine_grained_hypothesis'])
        if gold:
            rows.append({'id': sample_id + '/gold_hypothesis', 'sample_id': sample_id,
                         'doi': doi, 'kind': 'gold_hypothesis_proxy', 'source_field': field,
                         'text': gold, 'sha256': digest(gold),
                         'membership_label': None, 'label_status': 'UNKNOWN'})
    if not audit:
        raise ValueError('no tasks matched the requested discipline')
    return rows, audit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--generation', type=Path, required=True)
    ap.add_argument('--papers', type=Path, default=None)
    ap.add_argument('--discipline', default='Material Science')
    ap.add_argument('--output-dir', type=Path, required=True)
    args = ap.parse_args()
    if args.output_dir.exists():
        ap.error('output path exists; refusing to overwrite')
    rows, audit = prepare(args.generation, args.papers, args.discipline)
    args.output_dir.mkdir(parents=True)
    with (args.output_dir / 'target_probes_EVALUATION_ONLY.jsonl').open('w', encoding='utf-8') as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    (args.output_dir / 'audit.json').write_text(json.dumps({
        'status': 'PREPARED_NOT_SCORED', 'task_count': len(audit), 'probe_count': len(rows),
        'paper_abstract_count': sum(x['abstract_available'] for x in audit),
        'discipline': args.discipline, 'source_sha256': {
            str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (args.generation, args.papers) if p is not None},
        'tasks': audit,
        'warning': 'Evaluation-only: never give gold probes to MERIT generation or retrieval. No training labels available.'
    }, indent=2) + '\n', encoding='utf-8')
    print('PREPARED_TASKS=' + str(len(audit)))
    print('PREPARED_PROBES=' + str(len(rows)))
    print('PAPER_ABSTRACT_PROBES=' + str(sum(x['abstract_available'] for x in audit)))
    print('LABELS=UNKNOWN; NO_MEMBERSHIP_INFERENCE_PERFORMED')
    print('PROBES=' + str(args.output_dir / 'target_probes_EVALUATION_ONLY.jsonl'))


if __name__ == '__main__':
    main()
