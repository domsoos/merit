"""Source-bound continuation context and private records; never allocate here."""
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import time
import types
from build_continue_v53 import inventory,checked
from preflight_continue_v53 import load,V49,V50,RID,accounting
from native_preflight_v53 import model_binding
from legacy_pack_v53 import read_import


def raw(path):
    mode=path.lstat()
    if not stat.S_ISREG(mode.st_mode) or mode.st_uid!=os.geteuid() or mode.st_mode & 0o077:
        raise ValueError('PRIVATE_CONTINUATION_RECORD_REQUIRED:'+path.name)
    return path.read_bytes()


def sha(value):return hashlib.sha256(value).hexdigest()


def context(path,expected):
    path=path.resolve();payload=raw(path)
    if sha(payload)!=expected:raise ValueError('PINNED_CPU_PROFILE_CHANGED')
    profile=json.loads(payload)
    if profile.get('allocation_enabled') is not False or profile.get('original_remaining_gpu_seconds')!=352:
        raise ValueError('EXACT_DISABLED_CPU_PROFILE_REQUIRED')
    if profile.get('cpu_native_checks')!={'actual_native_preflight':True,'coverage_context_cpu_verified':True,'model_calls':0,'gpu_allocations':0}:
        raise ValueError('ACTUAL_CPU_NATIVE_AND_CONTEXT_CHECKS_REQUIRED')
    if profile.get('model_binding_sha256')!=model_binding(os.environ):raise ValueError('MODEL_CONFIG_OR_TOKENIZER_CHANGED')
    repo=Path.home()/'merit';stage=Path(__file__).resolve().parent
    for name,pin in profile['launcher_source_sha256'].items():
        if Path(name).name!=name or sha(raw(stage/name))!=pin:raise ValueError('LAUNCH_SOURCE_CHANGED')
    checked(repo/'staging/control-v50/launch_v50.py',V50)
    c=load('c0_bound_v49',repo/'scripts/perlmutter/merit_workspace_interactive_v49.py',V49)
    c.B=c.load('c0_bound_base',repo/'scripts/perlmutter/merit_workspace_interactive_v32.py',c.BASE_SHA)
    runtime=Path(profile['runtime_root']);meta,_=inventory(repo,runtime,profile['runtime_manifest_sha256'])
    api=load('workspace_warm_exchange_v28',runtime/'worker/workspace_warm_exchange_v28.py',meta['source_sha256']['worker/workspace_warm_exchange_v28.py'])
    relay=c.load('c0_bound_relay',repo/'scripts/perlmutter/merit_warm_relay_v33.py',c.RELAY_SHA)
    supervisor=c.load('c0_bound_supervisor',repo/'staging/relay-v47/relay_supervisor_v47.py',c.SUPERVISOR_SHA)
    folder=c.B.ROOT/RID
    question=api.Exchange(folder/'warm-v28').read('request-000001')['text']
    if sha(question.encode())!=profile['question_sha256']:raise ValueError('WEBSITE_QUESTION_CHANGED')
    read_import(profile['legacy_root'],profile['legacy_descriptor_sha256'],question,runtime)
    parent=Path(os.environ['PSCRATCH'])/'merit/runs'/('warm-relay-c0-v58-'+RID)
    return types.SimpleNamespace(profile=profile,profile_path=path,profile_sha=expected,c=c,api=api,R=relay,S=supervisor,
        repo=repo,runtime=runtime,folder=folder,parent=parent,control=parent/'control',current=folder/'warm-v28',
        fresh=folder/'warm-v28.prepared-c0-v58',archive=folder/'warm-v28.saved-61295597',
        plan=folder/'c0-continuation-v58.json',hold=folder/'c0-native-reuse-hold-v58.json',
        quota=c.B.ROOT/'.warm-v28-quota/reservations.json')


def read(c,path):return json.loads(c.api._read_file(path,8*1024*1024))

def write(c,path,value):c.api._atomic(path,c.api.canonical(value))


@contextlib.contextmanager
def lock(c):
    fd=os.open(c.c.B.WORKSPACE/'.lock',os.O_RDWR|os.O_NOFOLLOW)
    try:
        mode=os.fstat(fd)
        if not stat.S_ISREG(mode.st_mode) or mode.st_uid!=os.geteuid():raise ValueError('EXISTING_OPERATOR_LOCK_REQUIRED')
        limit=time.monotonic()+5
        while True:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=limit:raise ValueError('WORKSPACE_LOCK_TIMEOUT')
                time.sleep(.05)
        yield
    finally:os.close(fd)


def old_hold(c):
    quota=read(c,c.quota);journal=read(c,c.folder/'interactive-binding-v49.json')
    if quota!={RID:journal['original_hold']} or quota[RID].get('reserved_gpu_seconds')!=14400:
        raise ValueError('OLD_HOLD_CHANGED')
    return sha(c.api.canonical(quota))


def fingerprint(c,ex):
    names=['manifest','control','status','queue','request-000001']
    if (ex.path/'science.json').exists():names.append('science')
    return sha(c.api.canonical({n:ex.read(n) for n in names}))


def prepared(c):
    plan=read(c,c.plan)
    if plan.get('profile_sha256')!=c.profile_sha or plan.get('old_hold_sha256')!=old_hold(c):raise ValueError('PREPARED_SOURCE_OR_OLD_HOLD_CHANGED')
    current=c.api.Exchange(c.fresh if c.fresh.exists() else c.current);scratch=c.api.Exchange(c.control)
    relay=c.R.Relay(c.api,current,scratch)
    if sha(c.api._read_file(c.parent/'workspace-request.json'))!=plan['workspace_sha256']:
        raise ValueError('STAGED_WORKSPACE_REQUEST_CHANGED')
    return plan,relay
