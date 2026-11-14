"""Bound Sakana response size and request its existing fields as structured JSON."""
import hashlib
import json
from pathlib import Path

CAPS={'draft_roots':4096,'expand':3072,'score_root':1536,'score_child':1536,'final_select':1536}
RULE='Keep the required JSON fields. Use at most 220 words per hypothesis, with concrete composition, mechanism, predicted outcome and falsification test. Keep score critiques and final-selection reasoning within 120 words. Preserve the question constraints and evidence limitations.'


def obj(properties,required=None):
    return dict(type='object',properties=properties,required=list(properties) if required is None else required,additionalProperties=False)


def schema(stage,active):
    text=dict(type='string',minLength=1)
    hypothesis=obj({k:text for k in ('title','hypothesis','mechanism','predicted_outcome','falsification_test','rationale')})
    if stage=='draft_roots':return obj(dict(drafts=dict(type='array',items=hypothesis,minItems=2,maxItems=2)))
    if stage=='expand':
        hypothesis['properties']['change_summary']=text
        return hypothesis
    if stage in {'score_root','score_child'}:
        fields={k:dict(type='number',minimum=0,maximum=10) for k in ('grounding','plausibility','mechanism','specificity','falsifiability','novelty','experimental_value','overall')}
        return obj(dict(fields,critique=text))
    if stage!='final_select':raise ValueError('UNKNOWN_SAKANA_STAGE')
    path=Path(active['output'])/'tree.partial.json'
    if path.is_symlink():raise ValueError('SAKANA_TREE_SYMLINK')
    nodes=json.loads(path.read_text())['nodes']
    finalists=sorted(nodes,key=lambda n:(float(n['score']['overall']),-n['depth']),reverse=True)[:5]
    return obj(dict(winner_id=dict(type='string',enum=[n['node_id'] for n in finalists]),reasoning=text))


def install_policy(engine,active):
    original=engine._merit_request_v29
    engine.__merit_policy_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    def prepare(kwargs):
        kwargs=dict(kwargs);stage=kwargs['stage']
        kwargs['max_tokens']=min(kwargs['max_tokens'],CAPS[stage])
        kwargs['messages']=[dict(m) for m in kwargs['messages']]+[dict(role='user',content=RULE)]
        active['format']=dict(type='json_schema',json_schema=dict(name='sakana_'+stage,strict=True,schema=schema(stage,active)))
        return kwargs
    def request(cls,url,**kwargs):
        value=json.loads(kwargs['data']);value['response_format']=active['format']
        kwargs['data']=json.dumps(value,ensure_ascii=False,allow_nan=False).encode()
        result=original(cls,url,**kwargs)
        if json.loads(result.data).get('response_format')!=active['format']:raise ValueError('SAKANA_STRUCTURED_FORMAT_CHANGED')
        return result
    engine._merit_request_v29=request
    return prepare


def check_progress(runtime):
    import ast,json,tempfile,types
    tree=ast.parse((Path(runtime)/'worker/science_recovery_v37.py').read_text())
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='ScienceSession')
    fn=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='progress')
    scope=dict(Path=Path);exec(compile(ast.Module(body=[fn],type_ignores=[]),'actual-recovery-progress','exec'),scope)
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);(root/'progress.json').write_text(json.dumps(dict(stage='DRAFT_ROOTS',completed_calls=0,total_calls=16)))
        events=[];s=types.SimpleNamespace(environment=dict(MERIT_NATIVE_REUSE_V58='CPU_FIXTURE',MERIT_SAKANA_CHECKPOINT_V58=td),scratch=root/'absent',publish=lambda phase,**fields:events.append((phase,fields)))
        scope['progress'](s)
        assert events[0][0]=='NATIVE_RUNNING' and events[0][1]['native_completed']==3
    print('ACTUAL_RECOVERY_PROGRESS=PASS; SYNTHETIC_ONLY')
