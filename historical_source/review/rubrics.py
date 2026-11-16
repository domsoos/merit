"""Versioned combined ratings; original four-score reviews remain unchanged."""
import hashlib
import json

VERSION='naacl-demo-v2'
EXTRA=(
    ('paper_relevance','Literature relevance','1: mostly unrelated · 3: mixed or indirect relevance · 5: clearly relevant mechanisms, constraints or context'),
    ('evidence_support','Use of evidence','1: unsupported or misrepresented citations · 3: partial support · 5: faithful support for cited statements and motivation; analogies and predictions labelled honestly'),
)
METRICS=('relevance','mechanistic_specificity','plausibility','falsifiability')+tuple(row[0] for row in EXTRA)
RUBRIC=dict(version=VERSION,unit='hypothesis_and_frozen_evidence_pack',metrics=METRICS,
    scales=dict(min=1,max=5,cannot_assess=True),extra=EXTRA,
    note='Mechanistic analogies can motivate new materials. Proposed properties and novelty remain unverified.')

def register(db):
    text=json.dumps(RUBRIC,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    digest=hashlib.sha256(text.encode()).hexdigest()
    db.execute('CREATE TABLE IF NOT EXISTS review_rubrics(version TEXT PRIMARY KEY,schema_sha256 TEXT NOT NULL,schema_json TEXT NOT NULL)')
    row=db.execute('SELECT schema_sha256,schema_json FROM review_rubrics WHERE version=?',(VERSION,)).fetchone()
    if row is None:
        db.execute('INSERT OR IGNORE INTO review_rubrics VALUES (?,?,?)',(VERSION,digest,text))
    row=db.execute('SELECT schema_sha256,schema_json FROM review_rubrics WHERE version=?',(VERSION,)).fetchone()
    if row!=(digest,text):
        raise ValueError('IMMUTABLE_RUBRIC_CHANGED')

def validate(version,value,legacy,final=False):
    if version=='naacl-demo-v1':
        return legacy(value,final=final)
    if version!=VERSION:
        raise ValueError('UNKNOWN_REVIEW_RUBRIC_VERSION')
    if not isinstance(value,dict) or set(value)!={'ratings','cannot_assess','comment'}:
        raise ValueError('INVALID_REVIEW_FIELDS')
    ratings,reasons,comment=value['ratings'],value['cannot_assess'],value['comment']
    if not isinstance(ratings,dict) or set(ratings)!=set(METRICS):
        raise ValueError('SIX_COMBINED_RATINGS_REQUIRED')
    if not isinstance(reasons,dict) or not set(reasons).issubset(METRICS):
        raise ValueError('INVALID_CANNOT_ASSESS_REASON')
    if any(not isinstance(v,str) or len(v)>300 for v in reasons.values()):
        raise ValueError('INVALID_CANNOT_ASSESS_REASON')
    for key,score in ratings.items():
        if score is not None and (type(score) is not int or not 1<=score<=5):
            raise ValueError('INVALID_SCORE')
        if final and score is None and not reasons.get(key,'').strip():
            raise ValueError('EXPLAIN_CANNOT_ASSESS')
        if score is not None and reasons.get(key,'').strip():
            raise ValueError('SCORE_AND_ABSTENTION_CONFLICT')
    if not isinstance(comment,str) or len(comment)>1500:
        raise ValueError('COMMENT_TOO_LONG')
    return value
