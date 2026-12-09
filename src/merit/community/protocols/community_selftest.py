"""CPU-only engineering fixtures. Never eligible as scientific results."""
import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile
import time


def check(source, scratch):
    sys.path.insert(0, str(Path(source).resolve()))
    from .community_engine import IntegrityFailure, run_community
    quote = 'Engineering fixture: lattice modes couple to the elastic response of a solid.'
    pack = {'claim':'ENGINEERING FIXTURE ONLY', 'papers':[{'work_id':1,
        'title':'SYNTHETIC TEST ONLY', 'abstract':quote,
        'evidence':{'role':'Inferential','stance':'supports', 'confidence':.8,
                    'source_excerpt_verified':True}}]}
    calls = []
    def invoke(**request):
        body = json.loads(request['user_prompt'])
        context, value = body['context'], copy.deepcopy(body['required_schema'])
        calls.append(context)
        if 'evidence_links' in value:
            value['evidence_links'] = [{'work_id':1,'statement':'Engineering fixture only.',
                                      'excerpt':quote,'relationship':'analogy'}]
        return {'model':request['model'], 'finish_reason':'stop',
                'content':json.dumps(value), 'usage':{'total_tokens':10}}
    scratch = Path(scratch)
    if not scratch.is_absolute() or not scratch.is_dir():
        raise ValueError('ABSOLUTE_SCRATCH_DIRECTORY_REQUIRED')
    with tempfile.TemporaryDirectory(prefix='community-cpu-fixture-', dir=scratch) as temp:
        common = dict(goal=pack['claim'], initial={a:{'hypothesis':'SYNTHETIC TEST ONLY '+a}
                      for a in 'ABCD'}, evidence_pack=pack, invoke=invoke, model='cpu-fixture',
                      model_revision='cpu-fixture',backend='test_fixture',
                      deadline=time.monotonic()+60,seed=1234)
        for level,total in [('C0',1),('C1',5),('C2',9),('C3',13),('C4',22)]:
            args = dict(common,level=level,output=Path(temp)/level)
            before = len(calls)
            result = run_community(**args)
            assert result['status']=='COMPLETED', result['status']
            assert len(calls)-before==total
            assert result['accounting']['total_tokens']==total*10
            assert result['eligible_scientific_result'] is False
            again = run_community(**args)
            assert again['status']=='COMPLETED' and len(calls)-before==total
            print(level+'_STAGE_GRAPH_AND_RESUME=PASS; FIXTURE_RESPONSES='+str(total))
        for c in calls:
            assert not any(m['kind']==c['stage'] for m in c['prior_messages'])
            if c['stage']=='rebuttal':
                assert len(c['incoming_reviews'])==3
        args=dict(common,level='C0',output=Path(temp)/'C0')
        changed=copy.deepcopy(pack); changed['papers'][0]['abstract']+=' changed'
        try:
            run_community(**dict(args,evidence_pack=changed))
        except IntegrityFailure:
            pass
        else:
            raise AssertionError('CHANGED_EVIDENCE_RESUMED')
        bad=[]
        def broken(**request):
            bad.append(1)
            return {'model':request['model'],'finish_reason':'stop','content':'invalid JSON','usage':None}
        paused=run_community(**dict(args,output=Path(temp)/'repair',invoke=broken))
        assert paused['status']=='NEEDS_RETRY' and len(bad)==3
        assert paused['accounting']['unknown_usage_attempts']==3
        print('BLIND_ROUNDS_INPUT_PINNING_AND_BOUNDED_REPAIR=PASS')
    print('TEST_FIXTURE_ONLY; MODELS_LOADED=0; GPU_INITIALIZATION=0; JOBS_SUBMITTED=0')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--scratch',type=Path,required=True)
    args=p.parse_args()
    check(args.source,args.scratch)
