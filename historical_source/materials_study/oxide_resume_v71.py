"""Reuse saved oxide papers; run missing coverage instead of retrieval."""
import copy,json,os,sys,time
from pathlib import Path
sys.path.insert(0,str(Path.home()/'merit/staging/study-v61'))
from study_bindings_v61 import read,sha,write
from source_trace_v61 import canonical,need

def saved_candidate(root):
    source=Path(root)/'cases/q3_oxide_low_kl/retrieval-attempts/61407068'
    detailed=json.loads(read(source/'grounding/paper_grounding_result.json'))
    outer=json.loads(read(source/'grounding/result.json'))
    request=json.loads(read(source/'request.json'))
    pack=detailed['evidence_pack']
    from study_run_v61 import QUESTIONS
    need(request['claim']==pack['claim']==QUESTIONS['q3_oxide_low_kl'],
         'OXIDE_QUESTION_CHANGED')
    need(pack==outer['evidence_pack']
         and len(pack.get('papers') or [])==7,
         'SAVED_OXIDE_PACK_CHANGED')
    need(not pack.get('coverage_assessment'),
         'COVERAGE_ALREADY_PRESENT_REQUIRES_REVIEW')
    proof=json.loads(read(
        source/'grounding/qwen_reranked.json')).get('cuda_execution') or {}
    need(proof.get('qwen_cuda_verified') is True
         and type(proof.get('model_cuda_memory_bytes')) is int
         and proof['model_cuda_memory_bytes']>=256*1024*1024,
         'ACTUAL_QWEN_GPU_PROOF_REQUIRED')
    return source,pack,proof

def assess(runtime,study,output,deadline):
    from study_grounding_v61 import install
    install(runtime,Path.home()/'merit')
    from grounding_handoff import reviewed_result,evidence_ready
    from model_client_v53 import client_factory
    source,pack,proof=saved_candidate(study)
    output=Path(output)
    output.mkdir(mode=0o700,parents=True,exist_ok=False)
    before=sha(read(source/'grounding/paper_grounding_result.json'))
    write(output/'input-evidence-pack.json',canonical(pack))
    original=json.loads(read(source/'grounding/paper_grounding_result.json'))
    factory=client_factory(deadline)
    result=reviewed_result(
        result=copy.deepcopy(original),goal=pack['claim'],
        chat_fn=factory(output,deadline),run_dir=output)
    need(sha(read(source/'grounding/paper_grounding_result.json'))==before,
         'SAVED_GROUNDING_CHANGED')
    write(output/'coverage-result.json',canonical(result))
    print('OXIDE_SAVED_PACK_COVERAGE; READY='+str(evidence_ready(result))
          +'; NEW_SEARCH=FALSE',flush=True)

def prepare(session,runtime,root,plan,problem):
    from study_upstream_v61 import prepare as original
    from grounding_handoff import evidence_ready
    root=Path(root)
    case=root/'cases'/problem
    if problem!='q3_oxide_low_kl' or (case/'inputs/evidence-pack.json').exists():
        return original(session,runtime,root,plan,problem)
    source,pack,proof=saved_candidate(root)
    if session.stopped() or session.deadline-time.monotonic()<1200:
        return False
    folder=case/'coverage-resume-v71'/os.environ['SLURM_JOB_ID']
    env=dict(session.environment)
    env['PYTHONPATH']=os.pathsep.join(map(str,(
        Path(__file__).parent,
        Path.home()/'merit/staging/study-v61',
        runtime.root,runtime.root/'worker'
    )))+os.pathsep+env.get('PYTHONPATH','')
    end=min(session.deadline-900,time.monotonic()+600)
    session.publish('STUDY_SAVED_PACK_COVERAGE',problem=problem)
    from science_session_legacy_v29 import run_command
    run_command([
        str(Path(env['PSCRATCH'])/'merit/envs/core/bin/python'),
        str(Path(__file__)),str(runtime.root),str(root),
        str(folder),str(end)],
        case/('coverage-resume-'+os.environ['SLURM_JOB_ID']+'.log'),
        env,deadline=end+20,stopped=session.stopped)
    result=json.loads(read(folder/'coverage-result.json'))
    if not evidence_ready(result):
        session.publish('OXIDE_COVERAGE_PAUSED',problem=problem)
        return False
    updated=dict(result['evidence_pack'])
    updated.pop('coverage_assessment',None)
    need(updated==pack,'COVERAGE_CHANGED_FROZEN_PAPERS')
    write(case/'inputs/evidence-pack.json',
          canonical(result['evidence_pack']))
    write(case/'inputs/grounding-origin.json',canonical(dict(
        origin_job='61407068',source_attempt=str(source),
        result_sha256=sha(read(
            source/'grounding/paper_grounding_result.json')),
        qwen_execution=proof,
        coverage_origin_job=os.environ['SLURM_JOB_ID'],
        coverage_result_sha256=sha(read(folder/'coverage-result.json')),
        reused_saved_pack=True)))
    return original(session,runtime,root,plan,problem)

if __name__=='__main__':
    assess(Path(sys.argv[1]),Path(sys.argv[2]),
           Path(sys.argv[3]),float(sys.argv[4]))
