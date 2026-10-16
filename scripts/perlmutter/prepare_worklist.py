#!/usr/bin/env python3
"""Interleave the 1367 generation tasks by discipline, preserving their source checksums."""
import argparse
import collections
import csv
import hashlib
import json
import os
from pathlib import Path

os.umask(0o077)
ap = argparse.ArgumentParser()
ap.add_argument('--batch', type=Path, required=True)
ap.add_argument('--out', type=Path, required=True)
a = ap.parse_args()
source = a.batch / 'private_manifest.csv'
assert source.is_file()
original = list(csv.DictReader(source.open(newline='', encoding='utf-8')))
assert len(original) == 1367
buckets = collections.defaultdict(collections.deque)
for row in original:
    buckets[row['discipline']].append(row)
assert len(buckets) == 12
ordered = []
while any(buckets.values()):
    for name in sorted(buckets):
        if buckets[name]:
            ordered.append(buckets[name].popleft())
assert len(ordered) == 1367
assert len({r['sample_id'] for r in ordered}) == len(ordered)
assert not a.out.exists(), 'Refusing to overwrite a previous experiment plan'
a.out.mkdir(parents=True, mode=0o700)
worklist = a.out / 'worklist.csv'
with worklist.open('x', newline='', encoding='utf-8') as handle:
    writer = csv.DictWriter(handle, fieldnames=ordered[0].keys())
    writer.writeheader()
    writer.writerows(ordered)
sha = hashlib.sha256(worklist.read_bytes()).hexdigest()
summary = {
    'protocol': 'full_researchbench_question_only_native_v1',
    'number_of_tasks': len(ordered),
    'number_of_disciplines': len(buckets),
    'counts_by_discipline': dict(sorted(collections.Counter(r['discipline'] for r in ordered).items())),
    'worklist_sha256': sha,
    'source_manifest_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
    'question_only': True,
    'communication_ablation_included': False,
}
(a.out / 'plan.json').write_text(json.dumps(summary, indent=2) + '\n')
(a.out / 'results').mkdir(mode=0o700)
(a.out / 'allocations').mkdir(mode=0o700)
(a.out / 'logs').mkdir(mode=0o700)
print('PLAN_READY=YES TASKS=1367 DISCIPLINES=12')
print('WORKLIST=', worklist)
print('WORKLIST_SHA256=', sha)
print('INTERLEAVED_DISCIPLINES=YES')
print('JOBS_SUBMITTED=NO')
