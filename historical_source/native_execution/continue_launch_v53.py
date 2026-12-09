"""One explicit, separately authorized C0 allocation with the pinned V47 supervisor."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
if __name__=='__main__':
    os.umask(0o077);p=argparse.ArgumentParser();p.add_argument('mode',choices=('prepare','authorize','check','start','inside'))
    p.add_argument('--profile',type=Path,required=True);p.add_argument('--profile-sha',required=True)
    p.add_argument('--confirmation');p.add_argument('--nonce');a=p.parse_args()
    import hashlib,stat
    profile=json.loads(a.profile.read_bytes())
    if a.profile.is_symlink() or hashlib.sha256(a.profile.read_bytes()).hexdigest()!=a.profile_sha:
        raise ValueError('CPU_PROFILE_HASH_CHANGED')
    required={'continue_context_v53.py','continue_state_v53.py','continue_launch_v53.py','continue_account_v53.py',
        'preflight_continue_v53.py','native_preflight_v53.py','build_continue_v53.py','legacy_pack_v53.py','evidence_api.py','parallel_review.py','completion_policy.py','context_policy.py','transition_control.py','native_control_v58.py','control_timeout_v59.py','control_resume_v60.py'}
    if set(profile['launcher_source_sha256'])!=required:raise ValueError('EXACT_LAUNCH_SOURCE_CLOSURE_REQUIRED')
    for name,pin in profile['launcher_source_sha256'].items():
        path=Path(__file__).resolve().parent/name;mode=path.lstat()
        if not stat.S_ISREG(mode.st_mode) or mode.st_uid!=os.geteuid() or mode.st_mode & 0o077 or hashlib.sha256(path.read_bytes()).hexdigest()!=pin:
            raise ValueError('PINNED_LAUNCH_SOURCE_CHANGED')

from continue_context_v53 import context,lock,read,write,prepared,old_hold
from continue_state_v53 import prepare,authorize,reserve,held
from continue_account_v53 import finalize
from native_preflight_v53 import model_binding
from completion_policy import ObservedRelay,outcome


def bind(c,nonce):
    plan,relay=prepared(c)
    job=os.environ.get('SLURM_JOB_ID','')
    if not job.isdecimal() or plan['nonce']!=nonce or plan['state']!='ALLOCATION_REQUEST_RESERVED':
        raise ValueError('EXACT_AUTHORIZED_CONTINUATION_BINDING_REQUIRED')
    c.c.JOB_NAME=plan['job_name'];c.c.local_path=lambda:c.control;c.c.B.protocol=lambda:c.api
    info=c.c.allocation_info(job)
    if info['NodeList']=='nid200305':raise ValueError('EXCLUDED_NODE_ASSIGNED')
    with lock(c):
        current,relay=prepared(c);hold=held(c,current)
        if current!=plan:raise ValueError('INTENT_CHANGED_DURING_BINDING')
        with c.R.bounded_lock(c.api,relay.cfs),c.R.bounded_lock(c.api,relay.scratch):
            if (c.control/'worker-claim.json').exists():raise ValueError('WORKER_ALREADY_CLAIMED')
            relay.scratch.write('allocation-binding',dict(slurm_job_id=job,allocation=info))
            journal=dict(schema='merit-c0-binding-v53',run_id=c.profile['run_id'],allocation=info,
                profile_sha256=c.profile_sha,separate_hold=hold,old_hold_unchanged=True)
            write(c,c.folder/'c0-binding-v60.json',journal)
            dispatch=read(c,c.folder/'dispatch.json');dispatch.update(state='SLURM_JOB_ASSIGNED',
                slurm_job_id=job,allocation_qos=info['QOS'],interactive_bound_at=time.time())
            write(c,c.folder/'dispatch.json',dispatch)
            current.update(state='ALLOCATION_BOUND',slurm_job_id=job,bound_at=time.time());write(c,c.plan,current)
    return info


def worker_command(c,info):
    environment=dict(os.environ);environment.pop('CUDA_VISIBLE_DEVICES',None)
    paths=[c.runtime/'worker',c.runtime,c.repo/'src',Path(environment['PSCRATCH'])/'mesh/code/mesh-paper-grounding/src/researchbench_phase2']
    environment['PYTHONPATH']=os.pathsep.join(map(str,paths))+os.pathsep+environment.get('PYTHONPATH','')
    environment.update(MERIT_WORKSPACE_OPERATOR_ACK='I_AUTHORIZE_THIS_SINGLE_TEST',
        MERIT_WARM_V29_MANIFEST_SHA256=c.profile['runtime_manifest_sha256'],
        MERIT_LEGACY_IMPORT_V53=c.profile['legacy_root'],MERIT_LEGACY_IMPORT_SHA256=c.profile['legacy_descriptor_sha256'],
        MERIT_VLLM_MAX_NUM_SEQS='4',MERIT_EVIDENCE_CONCURRENCY='4')
    environment.update(MERIT_CURRENT_COVERAGE_V56=c.profile['current_coverage_path'],MERIT_CURRENT_COVERAGE_SHA_V56=c.profile['current_coverage_sha256'],MERIT_CONTEXT_MODEL_BINDING_V56=c.profile['model_binding_sha256'])
    environment.update(MERIT_NATIVE_REUSE_V58=c.profile['native_reuse_path'],MERIT_NATIVE_REUSE_SHA_V58=c.profile['native_reuse_sha256'],MERIT_SAKANA_CHECKPOINT_V58=c.profile['sakana_checkpoint_root'])
    environment.update(MERIT_SAKANA_PREFIX_V60=c.profile['prefix_path'],MERIT_SAKANA_PREFIX_SHA_V60=c.profile['prefix_sha256'])
    job=info['JobId']
    command=['srun','--exact','-N','1','-n','1','-c','40','--mem=96G','--gpus-per-task=2','--cpu-bind=cores',
        '--chdir='+str(c.control),'--output='+str(c.parent/'worker-stdout.log'),'--error='+str(c.parent/'worker-stderr.log'),
        str(Path(environment['MERIT_VLLM_VENV'])/'bin/python'),str(c.runtime/'worker/pilot_worker_v46.py'),
        '--control',str(c.control),'--port',str(18000+int(job)%20000),'--science-root',str(c.runtime)]
    return command,environment



def start(c):
    environment={k:v for k,v in os.environ.items() if not k.startswith(('SBATCH_','SALLOC_'))}
    if model_binding(environment)!=c.profile['model_binding_sha256']:raise ValueError('MODEL_CONFIG_CHANGED_BEFORE_LAUNCH')
    plan,relay=reserve(c)
    core=str(Path(environment['PSCRATCH'])/'merit/envs/core/bin/python')
    command=['salloc','--exclude=nid200305','--account=m5216_g','--qos=shared_interactive',
        '--nodes=1','--ntasks=1','--cpus-per-task=64','--gpus=2','--constraint=gpu&hbm80g',
        '--time=01:30:00','--immediate=360','--job-name='+plan['job_name'],core,str(Path(__file__).resolve()),
        'inside','--profile',str(c.profile_path),'--profile-sha',c.profile_sha,'--nonce',plan['nonce']]
    process=subprocess.Popen(command,env=environment)
    def record_exit(code,**fields):
        with lock(c):
            current=read(c,c.plan);current.update(state='SALLOC_COMMAND_EXITED',exit_code=code,ended_at=time.time(),**fields)
            write(c,c.plan,current)
    primary=None
    try:
        code=c.S.monitor(process,ObservedRelay(c,relay),record_exit=record_exit,
            report=lambda **fields:print('C0_SUPERVISOR='+json.dumps(fields,sort_keys=True),flush=True))
        if not read(c,c.plan).get('relay_final_sync_verified'):raise ValueError('FINAL_RELAY_SYNC_UNVERIFIED')
        if code:raise SystemExit(code)
        if not outcome(c):raise SystemExit(3)
    except BaseException as failure:
        primary=failure;raise
    finally:finalize(c,primary)

if __name__=='__main__':
    c=context(a.profile,a.profile_sha)
    if a.mode!='inside' and os.environ.get('SLURM_JOB_ID'):raise ValueError('LOGIN_NODE_REQUIRED')
    if a.mode=='prepare':prepare(c)
    elif a.mode=='authorize':authorize(c,a.confirmation)
    elif a.mode=='check':
        plan,relay=prepared(c);relay.cycle();print('CONTINUATION_RELAY=PASS; NO_ALLOCATION_STARTED')
    elif a.mode=='start':start(c)
    else:
        info=bind(c,a.nonce);command,environment=worker_command(c,info);os.execvpe(command[0],command,environment)
