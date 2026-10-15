#!/usr/bin/env python3
"""Private local export of blinded reviewer ratings and manuscript-ready draft summaries.

Never place --sealed-map or output under the static website or Spin-served paths.
Sealed map JSON: {"trials":{"opaque_trial_id":{"left_system":"direct",
 "right_system":"cosci","system":"direct","source_systems":{"X":"direct",...}}}}
Unknown or missing mappings remain BLINDED; no identity is guessed.
"""
from __future__ import annotations
import argparse, collections, csv, json, os, statistics
from pathlib import Path

METRICS = ("novelty", "soundness", "mechanism_support", "specificity", "falsifiability", "feasibility", "evidence_support")

def write_csv(path, fields, rows):
    with path.open("x", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

def bar_svg(data: dict[str, float], title: str, y_label: str) -> str:
    items = sorted(data.items())
    width, height = 860, 120 + 65*len(items)
    upper = max([1.0, *[float(y) for _,y in items]])
    out=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{title}">',
         '<rect width="100%" height="100%" fill="white"/>',
         f'<text x="26" y="30" font-family="sans-serif" font-size="20" fill="#1b3047">{title}</text>',
         f'<text x="26" y="55" font-family="sans-serif" font-size="12" fill="#536779">{y_label}</text>']
    import html
    for i,(label,value) in enumerate(items):
        y=78+i*65
        bar_w=520*float(value)/upper
        out.extend([f'<text x="26" y="{y+16}" font-family="sans-serif" font-size="15" fill="#1b3047">{html.escape(label)}</text>',
                    f'<rect x="210" y="{y}" width="{bar_w:.1f}" height="27" rx="4" fill="#24658d"/>',
                    f'<text x="{222+bar_w:.1f}" y="{y+19}" font-family="sans-serif" font-size="14" fill="#1b3047">{value:.2f}</text>'])
    out.append('</svg>')
    return '\n'.join(out)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--sealed-map", type=Path, help="Optional PRIVATE trial-to-system mapping")
    p.add_argument("--output", required=True, type=Path)
    args=p.parse_args()
    os.umask(0o077)
    args.output.mkdir(parents=True,exist_ok=False,mode=0o700)
    sealed=json.loads(args.sealed_map.read_text())['trials'] if args.sealed_map else {}
    pair_rows=[]; sim_rows=[]; rating_rows=[]; attribution_rows=[]
    seen=set()
    files=sorted((args.root/'responses').glob('*/*.json'))
    for f in files:
        obj=json.loads(f.read_text(encoding='utf-8'))
        assert obj['schema']=='merit-human-review-v1'
        key=(obj['reviewer_key'],obj['trial_id'])
        assert key not in seen, 'Duplicate reviewer/trial'
        seen.add(key)
        mapping=sealed.get(obj['trial_id'],{})
        r={'reviewer_key':obj['reviewer_key'], 'trial_id':obj['trial_id'], 'task_id':obj['task_id']}
        a=obj['answers']
        if obj['kind']=='pair':
            pref=a['preferred']
            system=mapping.get(pref+'_system','unknown') if pref in ('left','right') else pref
            pair_rows.append({**r,'left_system':mapping.get('left_system','unknown'),'right_system':mapping.get('right_system','unknown'),'preferred_system':system,'reason':a['reason']})
            sim_rows.append({**r,'left_system':mapping.get('left_system','unknown'),'right_system':mapping.get('right_system','unknown'),'similarity':a['similarity']})
        elif obj['kind']=='single':
            for metric in METRICS:
                rating_rows.append({**r,'system':mapping.get('system','unknown'),'metric':metric,'rating':a[metric], 'tractable':a['computationally_tractable']})
        elif obj['kind']=='attribution':
            m=mapping.get('source_systems',{})
            for source in a['contributing_sources']:
                attribution_rows.append({**r,'source_blind_id':source,'source_system':m.get(source,'unknown')})
    write_csv(args.output/'pairwise_quality.csv',['reviewer_key','trial_id','task_id','left_system','right_system','preferred_system','reason'],pair_rows)
    write_csv(args.output/'theme_similarity.csv',['reviewer_key','trial_id','task_id','left_system','right_system','similarity'],sim_rows)
    write_csv(args.output/'likert_long.csv',['reviewer_key','trial_id','task_id','system','metric','rating','tractable'],rating_rows)
    write_csv(args.output/'synthesis_attribution.csv',['reviewer_key','trial_id','task_id','source_blind_id','source_system'],attribution_rows)
    wins=collections.Counter(r['preferred_system'] for r in pair_rows if r['preferred_system'] not in ('tie','neither'))
    n=collections.Counter(r['system'] for r in rating_rows if r['system']!='unknown')
    grouped=collections.defaultdict(list)
    for r in rating_rows:
        if r['system']!='unknown':grouped[(r['system'],r['metric'])].append(int(r['rating']))
    summary=[{'system':s,'metric':m,'n_ratings':len(v),'mean_rating':round(statistics.mean(v),3)} for (s,m),v in sorted(grouped.items())]
    write_csv(args.output/'likert_summary.csv',['system','metric','n_ratings','mean_rating'],summary)
    (args.output/'figure_pairwise_wins.svg').write_text(bar_svg(dict(wins),'Pairwise quality preferences','Descriptive preference counts; not adjusted for ties or task clustering'))
    overall=collections.defaultdict(list)
    for (system,metric),values in grouped.items():
        overall[system].extend(values)
    if overall:
        (args.output/'figure_likert_means.svg').write_text(bar_svg({k:statistics.mean(v) for k,v in overall.items()},'Mean human Likert ratings','Exploratory unweighted means; task/reviewer CIs still required'))
    (args.output/'summary.json').write_text(json.dumps({'total_submissions':len(seen),'pairwise_quality':len(pair_rows),'theme_similarity':len(sim_rows),'likert_metric_ratings':len(rating_rows),'attribution_selections':len(attribution_rows),'identity_map_supplied':bool(args.sealed_map),'note':'Descriptive only: do not interpret independent ratings as independent experimental tasks. Pilot/synthetic data must be excluded from paper.'},indent=2)+'\n')
    print('OUTPUT',args.output)
    print('SUBMISSIONS',len(seen),'PAIRWISE',len(pair_rows),'LIKERT_ROWS',len(rating_rows),'ATTRIBUTIONS',len(attribution_rows))

if __name__=='__main__':main()
