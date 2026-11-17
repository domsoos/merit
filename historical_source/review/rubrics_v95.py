import copy,hashlib,json
from . import rubrics_v2 as old

VERSION='naacl-demo-v3'
EXTRA=old.EXTRA
METRICS=tuple(
    'novelty' if key=='falsifiability' else key
    for key in old.METRICS
)
NOVELTY_HINT=(
    '1: restates an established idea · '
    '3: a meaningful incremental extension · '
    '5: a clearly original mechanistic proposal. '
    'Judge against the supplied evidence and your expertise; '
    'this is not verified global priority.'
)
RUBRIC=copy.deepcopy(old.RUBRIC)
RUBRIC.update(
    version=VERSION,
    metrics=METRICS,
    novelty=dict(
        label='Novelty',
        hint=NOVELTY_HINT,
        anchors={
            '1':'Restates an established idea or reproduces the supplied evidence.',
            '2':'A minor variation on an established idea.',
            '3':'A meaningful but incremental extension or combination.',
            '4':'A clearly distinctive mechanism or material-design proposal.',
            '5':'A substantially original, concrete mechanistic proposal relative to the evidence and reviewer expertise.'
        }
    ),
    note=(
        'Assess novelty separately from plausibility and evidence support. '
        'A novelty rating does not establish global priority. '
        'Use Cannot assess when expertise or evidence is insufficient.'
    )
)

def serialized():
    return json.dumps(
        RUBRIC,sort_keys=True,separators=(',',':'),ensure_ascii=False
    )

def register(db):
    old.register(db)
    text=serialized()
    digest=hashlib.sha256(text.encode()).hexdigest()
    db.execute(
        'INSERT OR IGNORE INTO review_rubrics VALUES (?,?,?)',
        (VERSION,digest,text)
    )
    row=db.execute(
        'SELECT schema_sha256,schema_json FROM review_rubrics WHERE version=?',
        (VERSION,)
    ).fetchone()
    if row!=(digest,text):
        raise ValueError('IMMUTABLE_RUBRIC_CHANGED')

def validate(version,value,legacy,final=False):
    if version!=VERSION:
        return old.validate(version,value,legacy,final=final)
    if not isinstance(value,dict) or set(value)!={
        'ratings','cannot_assess','comment'
    }:
        raise ValueError('INVALID_REVIEW_FIELDS')
    ratings,reasons,comment=(
        value['ratings'],value['cannot_assess'],value['comment']
    )
    if not isinstance(ratings,dict) or set(ratings)!=set(METRICS):
        raise ValueError('SIX_V3_RATINGS_REQUIRED')
    if not isinstance(reasons,dict) or not set(reasons).issubset(METRICS):
        raise ValueError('INVALID_CANNOT_ASSESS_REASON')
    if any(not isinstance(v,str) or len(v)>300 for v in reasons.values()):
        raise ValueError('INVALID_CANNOT_ASSESS_REASON')
    for key,score in ratings.items():
        if score is not None and (
            type(score) is not int or not 1<=score<=5
        ):
            raise ValueError('INVALID_SCORE')
        if final and score is None and not reasons.get(key,'').strip():
            raise ValueError('EXPLAIN_CANNOT_ASSESS')
        if score is not None and reasons.get(key,'').strip():
            raise ValueError('SCORE_AND_ABSTENTION_CONFLICT')
    if not isinstance(comment,str) or len(comment)>1500:
        raise ValueError('COMMENT_TOO_LONG')
    return value
