"""One frozen literature pack and native quartet per problem, reused across settings."""
import importlib.util
import json
import os
from pathlib import Path
import random
import sys
import time
from source_trace_v61 import canonical,fingerprint,need
from study_bindings_v61 import read,sha,write
from study_snapshot_v61 import quartet
from study_run_v61 import QUESTIONS


def prepare(session,runtime,root,plan,problem):
    root=Path(root);case=root/'cases'/problem;inputs=case/'inputs';inputs.mkdir(mode=0o700,parents=True,exist_ok=True)
    binding_path=case/'case.json'
    if binding_path.exists():return True
    if session.deadline-time.monotonic()<900 or session.stopped():return False
    from science_session_legacy_v29 import run_command,ScienceFailure
    from grounding_handoff import evidence_ready
    env={k:v for k,v in session.environment.items() if not k.startswith(('MERIT_LEGACY_IMPORT','MERIT_NATIVE_REUSE','MERIT_SAKANA_PREFIX'))}
    env['PYTHONPATH']=os.pathsep.join(map(str,(Path(__file__).parent,runtime.root,runtime.root/'worker',session.repo/'runtime/native-auth-v29',session.repo/'runtime/native-auth-v29/src')))+os.pathsep+env.get('PYTHONPATH','')
    core=str(Path(env['PSCRATCH'])/'merit/envs/core/bin/python');question=QUESTIONS[problem]
    pack_path=inputs/'evidence-pack.json'
    if not pack_path.exists():
        end=min(session.deadline-600,time.monotonic()+1200)
        attempt=case/'retrieval-attempts'/env['SLURM_JOB_ID'];attempt.mkdir(mode=0o700,parents=True,exist_ok=False)
        request=dict(schema='merit-live-request-v1',pipeline='literature',claim=question,catalog_limit=300,qwen_limit=120,
            review_top_k=80,review_batch_size=2,min_confidence=.55,target_accepted=20,max_reviewed=80,
            literature_mix='recent_80',recent_fraction=.8,recent_since='2025-01-01',recent_until=None)
        write(attempt/'request.json',canonical(request));env['MERIT_SCIENCE_DEADLINE']=str(end)
        session.publish('STUDY_GROUNDING',problem=problem)
        run_command([core,str(Path(__file__).with_name('study_grounding_v61.py')),str(runtime.root),str(attempt/'request.json'),str(attempt/'grounding')],
            attempt/'grounding.log',env,deadline=end,stopped=session.stopped)
        result=json.loads(read(attempt/'grounding/result.json'))
        if not evidence_ready(result):
            session.publish('STUDY_NEEDS_EVIDENCE',problem=problem);return False
        pack=result['evidence_pack'];need(pack['claim']==question,'UPSTREAM_SCIENTIFIC_QUESTION_CHANGED')
        proof=json.loads(read(attempt/'grounding/qwen_reranked.json')).get('cuda_execution') or {}
        need(proof.get('qwen_cuda_verified') is True and type(proof.get('model_cuda_memory_bytes')) is int
             and proof['model_cuda_memory_bytes']>=256*1024*1024,'ACTUAL_QWEN_GPU_PROOF_REQUIRED')
        write(pack_path,canonical(pack));write(inputs/'grounding-origin.json',canonical(dict(origin_job=env['SLURM_JOB_ID'],
            result_sha256=sha(read(attempt/'grounding/result.json')),qwen_execution=proof,source_attempt=str(attempt))))
    pack=json.loads(read(pack_path));need(pack['claim']==question and evidence_ready(dict(evidence_pack=pack)),'FROZEN_COVERAGE_CHANGED')
    helper_path=session.repo/'scripts/perlmutter/merit_workspace_science_v8.py'
    need(sha(read(helper_path))==runtime.meta['entrypoints']['scripts/perlmutter/merit_workspace_science_v8.py'],'NATIVE_REQUEST_HELPER_CHANGED')
    spec=importlib.util.spec_from_file_location('study_science_helper',helper_path);helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)
    native=runtime.modules['materials_brief'].native_request(helper,question,helper.canonical(pack));native['mode']='merit_grounded'
    write(inputs/'native-input.json',canonical(native))
    budget=min(4200,int(session.deadline-time.monotonic()-600))
    if budget<300:return False
    previous=sorted((case/'native-attempts').glob('*/native-manifest.json'))
    prior=previous[-1].parent if previous else None
    numbers=[int(p.name) for p in (case/'native-attempts').glob('*') if p.name.isdecimal()]
    number=max(numbers,default=0)+1;target=case/'native-attempts'/('%03d'%number);target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    env.update(MERIT_SAKANA_CHECKPOINT_V58=str(case/'sakana-checkpoint'),MERIT_SAKANA_WALL_V58=str(budget))
    session.publish('STUDY_NATIVE_RUNNING',problem=problem)
    command=[core,str(Path(__file__).with_name('study_native_v61.py')),str(runtime.root),str(inputs/'native-input.json'),str(target),str(budget)]
    if prior:command.append(str(prior))
    try:run_command(command,case/('native-attempt-%03d.log'%number),env,deadline=min(session.deadline-580,time.monotonic()+budget+20),stopped=session.stopped)
    except ScienceFailure:
        if not (target/'native-manifest.json').is_file():raise
    manifest=json.loads(read(target/'native-manifest.json'))
    if len(manifest['systems'])!=4 or not all(r['completed'] for r in manifest['systems']):
        session.publish('STUDY_NATIVE_INCOMPLETE',problem=problem);return False
    for system in ('direct','cosci','robin','sakana'):
        for name in ('result.json','SUCCESS'):write(inputs/'native'/system/name,read(target/system/name))
    write(inputs/'native/native-manifest.json',read(target/'native-manifest.json'))
    systems=['direct','cosci','robin','sakana'];random.Random(fingerprint(plan)+problem).shuffle(systems)
    outputs=[]
    for system in systems:
        raw=read(inputs/'native'/system/'result.json');result=json.loads(raw)
        views=[result]+[result[k] for k in ('result','output') if isinstance(result.get(k),dict)]
        text=next((v.get('final_hypothesis') or v.get('hypothesis') for v in views if isinstance(v.get('final_hypothesis') or v.get('hypothesis'),str)),None)
        need(text and len(text)<=20000,'ACTUAL_NATIVE_HYPOTHESIS_REQUIRED')
        outputs.append(dict(system=system,text=text,artifact_sha256=sha(raw)))
    write(inputs/'native-provenance.json',canonical(dict(outputs=outputs)))
    initial={chr(65+i):dict(hypothesis=x['text']) for i,x in enumerate(outputs)};write(inputs/'initial.json',canonical(initial))
    binding=dict(schema='merit-frozen-study-case-v61',problem=problem,seed=next(r['seed'] for r in plan['rows'] if r['problem']==problem),
        runtime_manifest_sha256=runtime.manifest_sha256,evidence_sha256=fingerprint(pack),initial_sha256=fingerprint(initial),
        model=plan['identity']['model'],protocol_sha256=fingerprint(runtime.contracts.protocol_manifest()),**quartet(inputs,pack,initial))
    write(binding_path,canonical(binding));return True
