"""Execute missing real native runners concurrently, retaining completed outputs."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
from source_trace_v61 import canonical,need
from study_bindings_v61 import read,sha,write


def load_driver(runtime):
    runtime=Path(runtime);manifest=json.loads(read(runtime/'source-manifest.json'));path=runtime/'worker/merit_4native_driver_v29.py'
    need(sha(read(path))==manifest['source_sha256']['worker/merit_4native_driver_v29.py'],'NATIVE_DRIVER_SOURCE_CHANGED')
    # Importing the installed file leaves its __main__ selective-recovery hook inactive.
    spec=importlib.util.spec_from_file_location('study_actual_native_driver',path);driver=importlib.util.module_from_spec(spec);spec.loader.exec_module(driver)
    return driver


def plans(driver,runtime,budget):
    runtime=Path(runtime);selected=[]
    for system,command,limit in driver.plans():
        command=list(command)
        if system in {'cosci','sakana'}:
            expected='cosci.py' if system=='cosci' else 'sakana_runner.py'
            indexes=[i for i,value in enumerate(command) if Path(value).name==expected]
            need(len(indexes)==1,'EXACT_NATIVE_RUNNER_REQUIRED')
            command[indexes[0]]=str(Path(__file__).with_name('cosci_runner_v62.py')) if system=='cosci' else str(Path(__file__).with_name('sakana_checkpoint_v85.py'))
            if system=='cosci':
                binary=str(Path(__file__).with_name('cosci-native-v62'))
                if '--cosci-bin' in command:command[command.index('--cosci-bin')+1]=binary
                else:command+=['--cosci-bin',binary]
        if system=='sakana':
            flags=['--root-drafts','2','--expansions','6','--max-depth','3','--max-children','2','--timeout',str(budget)]
            command+=flags;limit=budget;driver.OPTIONS['sakana']=(flags,budget)
        selected.append((system,command,min(limit,budget)))
    return selected


def execute(runtime,request,attempt,budget,prior=None):
    """Run inside the owned authenticated science subprocess, never on a login node."""
    import signal
    from urllib.parse import urlsplit
    import re
    need(os.environ.get('SLURM_JOB_ID','').isdecimal() and os.environ.get('MERIT_WORKSPACE_OPERATOR_ACK')=='I_AUTHORIZE_THIS_SINGLE_TEST'
         and 1<=budget<=4200,'AUTHORIZED_NATIVE_STEP_REQUIRED')
    parsed=urlsplit(os.environ['MERIT_OPENAI_BASE_URL']);key=os.environ.get('MERIT_OPENAI_API_KEY','')
    need(parsed.scheme=='http' and parsed.hostname=='127.0.0.1' and parsed.path=='/v1' and parsed.port
         and not any((parsed.username,parsed.password,parsed.query,parsed.fragment))
         and re.fullmatch('[0-9a-f]{64}',key) and os.environ.get('OPENAI_API_KEY')==key,'PRIVATE_AUTHENTICATED_NATIVE_MODEL_REQUIRED')
    request,attempt=Path(request),Path(attempt);need(not attempt.exists() and attempt.is_absolute(),'NEW_NATIVE_ATTEMPT_REQUIRED')
    need(attempt.resolve().is_relative_to(Path(os.environ['PSCRATCH']).resolve()),'NATIVE_OUTPUT_MUST_USE_SCRATCH')
    driver=load_driver(runtime);_,request_sha,evidence_sha=driver.validate_request(request)
    inherited={}
    if prior:
        prior=Path(prior);previous=json.loads(read(prior/'native-manifest.json'))
        need(previous['request_sha256']==request_sha and previous['evidence_sha256']==evidence_sha
             and previous['model_revision']==os.environ['MERIT_MODEL_REVISION'],'PREVIOUS_NATIVE_INPUT_CHANGED')
        for row in previous['systems']:
            if row.get('completed') is not True:continue
            system=row['system'];raw=read(prior/system/'result.json')
            need(sha(raw)==row['result_sha256'] and (prior/system/'SUCCESS').is_file(),'PREVIOUS_NATIVE_SUCCESS_CHANGED')
            inherited[system]=(dict(row,imported=True,source_attempt=str(prior)),raw)
    selected=[p for p in plans(driver,runtime,budget) if p[0] not in inherited]
    stop=threading.Event()
    for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:stop.set())
    os.environ['MERIT_SAKANA_WALL_V58']=str(budget)
    os.environ.update(MERIT_COSCI_REQUEST_V62=str(request),MERIT_COSCI_REQUEST_SHA_V62=sha(read(request)))
    result=driver.execute(request,attempt,selected,base_url=os.environ['MERIT_OPENAI_BASE_URL'],model=os.environ['MERIT_SERVED_MODEL'],time_budget=budget,stop=stop)
    for system,(row,raw) in inherited.items():
        write(attempt/system/'result.json',raw);write(attempt/system/'SUCCESS',b'Reused from the preceding source-bound native attempt.\n');result['systems'].append(row)
    result['systems'].sort(key=lambda row:driver.SYSTEMS.index(row['system']))
    result.update(executed_systems=[p[0] for p in selected],imported_systems=list(inherited),
        native_engine_policy='Four installed native frameworks; Sakana retains two roots and six expansions.',
        cosci_source_policy='merit-native-mesh-tool-v62',
        source_manifest_sha256=sha(read(Path(runtime)/'source-manifest.json')))
    driver_manifest=attempt/'native-manifest.json'
    from community_journal import atomic
    atomic(driver_manifest,result)
    print('STUDY_NATIVE='+json.dumps(dict(completed=sum(r['completed'] for r in result['systems']),executed=len(selected),reused=len(inherited))),flush=True)
    return 0 if len(result['systems'])==4 and all(r['completed'] for r in result['systems']) else 3


if __name__=='__main__':
    os.umask(0o077)
    if len(sys.argv) not in (5,6):raise SystemExit('REQUIRE_RUNTIME_REQUEST_NEW_ATTEMPT_BUDGET_OPTIONAL_PRIOR')
    raise SystemExit(execute(*sys.argv[1:4],int(sys.argv[4]),sys.argv[5] if len(sys.argv)==6 else None))
