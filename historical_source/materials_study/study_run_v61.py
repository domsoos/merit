"""Generate paired C0-C4 with the installed engine; never allocate or publish."""
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
import json
from pathlib import Path
import secrets
import time
from source_trace_v61 import canonical,fingerprint,need,ledger,display
from study_bindings_v61 import read,sha,write,audit
from study_snapshot_v61 import quartet

QUESTIONS={
'q1_nte':'Generate a hypothesis for materials with Negative thermal expansion from 50 to 1800K, on the order of -50 ppm/K. Use the linear thermal expansion coefficient.',
'q2_perovskite':"Generate a hypothesis for novel perovskite materials with Young's modulus > 300 GPa.",
'q3_oxide_low_kl':'Generate a hypothesis for materials with oxide materials with lattice thermal conductivity < 1 W/m/K.',
'q4_soft_high_kl':'Generate a hypothesis for materials with elastic modulus < 2 GPa, but with lattice thermal conductivity > 50 W/m/K.',
'q5_lfp_barrier':'Generate a hypothesis to lower the effective Li migration barrier in LiFePO4, reported per crystallographic direction.'}
LEVELS=('C0','C1','C2','C3','C4')


def freeze_plan(root,runtime,model,revision):
    root=Path(root)
    identity=dict(schema='merit-25-output-plan-v61',questions=QUESTIONS,levels=list(LEVELS),model=model,revision=revision,
        runtime_manifest_sha256=runtime.manifest_sha256,protocol=runtime.contracts.protocol_manifest(),
        rubric='naacl-demo-v2',raters_per_output=2,separate_retrieval_tasks=0,
        upstream_bundles=5,independent_native_outputs=20,outputs=25,
        seed_scope='Community only; native framework seed propagation is not asserted.',
        problem_notes={'q1_nte':'Linear thermal expansion; preserve the entire interval.',
            'q2_perovskite':'Evaluation temperature unspecified.',
            'q3_oxide_low_kl':'Evaluation temperature unspecified.',
            'q4_soft_high_kl':'Modulus type and temperatures unspecified; both targets must concern one phase and compatible conditions.',
            'q5_lfp_barrier':'Matched baseline and conditions; separate effective transport activation energy from bulk hopping barriers.'})
    path=root/'study-plan.json'
    if path.exists():
        old=json.loads(read(path));need(old['identity']==identity,'FROZEN_STUDY_PLAN_CHANGED');return old
    rows=[]
    for problem in QUESTIONS:
        seed=10000 if problem=='q5_lfp_barrier' else int.from_bytes(__import__('hashlib').sha256(('20261115|'+problem).encode()).digest()[:4],'big')
        for level in LEVELS:rows.append(dict(problem=problem,level=level,seed=seed,item=secrets.token_hex(16)))
    plan=dict(identity=identity,rows=rows);write(path,canonical(plan));return plan


def bounded(values,execute,*,max_in_flight,deadline,stopped):
    need(type(max_in_flight) is int and 1<=max_in_flight<=8,'INVALID_STUDY_CONCURRENCY')
    values=list(values);pending={};results={};index=0;admit=True
    with ThreadPoolExecutor(max_workers=max_in_flight) as pool:
        while pending or (admit and index<len(values)):
            while admit and index<len(values) and len(pending)<max_in_flight:
                if stopped() or time.monotonic()>=deadline:admit=False;break
                pending[pool.submit(execute,values[index])]=index;index+=1
            if not pending:break
            done,_=wait(pending,return_when=FIRST_COMPLETED)
            for future in done:
                position=pending.pop(future);result=future.result();results[position]=result
                if result['status']!='COMPLETED':admit=False
    return [results[i] for i in sorted(results)]


def run_case(runtime,root,plan,problem,invoke,token_count,context_limit,deadline,stopped=lambda:False,max_in_flight=4):
    root=Path(root);case_root=root/'cases'/problem;inputs=case_root/'inputs'
    binding=json.loads(read(case_root/'case.json'));pack=json.loads(read(inputs/'evidence-pack.json'));initial=json.loads(read(inputs/'initial.json'))
    need(binding['problem']==problem and pack['claim']==QUESTIONS[problem] and binding['runtime_manifest_sha256']==runtime.manifest_sha256
         and binding['evidence_sha256']==fingerprint(pack) and binding['initial_sha256']==fingerprint(initial),'PAIRED_CASE_CHANGED')
    native=quartet(inputs,pack,initial)
    need(all(binding.get(k)==v for k,v in native.items()),'NATIVE_CASE_BINDING_CHANGED')
    identity=plan['identity'];need(identity['runtime_manifest_sha256']==runtime.manifest_sha256
         and identity['protocol']==runtime.contracts.protocol_manifest(),'STUDY_RUNTIME_CHANGED')
    need(binding['model']==identity['model'] and binding['model_revision']==identity['revision'],'STUDY_MODEL_CHANGED')
    rows=[r for r in plan['rows'] if r['problem']==problem]
    need(len(rows)==5 and {r['level'] for r in rows}==set(LEVELS) and {r['seed'] for r in rows}=={binding['seed']},'PAIRED_ROWS_CHANGED')
    def execute(row):
        level=row['level'];output=case_root/level
        report=runtime.engine.run_community(level=level,goal=pack['claim'],initial=initial,evidence_pack=pack,
            invoke=invoke,output=output,model=binding['model'],model_revision=binding['model_revision'],backend='live',
            seed=row['seed'],feedback=(),deadline=deadline,stopped=stopped,token_count=token_count,context_limit=context_limit,
            progress=lambda **fields:print('STUDY_STAGE='+json.dumps(dict(problem=problem,level=level,**fields)),flush=True),repair_limit=3)
        if report['status']=='COMPLETED':
            result,receipt=audit(runtime,output,pack,initial,level,row['seed'],binding['model'],binding['model_revision'])
            trace=ledger(result,pack,runtime.validation.validate);projection=display(result,pack,trace)
            for name,value in (('source-trace.json',trace),('review-display.json',projection),('execution-audit.json',receipt)):
                write(case_root/(level+'-export')/name,canonical(value))
        return dict(problem=problem,level=level,status=report['status'])
    return bounded(rows,execute,max_in_flight=max_in_flight,deadline=deadline,stopped=stopped)
