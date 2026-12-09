"""CPU engineering check of the actual native brief, Community prompts and routing."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import time

stage, scratch = map(Path,sys.argv[1:])
sys.path.insert(0,str(stage))
sys.path.insert(0,str(stage/'semantic_grounding_v37'))
from contracts import NOVELTY_POLICY, stages
from community_prompts import prompt
from materials_brief import native_request
from route_loop_v37 import resolve_route

goal='ENGINEERING FIXTURE: preserve a material target and its evaluation conditions.'
class Helper:
    @staticmethod
    def native_request(goal,evidence):
        return {'goal':goal,'systems':['direct','cosci','robin','sakana'],
                'metadata':{'evidence_pack':evidence}}
request=native_request(Helper,goal,'FROZEN ENGINEERING EVIDENCE')
assert request['goal'].startswith(goal)
assert request['metadata']['scientist_question']==goal
assert request['metadata']['novelty_policy']==NOVELTY_POLICY
assert request['metadata']['evidence_pack']=='FROZEN ENGINEERING EVIDENCE'
assert request['goal'].index('1. A previously unreported material') < request['goal'].index('2. A known material') < request['goal'].index('3. An experimentally characterized material')
for level in ('C0','C1','C2','C3','C4'):
    for item in stages(level):
        _,text=prompt(item['kind'],item['actor'],goal,{}, {}, [],'fixture',{},())
        policy=json.loads(text)['context']['novelty_policy']
        assert policy==NOVELTY_POLICY and policy['priority_order']==['N1','N2','N3']
    print(level+'_ALL_COORDINATION_PROMPTS_HAVE_NOVELTY_POLICY=PASS')
print('NATIVE_REQUEST_NOVELTY_BRIEF_AND_FROZEN_EVIDENCE=PASS')

original={'topic_queries':['first query']}
seen=[]
def retrieve(**data):
    assert data['goal']==goal
    seen.append(data['queries'])
    return [{'topic_id':123,'topic_name':'ENGINEERING FIXTURE'}]
def review(**data):
    return ({'accepted':False,'refined_topic_queries':['reviewer refined query']}
            if len(seen)==1 else {'accepted':True})
def gate(value,**options):
    if not value['accepted']:
        raise RuntimeError('MESH_ROUTE_REVIEW_INSUFFICIENT')
    return [{'topic_id':123}]
with tempfile.TemporaryDirectory(prefix='novelty-route-cpu-',dir=scratch) as root:
    args=dict(goal=goal,plan=copy.deepcopy(original),retrieve=retrieve,review=review,
              require_accepted=gate,deadline=time.monotonic()+30)
    result=resolve_route(**args,run_dir=Path(root))
    assert result.accepted and result.rounds==2
    assert seen==[['first query'],['reviewer refined query']]
    assert original=={'topic_queries':['first query']}
    retry=Path(root)/'exhausted';retry.mkdir()
    result=resolve_route(**dict(args,run_dir=retry,
        review=lambda **_: {'accepted':False,'refined_topic_queries':[]}))
    assert result.state=='NEEDS_CLARIFICATION' and not result.accepted
print('REVIEWER_DRIVEN_REFINEMENT_AND_NORMAL_INSUFFICIENCY=PASS')
print('BATCH_3_CPU_CHECK=PASS; FIXTURES_ONLY; MODEL_CALLS=0; JOBS_SUBMITTED=0')
