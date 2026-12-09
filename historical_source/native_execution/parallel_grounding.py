"""Parallel normalized reviews plus deterministic merge and coverage barriers.

This is ready for a live_grounding.generate_live_grounding hook. It does not
retrieve papers or claim that unassessed evidence is scientifically adequate.
"""
import hashlib
import math
from pathlib import Path
import time
from parallel_review import canonical,checkpoint,review_wave,ReviewPaused
from coverage_gate import checked_coverage
from review_call_v53 import call as checked_call


def run(*,claim,papers,seeds,identity,api,chat_factory,assess,ready,output,
        deadline,assessment_reserve_seconds,batch_size=2,workers=4,server_capacity=4,
        min_confidence=.55,max_reviewed=80,cache_root=None,stopped=lambda:False,now=time.monotonic):
    """assess(result, output_dir, deadline) invokes the existing coverage review.

    ready(result) must be grounding_handoff.evidence_ready. chat_factory gets a
    private audit directory and the request deadline. seeds is the frozen serial
    batch-seed sequence; scheduling does not change request seeds or membership.
    """
    if type(workers) is not int or type(server_capacity) is not int or not 1<=workers<=server_capacity<=16:
        raise ValueError('INVALID_CONCURRENCY_PROFILE')
    if type(deadline) not in (int,float) or not math.isfinite(deadline):raise ValueError('INVALID_DEADLINE')
    if not isinstance(claim,str) or not claim.strip():raise ValueError('EMPTY_SCIENTIFIC_QUESTION')
    if type(batch_size) is not int or batch_size<1 or type(max_reviewed) is not int or max_reviewed<1:
        raise ValueError('INVALID_BATCH_PROFILE')
    if type(assessment_reserve_seconds) not in (int,float) or not math.isfinite(assessment_reserve_seconds) or assessment_reserve_seconds<=0:
        raise ValueError('INVALID_ASSESSMENT_RESERVE')
    if type(min_confidence) not in (int,float) or not math.isfinite(min_confidence) or not 0<=min_confidence<=1:
        raise ValueError('INVALID_CONFIDENCE_POLICY')
    if identity.get('normalizer')!=api.normalizer_identity or identity.get('prompt')!=api.prompt_identity or identity.get('schema')!=api.schema:
        raise ValueError('ACTUAL_REVIEW_IMPLEMENTATION_IDENTITY_REQUIRED')
    selected=__import__('json').loads(canonical(papers[:max_reviewed]))
    ids=[int(p['work_id']) for p in selected]
    if any(type(p['work_id']) is bool or int(p['work_id'])<=0 for p in selected) or len(set(ids))!=len(ids):
        raise ValueError('UNIQUE_SOURCE_IDS_REQUIRED')
    batches=[selected[i:i+batch_size] for i in range(0,len(selected),batch_size)]
    if len(seeds)!=len(batches) or any(type(s) is not int for s in seeds):raise ValueError('EXACT_BATCH_SEEDS_REQUIRED')
    jobs=[dict(claim=claim,papers=batch,seed=seeds[i],min_confidence=min_confidence,batch_index=i)
          for i,batch in enumerate(batches)]
    output=Path(output)
    if output.is_symlink():raise ValueError('OUTPUT_SYMLINK_REFUSED')
    output.mkdir(mode=0o700,parents=True,exist_ok=True)
    checkpoint(output/'profile.json',dict(schema='merit-parallel-evidence-v53',
        question_sha256=hashlib.sha256(claim.encode()).hexdigest(),
        sources_sha256=hashlib.sha256(canonical(selected)).hexdigest(),
        seeds=list(seeds),identity=identity,workers=workers,server_capacity=server_capacity,
        batch_size=batch_size,min_confidence=min_confidence,max_reviewed=max_reviewed))
    cache=Path(cache_root) if cache_root is not None else output/'batches'
    complete=[];reviewed=[];last=None
    def model_review(job,audit,call_deadline):
        return checked_call(job,audit,call_deadline,api,chat_factory)
    def result(status):
        if complete:
            merged,pack=api.merge(claim,reviewed,complete,min_confidence)
        else:merged,pack=None,None
        return dict(schema='merit-paper-grounding-v1',claim=claim,status=status,
            candidate_paper_count=len(papers),reviewed_paper_count=len(reviewed),
            accepted_paper_count=(pack or {}).get('substantive_paper_count',0),
            review=merged,evidence_pack=pack,papers=(pack or {}).get('papers',[]),
            review_order='upstream_semantic_rank',paper_count_target_is_soft=True,
            candidate_papers_remaining=len(selected)-len(reviewed))
    for offset in range(0,len(jobs),workers):
        if stopped() or now()>=deadline-assessment_reserve_seconds:break
        wave=jobs[offset:offset+workers]
        try:
            results=review_wave(jobs=wave,identity=identity,review=model_review,validate=api.validate,
                cache=cache,workers=workers,server_capacity=server_capacity,
                deadline=deadline-assessment_reserve_seconds,stopped=stopped,now=now)
        except ReviewPaused:break
        except TimeoutError:
            if now()>=deadline-assessment_reserve_seconds:break
            raise
        complete.extend(results)
        reviewed.extend(p for job in wave for p in job['papers'])
        current=result('needs_retry')
        checkpoint(output/('wave-%03d.json'%(offset//workers)),current)
        if current['accepted_paper_count'] and not stopped() and now()<deadline:
            directory=output/('coverage-%03d'%(offset//workers))
            if directory.is_symlink():raise ValueError('COVERAGE_DIRECTORY_SYMLINK_REFUSED')
            directory.mkdir(mode=0o700,exist_ok=True)
            try:
                assessed=checked_coverage(current=current,claim=claim,api=api,directory=directory,
                    assess=assess,deadline=deadline)
            except TimeoutError:
                if now()>=deadline:break
                raise
            assessment=(assessed.get('evidence_pack') or {}).get('coverage_assessment') or {}
            if assessment.get('coverage_review_completed') is not True:return assessed
            last=assessed
            if ready(last):
                if assessment.get('decision')!='ADEQUATE_FOR_HYPOTHESIS' or last.get('status')!='complete':raise ValueError('INCONSISTENT_ADMISSION_CALLBACK')
                checkpoint(output/'admitted.json',last)
                return last
            if assessment.get('decision')=='NEEDS_CLARIFICATION':return last
    paused=result('stopped' if stopped() else 'budget_exhausted' if now()>=deadline-assessment_reserve_seconds else 'needs_evidence')
    # Preserve a non-admitted pack. Never carry forward a stale assessment.
    checkpoint(output/('paused-'+hashlib.sha256(canonical(paused)).hexdigest()+'.json'),paused)
    return paused
