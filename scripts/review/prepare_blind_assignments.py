#!/usr/bin/env python3
"""Create blinded review trials from completed hypotheses; never load any gold text.

Input JSONL each row:
 {"task_id":"T", "research_question":"...", "candidates":{"direct":"...","cosci":"...","robin":"...","sakana":"..."}, "syntheses":{"c1":"...","c2":"..."}}
Reviewer IDs are pseudonyms also configured separately in the review-only token store.
Write only anonymized reviewer packets to Spin-shared CFS; sealed source mapping stays elsewhere.
"""
from __future__ import annotations
import argparse, hashlib, hmac, itertools, json, os, random, re
from pathlib import Path

SYSTEMS=['direct','cosci','robin','sakana']

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--hypotheses',required=True,type=Path)
    p.add_argument('--reviewers',required=True,type=Path)
    p.add_argument('--assignments-dir',required=True,type=Path)
    p.add_argument('--sealed-map',required=True,type=Path)
    p.add_argument('--max-tasks',type=int,default=8)
    args=p.parse_args()
    os.umask(0o077)
    salt_file=os.environ.get('MERIT_REVIEW_HMAC_SECRET_FILE','')
    secret=Path(salt_file).read_text().strip() if salt_file and Path(salt_file).is_file() else ''
    if len(secret)<32:raise SystemExit('Missing MERIT_REVIEW_HMAC_SECRET_FILE or short secret')
    reviewers=[s.strip() for s in args.reviewers.read_text().splitlines() if s.strip()]
    if len(set(reviewers))!=len(reviewers) or len(reviewers)<2:raise SystemExit('Need distinct reviewer IDs (at least two)')
    if not all(re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',s) for s in reviewers):raise SystemExit('Reviewer IDs must be pseudonyms')
    rows=[json.loads(line) for line in args.hypotheses.read_text(encoding='utf-8').splitlines() if line.strip()]
    if not rows or not 1<=args.max_tasks<=30:raise SystemExit('Invalid task count')
    rows=rows[:args.max_tasks]
    assert all(set(x['candidates'])==set(SYSTEMS) and {'c1','c2'}<=set(x['syntheses']) for x in rows)
    assert len({x['task_id'] for x in rows})==len(rows)
    if args.sealed_map.exists():raise SystemExit('Sealed mapping already exists: never overwrite')
    if not args.assignments_dir.is_dir():raise SystemExit('Missing authorized assignments directory')
    all_packets=[]; mappings={}; pairs=list(itertools.combinations(SYSTEMS,2))
    for ri,user in enumerate(reviewers):
        hashed=hmac.new(secret.encode(),user.encode(),hashlib.sha256).hexdigest()
        path=args.assignments_dir/(hashed+'.json')
        if path.exists():raise SystemExit(f'Existing assignment for reviewer {ri}; stop')
        trials=[]
        for ti,row in enumerate(rows):
            tid=row['task_id']; q=row['research_question']
            rng=random.Random(int(hashlib.sha256((secret+'|'+user+'|'+tid).encode()).hexdigest()[:16],16))
            systems=SYSTEMS[:];rng.shuffle(systems)
            label_systems=systems+['c1','c2']
            rng.shuffle(label_systems)
            labels={s:'H'+str(i+1) for i,s in enumerate(label_systems)}
            pair_assignments=[pairs[(ri*2+2*ti+j)%6] for j in range(2)]
            pair_assignments.append(('c1','c2'))
            for pi,(a,b) in enumerate(pair_assignments):
                if rng.randrange(2):a,b=b,a
                ca = row['candidates'][a] if a in row['candidates'] else row['syntheses'][a]
                cb = row['candidates'][b] if b in row['candidates'] else row['syntheses'][b]
                leftid=labels[a];rightid=labels[b]
                trialid=f'r{ri:02d}t{ti:02d}p{pi:02d}'
                trials.append({'trial_id':trialid,'kind':'pair','task_id':tid,'research_question':q,'left':{'id':leftid,'text':ca},'right':{'id':rightid,'text':cb}})
                mappings[trialid]={'left_system':a,'right_system':b,'task_id':tid}
            coverage = SYSTEMS + ['c1','c2']
            coverage_rng = random.Random(int(hashlib.sha256(
                (secret+'|coverage|'+tid).encode()
            ).hexdigest()[:16],16))
            coverage_rng.shuffle(coverage)
            rated = [coverage[(2*(ri%3)+k)%6] for k in range(4)]
            for si,sys in enumerate(rated):
                trialid=f'r{ri:02d}t{ti:02d}s{si:02d}'
                trials.append({'trial_id':trialid,'kind':'single','task_id':tid,'research_question':q,'hypothesis':{'id':labels[sys],'text':(row['candidates'][sys] if sys in row['candidates'] else row['syntheses'][sys])}})
                mappings[trialid]={'system':sys,'task_id':tid}
            if ti%2==ri%2:
                trialid=f'r{ri:02d}t{ti:02d}a00'
                sources=[{'id':labels[sys],'text':row['candidates'][sys]} for sys in systems]
                trials.append({'trial_id':trialid,'kind':'attribution','task_id':tid,'research_question':q,'synthesis':{'id':labels['c2'],'text':row['syntheses']['c2']},'sources':sources})
                mappings[trialid]={'source_systems':{labels[sys]:sys for sys in systems},'task_id':tid}
        all_packets.append((path,{'schema':'merit-human-review-v1','trials':trials}))
    args.sealed_map.parent.mkdir(parents=True,exist_ok=True)
    with args.sealed_map.open('x',encoding='utf-8') as f:
        json.dump({'trials':mappings},f,indent=2)
        f.write('\n')
    for path,packet in all_packets:
        with path.open('x',encoding='utf-8') as f:
            json.dump(packet,f,ensure_ascii=False)
            f.write('\n')
    print('REVIEWERS',len(reviewers),'TASKS',len(rows),'ASSIGNMENT_FILES',len(all_packets),'TRIALS',len(mappings),'SEALED_MAP_PRIVATE',args.sealed_map)
    print('IMPORTANT: Assignment packet contents are real study material, not source identities; only approved reviewers should access them.')

if __name__=='__main__':main()
