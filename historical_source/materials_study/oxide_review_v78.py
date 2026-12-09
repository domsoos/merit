"""Review saved sources before native and community execution."""
import json,os,subprocess,sys,time
from pathlib import Path
sys.path.insert(0,str(Path.home()/'merit/staging/study-v61'))
from study_bindings_v61 import read,sha,write
from source_trace_v61 import canonical,need
from oxide_candidates_v78 import check

def review(runtime,study,output,deadline):
    from study_grounding_v61 import install
    module=install(runtime,Path.home()/'merit')
    from grounding_handoff import reviewed_result,evidence_ready
    from parallel_grounding import run
    from evidence_api import load_api
    from model_client_v53 import client_factory,identities
    from study_run_v61 import QUESTIONS
    question=QUESTIONS['q3_oxide_low_kl'];stage=Path(__file__).parent
    plan=json.loads(read(stage/'oxide-candidates.json'));papers=check(plan,question)
    need(os.environ.get('SLURM_JOB_ID','').isdecimal(),'ALLOCATED_REVIEW_REQUIRED')
    need(os.environ.get('MERIT_WORKSPACE_OPERATOR_ACK')=='I_AUTHORIZE_THIS_SINGLE_TEST','AUTHORIZED_WORKER_REQUIRED')
    output=Path(output);output.mkdir(mode=0o700,parents=True,exist_ok=False)
    cache=Path(study)/'cases/q3_oxide_low_kl/mechanistic-review-v78';cache.mkdir(mode=0o700,exist_ok=True)
    source=json.loads(read(Path(plan['catalog'])));source.update(papers=papers,returned=len(papers),candidate_count=len(papers))
    catalog=cache/'candidate-input.json';write(catalog,canonical(source))
    reranked=cache/'qwen-reranked.json';binding=cache/'semantic-binding.json'
    if not binding.exists():
        need(not reranked.exists(),'UNBOUND_SEMANTIC_RESULT_REQUIRES_INSPECTION')
        qwen=Path(runtime)/'qwen_rerank_local_v29.py'
        meta=json.loads(read(Path(runtime)/'source-manifest.json'))
        need(sha(read(qwen))==meta['source_sha256']['qwen_rerank_local_v29.py'],'QWEN_RUNNER_SOURCE_CHANGED')
        env=dict(os.environ);env['PYTHONPATH']=os.pathsep.join(map(str,(module.QWEN_EXTRA,module.MESH_SRC)))+os.pathsep+env.get('PYTHONPATH','')
        command=[str(module.QWEN_PY),str(qwen),'--input',str(catalog),'--output',str(reranked),
            '--query',question,'--model',str(module.QWEN_MODEL),'--limit',str(len(papers)),
            '--batch-size','8','--device',env.get('MERIT_QWEN_DEVICE','cuda:0')]
        with (output/'qwen.log').open('xb') as log:
            subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT,check=True,
                timeout=max(1,min(300,deadline-time.monotonic()-300)))
        value=json.loads(read(reranked));proof=value.get('cuda_execution') or {}
        need(proof.get('qwen_cuda_verified') is True and proof.get('model_cuda_memory_bytes',0)>=256*1024*1024,'QWEN_GPU_EXECUTION_PROOF_REQUIRED')
        write(binding,canonical(dict(input_sha256=sha(read(catalog)),output_sha256=sha(read(reranked)),
            origin_job=os.environ['SLURM_JOB_ID'],cuda_execution=proof)))
    semantic=json.loads(read(binding))
    need(semantic['input_sha256']==sha(read(catalog)) and semantic['output_sha256']==sha(read(reranked)),'SEMANTIC_REPLAY_BINDING_CHANGED')
    value=json.loads(read(reranked));proof=semantic.get('cuda_execution') or {}
    need(proof==value.get('cuda_execution') and proof.get('qwen_cuda_verified') is True
         and proof.get('model_cuda_memory_bytes',0)>=256*1024*1024,'SEMANTIC_GPU_PROOF_CHANGED')
    ranked=value['papers'];expected={int(p['work_id']):p for p in papers}
    need(len(ranked)==len(papers) and {int(p['work_id']) for p in ranked}==set(expected),'QWEN_CANDIDATE_SET_CHANGED')
    for p in ranked:
        original=expected[int(p['work_id'])]
        need(p.get('abstract')==original.get('abstract') and p.get('title')==original.get('title'),'QWEN_CHANGED_SOURCE_TEXT')
    api=load_api(runtime);factory=client_factory(deadline);identity=identities(api)
    def assess(value,folder,limit):
        return reviewed_result(result=value,goal=question,chat_fn=factory(folder,limit),run_dir=folder)
    result=run(claim=question,papers=ranked,seeds=[78001+i for i in range((len(ranked)+1)//2)],
        identity=identity,api=api,chat_factory=factory,assess=assess,ready=evidence_ready,
        output=output/'review',deadline=deadline,assessment_reserve_seconds=300,
        batch_size=2,workers=4,server_capacity=4,max_reviewed=len(ranked),cache_root=cache/'review-cache')
    result['recovery_provenance']=dict(candidate_plan_sha256=sha(read(stage/'oxide-candidates.json')),
        semantic_binding_sha256=sha(read(binding)),qwen_origin_job=semantic['origin_job'],
        fresh_catalog_search=False,source_roles_manually_changed=False,policy=plan['policy'])
    write(output/'result.json',canonical(result))
    print('OXIDE_NEW_SOURCE_REVIEW; READY='+str(evidence_ready(result)),flush=True)

def prepare(session,runtime,root,plan,problem):
    from study_upstream_v61 import prepare as original
    from grounding_handoff import evidence_ready
    root=Path(root);case=root/'cases'/problem
    if problem!='q3_oxide_low_kl' or (case/'inputs/evidence-pack.json').exists():return original(session,runtime,root,plan,problem)
    if session.stopped() or session.deadline-time.monotonic()<1200:return False
    end=min(session.deadline-900,time.monotonic()+1200)
    output=case/'mechanistic-review-v78/attempts'/os.environ['SLURM_JOB_ID']
    env=dict(session.environment,MERIT_SCIENCE_DEADLINE=str(end));env['PYTHONPATH']=os.pathsep.join(map(str,(Path(__file__).parent,runtime.root,runtime.root/'worker')))+os.pathsep+env.get('PYTHONPATH','')
    from science_session_legacy_v29 import run_command
    session.publish('STUDY_NEW_OXIDE_EVIDENCE',problem=problem)
    run_command([str(Path(env['PSCRATCH'])/'merit/envs/core/bin/python'),str(Path(__file__)),
        str(runtime.root),str(root),str(output),str(end)],case/('new-evidence-'+os.environ['SLURM_JOB_ID']+'.log'),
        env,deadline=end+20,stopped=session.stopped)
    result=json.loads(read(output/'result.json'))
    if not evidence_ready(result):session.publish('OXIDE_NEEDS_EVIDENCE',problem=problem);return False
    write(case/'inputs/evidence-pack.json',canonical(result['evidence_pack']))
    write(case/'inputs/grounding-origin.json',canonical(dict(origin_job=os.environ['SLURM_JOB_ID'],
        source_attempt=str(output),result_sha256=sha(read(output/'result.json')),
        qwen_execution=json.loads(read(case/'mechanistic-review-v78/semantic-binding.json'))['cuda_execution'],
        recovery_provenance=result['recovery_provenance'])))
    return original(session,runtime,root,plan,problem)

if __name__=='__main__':review(Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[3]),float(sys.argv[4]))
