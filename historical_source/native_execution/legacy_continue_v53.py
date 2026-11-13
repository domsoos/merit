"""Current coverage on a legacy pack, then unchanged native/community execution."""
import hashlib
import json
from pathlib import Path
import time
from legacy_pack_v53 import read_import,active_view
from model_client_v53 import client_factory
from parallel_review import checkpoint,canonical


def prepare_grounding(session,helper,question,now=time.monotonic,factory=None):
    from grounding_handoff import reviewed_result,evidence_ready,evidence_summary,session_assessment
    worker=session.exchange.read('worker-claim')
    if not str(worker.get('slurm_job_id','')).isdecimal() or worker.get('slurm_job_id')=='61224068':
        raise ValueError('NEW_BOUND_CONTINUATION_EXCHANGE_REQUIRED')
    root=Path(session.environment['MERIT_WARM_SCIENCE_ROOT'])
    source=Path(session.environment['MERIT_LEGACY_IMPORT_V53'])
    expected=session.environment['MERIT_LEGACY_IMPORT_SHA256']
    meta,pack,review=read_import(source,expected,question,root)
    review,pack=active_view(root,question,pack,review)
    # Require enough time for native's 1800-second cap and 600-second downstream reserve.
    limit=min(session.deadline-2400,now()+300)
    if limit-now()<30:
        session.pause('BUDGET_EXHAUSTED','There is not enough time left to assess the saved evidence and run the co-scientists.')
        return False
    session.scratch.mkdir(mode=0o700)
    audit=session.scratch/'legacy-current-coverage-v53';audit.mkdir(mode=0o700)
    session.exchange.update_status(state='GROUNDING')
    session.publish('COVERAGE_ASSESSMENT',grounding_imported=True,grounding_executed=False,
        legacy_origin_job=meta['origin_job'],legacy_model_revision='UNKNOWN',current_model_cache_hit=False,
        progress=dict(reviewed=68,accepted=6,reranked=meta['reranked_count']))
    from legacy_coverage_v53 import assess
    env=dict(session.environment,MERIT_COVERAGE_DEADLINE=str(limit))
    if factory is not None:
        result=assess(question,env,audit,factory=factory)
    else:
        from science_session_legacy_v29 import run_command,read_json
        import os
        import sys
        question_file=audit/'question.json';checkpoint(question_file,dict(question=question))
        core=str(Path(os.environ['PSCRATCH'])/'merit/envs/core/bin/python')
        run_command([core,str(root/'legacy_coverage_v53.py'),'--question',str(question_file),'--output',str(audit)],
            session.scratch/'legacy-current-coverage.log',env,deadline=limit,stopped=session.stopped)
        result=read_json(audit/'current-result.json',32*1024*1024)
    checked_pack=dict(result.get('evidence_pack') or {});checked_pack.pop('coverage_assessment',None)
    if checked_pack!=pack:raise ValueError('CURRENT_COVERAGE_CHANGED_LEGACY_PACK')
    from evidence_api import load_api
    assessment=result.get('coverage_assessment')
    retry={'decision':'NEEDS_RETRY','adequate_for_hypothesis_generation':False,
        'coverage_review_completed':False,'reason':'COVERAGE_OUTPUT_REPAIR_EXHAUSTED'}
    if assessment!=retry:load_api(root).validate_coverage(assessment,question,pack)
    checkpoint(session.scratch/'legacy-grounding-result.json',result)
    if not evidence_ready(result):
        # Any later search retry uses the real retrieval path; preserve this audit.
        session.environment={k:v for k,v in session.environment.items() if k not in {'MERIT_LEGACY_IMPORT_V53','MERIT_LEGACY_IMPORT_SHA256'}}
        decision=assessment.get('decision')
        state='needs_clarification' if decision=='NEEDS_CLARIFICATION' else 'needs_retry' if decision=='NEEDS_RETRY' else 'needs_evidence'
        paused=dict(result,status='complete',scientific_status=state)
        session.pause_result(paused,question)
        return False
    serialized,pack=helper.extract_pack(result)
    session.pack_text,session.pack=serialized,pack
    session.pack_sha=hashlib.sha256(serialized.encode()).hexdigest()
    helper.write_new(session.scratch/'evidence-pack.json',pack)
    session.publish('EVIDENCE_PACK_READY',grounding_executed=False,grounding_imported=True,
        current_coverage_executed=True,evidence_pack_sha256=session.pack_sha,
        accepted_paper_count=6,paper_count=len(pack['papers']),papers=evidence_summary(pack),
        coverage_assessment=session_assessment(result),qwen_executed_in_new_job=False,
        qwen_origin_execution=meta['original_qwen_proof'],legacy_descriptor_sha256=expected)
    return True
