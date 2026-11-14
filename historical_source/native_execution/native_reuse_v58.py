"""Reuse three proven outputs and execute only Sakana with explicit parameters."""
import hashlib
import json
import os
from pathlib import Path
import time
from sakana_checkpoint_v58 import read,sha,canonical,atomic

PARAMETERS=['--root-drafts','2','--expansions','6','--max-depth','3','--max-children','2','--timeout','600']


def verified_bundle(path,pin):
    raw=read(path)
    if sha(raw)!=pin:raise ValueError('NATIVE_REUSE_DESCRIPTOR_CHANGED')
    bundle=json.loads(raw)
    if bundle.get('schema')!='merit-three-native-reuse-v58' or bundle.get('origin_job')!='61295597':raise ValueError('EXACT_NATIVE_REUSE_REQUIRED')
    source=Path(bundle['source'])
    for name,digest in bundle['sha256'].items():
        rel=Path(name)
        if rel.is_absolute() or '..' in rel.parts or sha(read(source/rel))!=digest:raise ValueError('ORIGINAL_NATIVE_ARTIFACT_CHANGED')
    return bundle


def inspect(source,question=None,repo=None):
    if repo:
        cmd=json.loads(read(Path(repo)/'runtime/native-auth-v29/commands.json'))['systems']['sakana']['command']
        if sum(Path(v).name=='sakana_runner.py' for v in cmd)!=1:raise ValueError('INSTALLED_SAKANA_COMMAND_REQUIRED')
    source=Path(source);request=read(source/'native-input.json');document=json.loads(request)
    if question is not None and document['metadata'].get('scientist_question')!=question:raise ValueError('ORIGINAL_NATIVE_QUESTION_CHANGED')
    manifest=json.loads(read(source/'native/native-manifest.json'))
    evidence=document['metadata']['evidence_pack']
    if manifest.get('request_sha256')!=sha(request) or manifest.get('evidence_sha256')!=sha(evidence.encode()):raise ValueError('ORIGINAL_NATIVE_BINDING_CHANGED')
    records={r['system']:r for r in manifest['systems']};pins={name:sha(read(source/name)) for name in ('native-input.json','native/native-manifest.json')}
    for system in ('direct','cosci','robin'):
        row=records[system];name='native/'+system+'/result.json';raw=read(source/name);result=json.loads(raw)
        hypothesis=result.get('final_hypothesis') or result.get('hypothesis')
        if (row.get('exit_code')!=0 or row.get('timed_out') is not False or row.get('error_class') is not None
            or row.get('result_sha256')!=sha(raw) or result.get('status')!='completed'
            or result.get('system')!=system or not isinstance(hypothesis,str) or not hypothesis.strip() or len(hypothesis)>20000
            or (source/('native/'+system+'/FAILED')).exists()):raise ValueError('PROVEN_NATIVE_SUCCESS_REQUIRED:'+system)
        if system=='cosci':
            if result.get('native_return_code')!=0 or result.get('architecture')!='co_scientist':raise ValueError('COSCI_NATIVE_SUCCESS_REQUIRED')
        elif row.get('completed') is not True or not (source/('native/'+system+'/SUCCESS')).is_file():raise ValueError('ORIGINAL_NATIVE_SUCCESS_MARKER_REQUIRED')
        pins[name]=sha(raw)
    return dict(schema='merit-three-native-reuse-v58',origin_job='61295597',source=str(source),sha256=pins,
        request_sha256=sha(request),model_revision=manifest.get('model_revision'),evidence_sha256=manifest['evidence_sha256'],systems=['direct','cosci','robin'],
        cosci_completion_proof='EXIT_ZERO_COMPLETED_RESULT_NATIVE_RETURN_ZERO',sakana_parameters=PARAMETERS)


def progress(session):
    if not session.environment.get('MERIT_NATIVE_REUSE_V58'):return False
    path=Path(session.environment['MERIT_SAKANA_CHECKPOINT_V58'])/'progress.json'
    try:value=json.loads(read(path))
    except (OSError,ValueError):return False
    stage=value.get('stage');done=value.get('completed_calls');total=value.get('total_calls')
    if stage not in {'DRAFT_ROOTS','SCORE_ROOT','EXPAND','SCORE_CHILD','FINAL_SELECT'} or type(done) is not int or type(total) is not int or not 0<=done<=total==16:return False
    session.publish('NATIVE_RUNNING',native_completed=3,sakana_stage=stage,sakana_completed_calls=done,sakana_total_calls=total)
    return True


def install(driver):
    def execute(request,root,plans_value,*,base_url,model,time_budget=1800,stop=None):
        bundle=verified_bundle(os.environ['MERIT_NATIVE_REUSE_V58'],os.environ['MERIT_NATIVE_REUSE_SHA_V58'])
        if bundle.get('model_revision')!=os.environ.get('MERIT_MODEL_REVISION') or sha(read(request))!=bundle['request_sha256']:raise ValueError('NATIVE_REUSE_REQUEST_CHANGED')
        root=Path(root)
        if not root.is_absolute() or root.exists() or root.is_symlink():raise ValueError('NEW_NATIVE_DIRECTORY_REQUIRED')
        root.mkdir(mode=0o700);source=Path(bundle['source']);prior=json.loads(read(source/'native/native-manifest.json'))
        rows=[]
        for system in bundle['systems']:
            directory=root/system;directory.mkdir(mode=0o700)
            raw=read(source/('native/'+system+'/result.json'))
            with (directory/'result.json').open('xb') as stream:stream.write(raw)
            (directory/'SUCCESS').write_text('Recovered proven completion from job 61295597; not a new execution.\n')
            row=dict(next(r for r in prior['systems'] if r['system']==system),completed=True,completion_proof=('COSCI_RESULT_AND_EXIT' if system=='cosci' else 'ORIGINAL_DRIVER_RECEIPT'),
                imported=True,origin_job='61295597',executed_in_this_job=False)
            rows.append(row)
        manifest=dict(prior,systems=rows,native_parameters={'sakana':dict(flags=PARAMETERS,wall_timeout_seconds=time_budget)},
            imported_systems=bundle['systems'],origin_job='61295597',origin_manifest_sha256=bundle['sha256']['native/native-manifest.json'],recovery_descriptor_sha256=os.environ['MERIT_NATIVE_REUSE_SHA_V58'],executed_systems_in_this_job=['sakana'],parallelism=1,wall_budget_seconds=time_budget)
        atomic(root/'native-manifest.json',manifest)
        selected=next(p for p in plans_value if p[0]=='sakana');command=list(selected[1])
        indices=[i for i,v in enumerate(command) if Path(v).name=='sakana_runner.py']
        if len(indices)!=1:raise ValueError('INSTALLED_SAKANA_COMMAND_REQUIRED')
        command[indices[0]]=str(Path(__file__).with_name('sakana_checkpoint_v58.py'));command+=PARAMETERS
        print('NATIVE_REUSED=3; EXECUTING=sakana; ROOTS=2; EXPANSIONS=6',flush=True)
        import threading
        stop=stop or threading.Event();deadline=time.monotonic()+time_budget
        os.environ['MERIT_SAKANA_WALL_V58']=str(time_budget)
        row=driver.run_system(('sakana',command,time_budget),Path(request),root,base_url,model,deadline,stop)
        rows.append(dict(row,imported=False,executed_in_this_job=True))
        manifest['systems']=rows;atomic(root/'native-manifest.json',manifest)
        return manifest
    driver.execute=execute
