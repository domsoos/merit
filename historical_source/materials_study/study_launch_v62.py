"""One funded interactive study allocation; checkpoint before another start."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
if __name__=='__main__':
    os.umask(0o077);parser=argparse.ArgumentParser();parser.add_argument('mode',choices=('authorize','check','start','inside','account'))
    parser.add_argument('--profile',type=Path,required=True);parser.add_argument('--profile-sha',required=True)
    parser.add_argument('--confirmation');parser.add_argument('--nonce');a=parser.parse_args()
    raw=a.profile.read_bytes()
    if a.profile.is_symlink() or hashlib.sha256(raw).hexdigest()!=a.profile_sha:raise ValueError('EXECUTION_PROFILE_CHANGED')
    header=json.loads(raw);stage=Path(__file__).resolve().parent
    for folder,key in ((stage,'execution_source_sha256'),(Path(header['study_source_root']),'source_sha256')):
        for name,pin in header[key].items():
            path=folder/name
            if Path(name).name!=name or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=pin:raise ValueError('STUDY_SOURCE_CHANGED')
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'study-v61'))
from source_trace_v61 import need
from study_bindings_v61 import read
from study_budget_v62 import context,lock,save,authorize,reserve,settle


def binding(profile,c,root,nonce):
    value=json.loads(read(root/'study-budget-v87-A-extension.json'));row=next(r for r in value['attempts'] if r['nonce']==nonce)
    job=os.environ.get('SLURM_JOB_ID','');need(job.isdecimal() and row['state']=='REQUESTED','EXPECTED_STUDY_ALLOCATION_REQUIRED')
    c.c.JOB_NAME=row['job_name'];c.c.local_path=lambda:Path(row['control']);c.c.B.protocol=lambda:c.api
    info=c.c.allocation_info(job);need(info['NodeList']!='nid200305','EXCLUDED_NODE_ASSIGNED')
    if 'SLURM_STEP_ID' in os.environ:raise ValueError('SALLOC_COMMAND_MUST_CREATE_ITS_OWN_STEP')
    row.update(state='BOUND',slurm_job_id=job,allocation=info);save(c,root/'study-budget-v87-A-extension.json',value)
    return row


class ObservedExchange:
    def __init__(self,c,control):self.ex=c.api.Exchange(Path(control));self.last=None;self.at=0
    def cycle(self):
        status=self.ex.read('status');science=self.ex.read('science') if (self.ex.path/'science.json').exists() else {}
        safe=dict(worker=status.get('state'),research=science.get('state'),completed_outputs=science.get('completed_outputs'))
        checkpoint=Path('/pscratch/sd/d/domsoos/merit/studies/naacl-demo-v61/cases/q3_oxide_low_kl/sakana-checkpoint/progress.json')
        if checkpoint.is_file():
            progress=json.loads(checkpoint.read_text())
            safe.update(sakana_completed_calls=progress.get('completed_calls'),sakana_total_calls=progress.get('total_calls'))
        if safe!=self.last or time.monotonic()-self.at>=30:
            print('STUDY_STATUS='+json.dumps(safe,sort_keys=True),flush=True);self.last=safe;self.at=time.monotonic()
    def request_stop(self):
        value=self.ex.read('control');value['stop_requested']=True;self.ex.write('control',value)


def start(profile,c,root,profile_path,expected):
    with lock(root):
        row=reserve(profile,c,root,expected);folder=Path(row['folder'])
        env={k:v for k,v in os.environ.items() if not k.startswith(('SBATCH_','SALLOC_'))}
        core=str(Path(env['PSCRATCH'])/'merit/envs/core/bin/python')
        hms='%02d:%02d:%02d'%(row['wall_seconds']//3600,row['wall_seconds']//60%60,row['wall_seconds']%60)
        command=['salloc','--exclude=nid200305','--account=m5216_g','--qos=shared_interactive','--nodes=1','--ntasks=1',
            '--cpus-per-task=64','--gpus=2','--constraint=gpu&hbm80g','--time='+hms,'--immediate=360',
            '--job-name='+row['job_name'],core,str(Path(__file__).resolve()),'inside',
            '--profile',str(profile_path),'--profile-sha',expected,'--nonce',row['nonce']]
        process=None;primary=None
        try:
            process=subprocess.Popen(command,env=env)
            def record_exit(code,**fields):
                value=json.loads(read(root/'study-budget-v87-A-extension.json'));current=next(r for r in value['attempts'] if r['nonce']==row['nonce'])
                current.update(exit_code=code,ended_at=time.time(),**fields);save(c,root/'study-budget-v87-A-extension.json',value)
            code=c.S.monitor(process,ObservedExchange(c,row['control']),record_exit=record_exit,
                report=lambda **fields:print('STUDY_SUPERVISOR='+json.dumps(fields,sort_keys=True),flush=True))
            if code:raise SystemExit(code)
            ex=c.api.Exchange(Path(row['control']));complete=ex.read('science').get('matrix_completed') is True
            print('STUDY_OUTCOME='+('COMPLETED_25' if complete else 'PAUSED_CHECKPOINTS_SAVED'))
            if not complete:raise SystemExit(3)
        except BaseException as error:primary=error;raise
        finally:
            try:settle(profile,c,root,row['nonce'])
            except BaseException as error:
                if primary is None:raise
                primary.add_note('STUDY_ACCOUNTING_UNCONFIRMED:'+type(error).__name__)
                print('STUDY_ACCOUNTING_UNCONFIRMED; HOLD_PRESERVED',flush=True)


def inside(profile,c,root,row,profile_path,expected):
    folder=Path(row['folder']);env={k:v for k,v in os.environ.items() if not k.startswith(('MERIT_LEGACY_IMPORT','MERIT_NATIVE_REUSE','MERIT_SAKANA_PREFIX','MERIT_CURRENT_COVERAGE','MERIT_CONTEXT_MODEL_BINDING'))}
    env.pop('CUDA_VISIBLE_DEVICES',None)
    paths=[Path(__file__).parent,Path(profile['study_source_root']),c.runtime/'worker',c.runtime,c.repo/'src',
        Path(env['PSCRATCH'])/'mesh/code/mesh-paper-grounding/src/researchbench_phase2']
    env['PYTHONPATH']=os.pathsep.join(map(str,paths))+os.pathsep+env.get('PYTHONPATH','')
    env.update(MERIT_WORKSPACE_OPERATOR_ACK='I_AUTHORIZE_THIS_SINGLE_TEST',MERIT_VLLM_MAX_NUM_SEQS='4',MERIT_EVIDENCE_CONCURRENCY='4')
    job=row['slurm_job_id'];command=['srun','--exact','-N','1','-n','1','-c','40','--mem=96G','--gpus-per-task=2','--cpu-bind=cores',
        '--chdir='+row['control'],'--output='+str(folder/'worker-stdout.log'),'--error='+str(folder/'worker-stderr.log'),
        str(Path(env['MERIT_VLLM_VENV'])/'bin/python'),'-B',str(Path(__file__).with_name('study_worker_v61.py')),
        str(profile_path),expected,row['control'],str(18000+int(job)%20000)]
    os.execvpe(command[0],command,env)


if __name__=='__main__':
    profile,c,root=context(a.profile,a.profile_sha)
    if a.mode!='inside':need(not os.environ.get('SLURM_JOB_ID'),'LOGIN_NODE_REQUIRED')
    if a.mode=='authorize':authorize(profile,c,root,a.profile_sha,a.confirmation)
    elif a.mode=='check':print('STUDY_SOURCE_AND_17_JOB_ACCOUNTING=PASS; NEW_ALLOCATIONS=0')
    elif a.mode=='start':start(profile,c,root,a.profile,a.profile_sha)
    elif a.mode=='account':
        with lock(root):settle(profile,c,root,a.nonce or json.loads(read(root/'study-budget-v87-A-extension.json'))['attempts'][-1]['nonce'])
    else:inside(profile,c,root,binding(profile,c,root,a.nonce),a.profile,a.profile_sha)
