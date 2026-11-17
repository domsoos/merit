"""Separate study budget, one owned interactive allocation at a time."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import secrets
import sys
import time
from source_trace_v61 import canonical,need
from study_bindings_v61 import read,sha

CAP=28800


def context(path,expected):
    path=Path(path);raw=read(path);need(sha(raw)==expected,'EXECUTION_PROFILE_CHANGED');profile=json.loads(raw)
    need(profile.get('schema')=='merit-study-execution-v62' and profile.get('study_gpu_seconds_cap')==CAP,'EXACT_STUDY_PROFILE_REQUIRED')
    stage=Path(__file__).resolve().parent
    for folder,key in ((stage,'execution_source_sha256'),(Path(profile['study_source_root']),'source_sha256')):
        for name,pin in profile[key].items():need(Path(name).name==name and sha(read(folder/name))==pin,'STUDY_SOURCE_CHANGED')
    need(sha(read(Path(profile['study_root'])/'study-plan.json'))==profile['study_plan_artifact_sha256'],'STUDY_PLAN_CHANGED')
    c0=Path.home()/'merit/staging/c0-v60';sys.path.insert(0,str(c0))
    from continue_context_v53 import context as original,old_hold
    c=original(c0/'continuation-cpu-plan.json',profile['c0_profile_sha256'])
    need(old_hold(c)==profile['original_hold_sha256'] and sha(read(c.hold))==profile['completed_c0_hold_sha256'],'PREVIOUS_BUDGET_CHANGED')
    from preflight_continue_v53 import accounting
    from control_resume_v60 import audit
    from continue_account_v53 import terminal
    accounting(c.c);rows,_=audit(c);need(len(rows)==7,'PREVIOUS_C0_JOB_COUNT_CHANGED')
    plan=json.loads(read(c.plan));row=terminal(c,'61308855',plan['job_name'])
    need(row['State']=='COMPLETED' and row['ElapsedRaw']=='2470','COMPLETED_C0_ACCOUNTING_CHANGED')
    root=Path(profile['study_root']);need(root.resolve().is_relative_to(Path(os.environ['PSCRATCH']).resolve()),'STUDY_ROOT_MUST_USE_SCRATCH')
    return profile,c,root


@contextlib.contextmanager
def lock(root):
    guard=os.open(Path(root)/'.execution.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:fcntl.flock(guard,fcntl.LOCK_SH|fcntl.LOCK_NB)
    except BaseException:os.close(guard);raise
    fd=os.open(Path(root)/'.execution-v67-A.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('STUDY_OPERATOR_ACTION_ALREADY_RUNNING') from None
        yield
    finally:os.close(fd);os.close(guard)


def save(c,path,value):c.api._atomic(path,canonical(value))


def identity(profile,expected):
    return dict(schema='merit-study-budget-v62',profile_sha256=profile['budget_parent_profile_sha256'],study_sha256=profile['study_sha256'],
        total_cap_gpu_seconds=CAP,gpus=2,max_wall_seconds_per_allocation=7200,automatic_reallocation=False)


def authorize(profile,c,root,expected,confirmation):
    need(confirmation=='I_AUTHORIZE_V67_A_28800_GPU_SECONDS','EXPLICIT_STUDY_BUDGET_APPROVAL_REQUIRED')
    path=root/'study-budget-v67-A.json';base=identity(profile,expected)
    with lock(root):
        if path.exists():
            budget=json.loads(read(path));need(all(budget.get(k)==v for k,v in base.items()),'IMMUTABLE_STUDY_BUDGET_CHANGED')
        else:save(c,path,dict(base,attempts=[],authorized_at=time.time()))
    print('SEPARATE_STUDY_CAP_AUTHORIZED=28800; C0_BUDGET_UNCHANGED; NEW_ALLOCATIONS=0')


def budget(profile,root,expected):
    value=json.loads(read(root/'study-budget-v67-A.json'));base=identity(profile,expected)
    need(all(value.get(k)==v for k,v in base.items()),'EXACT_AUTHORIZED_STUDY_HOLD_REQUIRED')
    need(all(row.get('state')=='ACCOUNTED' for row in value['attempts']),'PREVIOUS_STUDY_ALLOCATION_UNSETTLED')
    spent=sum(row['spent_gpu_seconds'] for row in value['attempts']);need(0<=spent<=CAP,'STUDY_CAP_EXCEEDED')
    return value,spent


def reserve(profile,c,root,expected):
    need(profile.get('budget_parent_profile_sha256')=='df9e0290706ddda4ff988caefeb1c071029a5355225076d3ee4cc5e283df71f8','EXACT_PARENT_BUDGET_REQUIRED')
    value,spent=budget(profile,root,expected);wall=min(7200,((CAP-spent)//120)*60)
    need(wall>=900,'INSUFFICIENT_STUDY_BUDGET_FOR_ANOTHER_START')
    nonce=secrets.token_hex(8);folder=root/'allocations'/nonce;folder.mkdir(mode=0o700,parents=True,exist_ok=False)
    control=folder/'control'
    c.api.Exchange.create(control,run_id=secrets.token_hex(16),owner=c.c.B.OWNER,
        model=profile['model'],wall_seconds=wall,idle_seconds=1,max_turns=1)
    row=dict(state='REQUESTED',nonce=nonce,job_name='merit-study-v67-A-'+profile['study_sha256'][:8]+'-'+nonce,
        wall_seconds=wall,reserved_gpu_seconds=2*wall,requested_at=time.time(),control=str(control),folder=str(folder))
    row.update(execution_profile_sha256=expected,budget_authorization_profile_sha256=profile['budget_parent_profile_sha256'])
    value['attempts'].append(row);save(c,root/'study-budget-v67-A.json',value)
    return row


def settle(profile,c,root,nonce):
    from continue_account_v53 import discover,terminal
    for attempt in range(8):
        value=json.loads(read(root/'study-budget-v67-A.json'));row=next(r for r in value['attempts'] if r['nonce']==nonce)
        try:
            job=row.get('slurm_job_id') or discover(c,row);record=terminal(c,job,row['job_name'])
            spent=2*int(record['ElapsedRaw']);need(spent<=row['reserved_gpu_seconds'],'STUDY_ATTEMPT_EXCEEDED_RESERVATION')
            row.update(state='ACCOUNTED',slurm_job_id=job,spent_gpu_seconds=spent,terminal_allocation=record)
            total=sum(r['spent_gpu_seconds'] for r in value['attempts']);need(total<=CAP,'STUDY_CAP_EXCEEDED')
            save(c,root/'study-budget-v67-A.json',value)
            print('STUDY_ALLOCATION_ACCOUNTED; GPU_SECONDS='+str(spent)+'; TOTAL='+str(total)+'; CAP=28800')
            return
        except ValueError as error:
            if attempt==7 or not str(error).startswith(('WAIT_FOR_TERMINAL_ACCOUNTING:','PRIOR_ALLOCATION_NOT_CONFIRMED_RELEASED:')):raise
            time.sleep(2)
