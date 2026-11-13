"""Read-only continuation admission. No start/inside mode exists in this file."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import types
from build_continue_v53 import inventory,checked,sha
from legacy_pack_v53 import read_import,RID
from native_preflight_v53 import check as native_check,model_binding
from parallel_review import checkpoint

V49='d935c5368ee14e6ce0bc9029620c28568b558d880005e263cdcec808a90464b5'
V50='cf5c839baa6ce30a8c6da6fd1c11258247a2285668156df8a3084ff21e0f5a77'
JOBS={'61096232':'v31','61096463':'v32','61097895':'v33','61103806':'v34',
      '61173656':'v40','61176981':'v42','61186355':'v44','61194734':'v46','61224068':'v49'}


def load(name,path,expected):
    raw=checked(path,expected);module=types.ModuleType(name);module.__file__=str(path)
    sys.modules[name]=module;exec(compile(raw,str(path),'exec'),module.__dict__);return module


def accounting(controller,run=subprocess.run):
    history=[controller.terminal_record(job,'merit-warm-int-'+version+'-'+RID[:8]) for job,version in JOBS.items()]
    if sum(2*int(row['ElapsedRaw']) for row in history)!=14048:raise ValueError('NINE_JOB_ACCOUNTING_CHANGED')
    queued=run(['squeue','-h','-u',controller.B.OWNER,'-o','%i|%60j|%T'],check=True,capture_output=True,text=True,timeout=30)
    for line in queued.stdout.splitlines():
        fields=[part.strip() for part in line.split('|')]
        if len(fields)>1 and fields[1].startswith('merit-warm-') and RID[:8] in fields[1]:
            raise ValueError('ACTIVE_OLD_RUN_ALLOCATION_REQUIRES_RECONCILIATION')
    return history


def preflight(repo,runtime,runtime_sha,legacy,legacy_sha,output):
    if not runtime.is_absolute() or not legacy.is_absolute():raise ValueError('ABSOLUTE_RUNTIME_AND_LEGACY_PATHS_REQUIRED')
    if os.environ.get('SLURM_JOB_ID'):raise ValueError('READ_ONLY_PREFLIGHT_FROM_LOGIN_SHELL_REQUIRED')
    meta,files=inventory(repo,runtime,runtime_sha)
    if meta.get('legacy_evidence_resume_installed') is not True or meta.get('requires_new_authorized_hold') is not True:
        raise ValueError('CONTINUATION_RUNTIME_REQUIRED')
    controller=load('continue_v49',repo/'scripts/perlmutter/merit_workspace_interactive_v49.py',V49)
    checked(repo/'staging/control-v50/launch_v50.py',V50)
    controller.B=controller.load('continue_base32',repo/'scripts/perlmutter/merit_workspace_interactive_v32.py',controller.BASE_SHA)
    worker='worker/workspace_warm_exchange_v28.py'
    exchange=load('workspace_warm_exchange_v28',runtime/worker,meta['source_sha256'][worker])
    def read(path):return json.loads(exchange._read_file(path,4*1024*1024))
    folder=controller.B.ROOT/RID
    journal=read(folder/'interactive-binding-v49.json')
    quota=read(controller.B.ROOT/'.warm-v28-quota/reservations.json')
    if quota!={RID:journal['original_hold']} or quota[RID].get('reserved_gpu_seconds')!=14400 or quota[RID].get('state')!='HELD':
        raise ValueError('ORIGINAL_BUDGET_HOLD_CHANGED')
    history=accounting(controller)
    old=exchange.Exchange(Path(os.environ['PSCRATCH'])/'merit/runs'/('warm-relay-v49-'+RID)/'control')
    signed=old.owned('domsoos');request=old.read('request-000001')
    status=old.read('status');claim=old.read('worker-claim')
    if signed.get('run_id')!=RID or status.get('state')!='EXPIRED' or claim.get('slurm_job_id')!='61224068' or status.get('instance')!=claim.get('instance'):
        raise ValueError('TERMINATED_LEGACY_EXCHANGE_REQUIRED')
    workspace=read(folder/'workspace-request.json')
    if workspace.get('id')!=RID or workspace.get('request',{}).get('question')!=request['text'] or str(workspace.get('request',{}).get('community_level','')).upper()!='C0':
        raise ValueError('EXACT_ORIGINAL_C0_WORKSPACE_REQUEST_REQUIRED')
    descriptor,pack,review=read_import(legacy,legacy_sha,request['text'],runtime)
    missing=[name for name in ('MERIT_MODEL_REVISION','MERIT_MAX_MODEL_LEN','MERIT_MODEL_PATH','MERIT_VLLM_VENV') if not os.environ.get(name,'').strip()]
    if missing:raise ValueError('MISSING_CONFIG_NAMES='+','.join(missing))
    if not os.environ['MERIT_MAX_MODEL_LEN'].isdigit() or int(os.environ['MERIT_MAX_MODEL_LEN'])<8192:
        raise ValueError('MODEL_CONTEXT_BELOW_COMMUNITY_MINIMUM')
    model=Path(os.environ['MERIT_MODEL_PATH'])
    for name in ('tokenizer.json','tokenizer_config.json'):
        if not (model/name).is_file():raise ValueError('TOKENIZER_ASSET_MISSING:'+name)
    checks=native_check(repo,runtime,request['text'],pack,review,os.environ)
    source_names=('continue_context_v53.py','continue_state_v53.py','continue_launch_v53.py','continue_account_v53.py',
        'preflight_continue_v53.py','native_preflight_v53.py','build_continue_v53.py','legacy_pack_v53.py','evidence_api.py','parallel_review.py')
    launch_pins={name:sha((Path(__file__).resolve().parent/name).read_bytes()) for name in source_names}
    profile=dict(schema='merit-c0-continuation-cpu-preflight-v53',run_id=RID,
        original_hold_gpu_seconds=14400,original_spent_gpu_seconds=14048,original_remaining_gpu_seconds=352,
        original_hold_unchanged=True,prior_terminal_jobs=history,
        runtime_manifest_sha256=runtime_sha,legacy_descriptor_sha256=legacy_sha,
        runtime_root=str(runtime),legacy_root=str(legacy),launcher_source_sha256=launch_pins,
        cpu_native_checks=checks,model_binding_sha256=model_binding(os.environ),
        original_controller_sha256=V49,original_launcher_sha256=V50,
        private_worker_entrypoint_sha256=meta['source_sha256']['worker/pilot_worker_v46.py'],
        question_sha256=sha(request['text'].encode()),proposed_new_gpus=2,proposed_new_wall_seconds=3600,
        proposed_separate_hold_gpu_seconds=7200,requires_explicit_new_hold_authorization=True,
        allocation_enabled=False,live_tokenizer_canary_verified=False,current_coverage_required=True,
        native_execution_verified=False,community_execution_verified=False,model_calls=0,gpu_allocations=0)
    output.parent.mkdir(mode=0o700,parents=True,exist_ok=True);checkpoint(output,profile)
    print('C0_CONTINUATION_CPU_PREFLIGHT=PASS; TERMINAL_JOBS=9; OLD_HOLD_UNCHANGED; OLD_GPU_SECONDS_LEFT=352; NEW_HOLD_REQUIRED=TRUE; START_DISABLED=TRUE; NEW_ALLOCATIONS=0')
    return profile

if __name__=='__main__':
    os.umask(0o077);parser=argparse.ArgumentParser()
    for name in ('runtime','runtime-sha','legacy','legacy-sha','output'):parser.add_argument('--'+name,required=True)
    args=parser.parse_args()
    preflight(Path.home()/'merit',Path(args.runtime),args.runtime_sha,Path(args.legacy),args.legacy_sha,Path(args.output))
