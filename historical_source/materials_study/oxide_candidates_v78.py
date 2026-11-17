"""Select unreviewed saved oxide candidates; assign no scientific evidence roles."""
import hashlib,html,json,re
from pathlib import Path

def sha(raw):return hashlib.sha256(raw).hexdigest()
def read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>32*1024*1024:
        raise ValueError('BOUNDED_SAVED_ARTIFACT_REQUIRED:'+path.name)
    return path.read_bytes()
def canonical(x):return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def score(paper):
    title=html.unescape(re.sub('<[^>]*>','',str(paper.get('title') or ''))).lower()
    abstract=str(paper.get('abstract') or '').lower();text=title+' '+abstract
    thermal=any(w in text for w in ('thermal conductivity','heat transport','phonon'))
    oxide=bool(re.search(r'\boxides?\b',text)) or any(w in title for w in ('pyrochlore','titanate','zirconate','niobate'))
    mechanism=any(w in text for w in ('anharmonic','rattl','phonon scatter','lone pair','diffuson','oxygen vacanc','localized vibrat'))
    title_oxide=bool(re.search(r'\boxides?\b',title)) or any(w in title for w in ('pyrochlore','titanate','zirconate','niobate'))
    return (4*title_oxide+2*mechanism+thermal) if thermal and oxide and abstract else 0
def discover(root,question):
    case=Path(root)/'cases/q3_oxide_low_kl';saved=case/'retrieval-attempts/61407068/grounding'
    catalog=read(saved/'catalog_candidates.json');pool=json.loads(catalog)['papers']
    prior={};reviewed=set()
    for folder in sorted((case/'retrieval-attempts').glob('*/grounding')):
        for name in ('paper_grounding_result.json','merged_review.json'):
            p=folder/name
            if not p.is_file():continue
            raw=read(p);value=json.loads(raw);prior[str(p)]=sha(raw)
            if value.get('claim') not in (None,question):raise ValueError('SAVED_REVIEW_QUESTION_CHANGED')
            rows=(value.get('review') or {}).get('reviews') if name=='paper_grounding_result.json' else value.get('reviews')
            reviewed.update(int(row['work_id']) for row in rows or [])
    chosen=[];seen=set()
    for rank,p in enumerate(pool):
        identifier=int(p['work_id']);points=score(p)
        if identifier in reviewed or identifier in seen or not points:continue
        seen.add(identifier);chosen.append((points,rank,p))
    chosen.sort(key=lambda x:(-x[0],x[1]))
    papers=[p for _,_,p in chosen[:32]]
    if not papers:raise ValueError('NO_UNREVIEWED_OXIDE_CANDIDATES')
    return dict(schema='merit-oxide-candidate-recovery-v78',question=question,
        catalog=str(saved/'catalog_candidates.json'),catalog_sha256=sha(catalog),
        prior_review_sha256=prior,previously_reviewed=len(reviewed),candidate_hits=len(chosen),papers=papers,
        policy='Unreviewed saved catalog candidates; oxide titles then mechanism keywords then original catalog order; max32; fresh Qwen rerank; original scientific reviewers and coverage checks.',
        recent_quota_applied=False,source_roles_assigned=False)
def check(plan,question):
    if plan['schema']!='merit-oxide-candidate-recovery-v78' or plan['question']!=question:
        raise ValueError('CANDIDATE_PLAN_QUESTION_CHANGED')
    raw=read(Path(plan['catalog']))
    if sha(raw)!=plan['catalog_sha256']:raise ValueError('SAVED_CATALOG_CHANGED')
    by_id={int(p['work_id']):p for p in json.loads(raw)['papers']}
    for p in plan['papers']:
        if canonical(p)!=canonical(by_id[int(p['work_id'])]):raise ValueError('CANDIDATE_SOURCE_CHANGED')
    for name,pin in plan['prior_review_sha256'].items():
        if sha(read(Path(name)))!=pin:raise ValueError('PRIOR_REVIEW_CHANGED')
    ids=[int(p['work_id']) for p in plan['papers']]
    if len(ids)!=len(set(ids)) or not 1<=len(ids)<=32:raise ValueError('EXACT_CANDIDATE_SET_REQUIRED')
    return plan['papers']
