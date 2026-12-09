from collections import Counter,defaultdict
import hashlib,json,os,sqlite3
from pathlib import Path
from . import rubrics
from .storage import encoded,answers

def ordinal_alpha(units):
    paired=[list(values) for values in units if len(values)>=2]
    counts=Counter(value for values in paired for value in values)
    n=sum(counts.values())
    if n<2:
        return dict(
            alpha=None,status='no_paired_scores',
            paired_outputs=len(paired)
        )
    categories=sorted(counts)
    distance={}
    for a in categories:
        for b in categories:
            distance[a,b]=(
                sum(
                    counts[c] for c in categories
                    if min(a,b)<=c<=max(a,b)
                )-(counts[a]+counts[b])/2
            )**2 if a!=b else 0
    observed=sum(
        sum(
            distance[a,b]
            for i,a in enumerate(values)
            for j,b in enumerate(values) if i!=j
        )/(len(values)-1)
        for values in paired
    )
    expected=sum(
        counts[a]*counts[b]*distance[a,b]
        for a in categories for b in categories
    )
    if expected==0:
        return dict(
            alpha=None,status='no_rating_variation',
            paired_outputs=len(paired)
        )
    return dict(
        alpha=1-observed*(n-1)/expected,
        status='computed',paired_outputs=len(paired)
    )

def report(database):
    db=sqlite3.connect(
        Path(database).resolve().as_uri()+'?mode=ro',uri=True
    )
    try:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        items=db.execute(
            'SELECT id FROM items WHERE rubric=?',(rubrics.VERSION,)
        ).fetchall()
        columns={r[1] for r in db.execute('PRAGMA table_info(claims)')}
        version=(
            'COALESCE(c.rubric_snapshot,i.rubric)'
            if 'rubric_snapshot' in columns else 'i.rubric'
        )
        rows=db.execute(
            'SELECT i.id,c.reviewer,c.payload,c.payload_sha,'+version+
            " FROM claims c JOIN items i ON i.id=c.item "
            "WHERE c.state='submitted'"
        ).fetchall()
    finally:
        db.close()
    values={metric:defaultdict(dict) for metric in rubrics.METRICS}
    reviewers=set()
    submitted=0
    for item,reviewer,text,pin,version in rows:
        if version!=rubrics.VERSION:
            continue
        payload=json.loads(text)
        if hashlib.sha256(encoded(payload).encode()).hexdigest()!=pin:
            raise ValueError('SUBMITTED_PAYLOAD_CHANGED')
        rubrics.validate(version,payload,answers,final=True)
        reviewers.add(reviewer)
        submitted+=1
        for metric in rubrics.METRICS:
            score=payload['ratings'][metric]
            if score is not None:
                if reviewer in values[metric][item]:
                    raise ValueError('DUPLICATE_REVIEWER_ITEM_RATING')
                values[metric][item][reviewer]=score
    criteria={}
    for metric in rubrics.METRICS:
        units=[list(values[metric][item].values()) for (item,) in items]
        result=ordinal_alpha(units)
        assessed=sum(map(len,units))
        result.update(
            assessed_ratings=assessed,
            cannot_assess=submitted-assessed,
            published_outputs=len(items)
        )
        criteria[metric]=result
    return dict(
        schema='merit-agreement-v95',rubric=rubrics.VERSION,
        published_outputs=len(items),submitted_reviews=submitted,
        reviewers_with_submissions=len(reviewers),criteria=criteria
    )

if __name__=='__main__':
    root=Path(os.environ.get(
        'MERIT_REVIEW_STATE_ROOT','/gateway/runs/review-v54'
    ))
    print(json.dumps(
        report(root/'study.sqlite'),indent=2,allow_nan=False
    ))
