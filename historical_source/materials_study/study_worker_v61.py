"""Use the proven warm server lifecycle for an offline, source-bound study queue."""
import json
import os
from pathlib import Path
import sys
import time
from source_trace_v61 import canonical,fingerprint,need
from study_bindings_v61 import read,sha,write,load_runtime
from study_run_v61 import run_case
from oxide_review_v78 import prepare


def main():
    os.umask(0o077)
    if len(sys.argv)!=5:raise SystemExit('REQUIRE_PREPARATION_PREPARATION_SHA_CONTROL_PORT')
    preparation_path,expected,control,port=sys.argv[1:];raw=read(preparation_path)
    need(sha(raw)==expected,'STUDY_PREPARATION_CHANGED');configuration=json.loads(raw)
    stage=Path(__file__).resolve().parent
    for folder,key in ((stage,'execution_source_sha256'),(Path(configuration['study_source_root']),'source_sha256')):
        for name,pin in configuration[key].items():
            need(Path(name).name==name and sha(read(folder/name))==pin,'STUDY_EXECUTABLE_CHANGED')
    runtime_root=Path(configuration['runtime_root']);sys.path[:0]=[str(runtime_root/'worker'),str(runtime_root)]
    runtime=load_runtime(runtime_root,configuration['runtime_manifest_sha256'])
    root=Path(configuration['study_root']);plan=json.loads(read(root/'study-plan.json'))
    need(fingerprint(plan)==configuration['study_sha256'],'STUDY_PLAN_CHANGED')
    os.environ.update(MERIT_WARM_V29_MANIFEST_SHA256=runtime.manifest_sha256,MERIT_VLLM_MAX_NUM_SEQS='4',MERIT_EVIDENCE_CONCURRENCY='4')
    import workspace_warm_grounding_v29 as worker
    import pilot_worker_v46 as format_check
    Model=format_check.normalize_model(runtime.modules['community_model'].LocalModel)
    class StudySession:
        def __init__(self,exchange,repo,scratch,environment,*,deadline,stopped):
            self.exchange,self.repo,self.scratch,self.environment=exchange,Path(repo),Path(scratch),environment
            self.deadline,self.stopped=deadline,stopped;self.state={}
        def publish(self,phase,**fields):
            self.state.update(state=phase,**fields);self.exchange.write('science',self.state)
            self.exchange.update_status(state='ACTIVE')
            safe={k:v for k,v in fields.items() if k in {'problem','completed_outputs'}}
            print('STUDY_PROGRESS='+json.dumps(dict(state=phase,**safe)),flush=True)
        def run(self):
            invoke=Model(self.environment['MERIT_OPENAI_BASE_URL'],self.exchange.api_key())
            summaries=[]
            for problem in ('q3_oxide_low_kl',):
                if self.stopped() or time.monotonic()>=self.deadline-120:break
                self.publish('STUDY_CASE',problem=problem)
                if not (root/'cases'/problem/'case.json').is_file():raise ValueError('FROZEN_CASE_REQUIRED_NO_UPSTREAM_RERUN')
                if not prepare(self,runtime,root,plan,problem):
                    summaries.append(dict(problem=problem,status='UPSTREAM_PAUSED'));continue
                self.publish('STUDY_COMMUNITY_RUNNING',problem=problem)
                rows=run_case(runtime,root,plan,problem,invoke,self.token_count,self.context_limit,self.deadline-120,
                    stopped=self.stopped,max_in_flight=4)
                complete=len(rows)==5 and all(r['status']=='COMPLETED' for r in rows)
                summaries.append(dict(problem=problem,status='COMPLETED' if complete else 'PAUSED',rows=rows))
                self.publish('STUDY_CASE_SAVED',problem=problem,
                    completed_outputs=sum(row['status']=='COMPLETED' for r in summaries for row in r.get('rows',[])))
            completed=sum(1 for r in summaries for row in r.get('rows',[]) if row['status']=='COMPLETED')
            report=dict(schema='merit-study-allocation-result-v61',origin_job=os.environ['SLURM_JOB_ID'],
                study_sha256=fingerprint(plan),cases=summaries,completed_outputs=completed,target_outputs=25,
                status='COMPLETED_25' if completed==5 else 'PAUSED',publication_performed=False,
                scientific_claims_verified=False,native_seed_propagation='NOT_VERIFIED')
            write(root/'allocation-results'/(os.environ['SLURM_JOB_ID']+'.json'),canonical(report))
            self.publish(report['status'],completed_outputs=completed,matrix_completed=completed==5,
                all_four_native_outputs=completed==5,community_executed=completed==5)
    StudySession.run=format_check.check_then_run(StudySession.run)
    worker.ScienceSession=StudySession
    # This is an offline queue. Release promptly instead of waiting for a browser turn.
    worker.converse=lambda *args,**kwargs:'IDLE_EXPIRED'
    sys.argv=[str(runtime_root/'worker/workspace_warm_grounding_v29.py'),'--control',control,'--port',port,'--science-root',str(runtime_root)]
    from recovery_v66 import install
    install(runtime)
    worker.main()


if __name__=='__main__':main()
