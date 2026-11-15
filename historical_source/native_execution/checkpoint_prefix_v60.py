"""Verify and reuse genuine successful native stage receipts."""
import hashlib
import json
import os
from pathlib import Path

KEYS=('request','model','model_revision','root_drafts','expansions','max_depth','max_children','engine_sha256')


def read(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>16*1024*1024:raise ValueError('PRIVATE_PREFIX_FILE_REQUIRED')
    return path.read_bytes()
def sha(raw):return hashlib.sha256(raw).hexdigest()
def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()


def describe(source,manifest):
    source=Path(source);identity=json.loads(read(source/'identity.json'))
    if identity.get('checkpoint_source_sha256')!=manifest['source_sha256']['sakana_checkpoint_v58.py'] or identity.get('policy_sha256')!=manifest['source_sha256']['native_tune_v59.py']:raise ValueError('PREFIX_SOURCE_IDENTITY_CHANGED')
    paths=sorted(source.glob('[0-9][0-9][0-9].json'))
    if [p.name for p in paths]!=['001.json','002.json','003.json']:raise ValueError('EXACT_THREE_STAGE_PREFIX_REQUIRED')
    pins={'identity.json':sha(read(source/'identity.json'))}
    for index,path in enumerate(paths,1):
        raw=read(path);value=json.loads(raw);row=value['telemetry']
        proof=dict(payload=value.get('payload'),telemetry=row)
        if (value.get('sha256')!=sha(canonical(proof)) or row.get('call_index')!=index or row.get('finish_reason')!='stop'
            or row.get('stage')!=('draft_roots' if index==1 else 'score_root') or row.get('model')!=identity['model']
            or str(row.get('origin_job'))!='61303292'):raise ValueError('SUCCESSFUL_PREFIX_RECEIPT_REQUIRED')
        pins[path.name]=sha(raw)
    return dict(schema='merit-sakana-prefix-v60',origin_job='61303292',source=str(source),sha256=pins,completed_calls=3)


def adopt(root,identity,engine):
    from sakana_checkpoint_v58 import atomic
    descriptor=os.environ.get('MERIT_SAKANA_PREFIX_V60')
    if not descriptor:return
    raw=read(descriptor)
    if sha(raw)!=os.environ['MERIT_SAKANA_PREFIX_SHA_V60']:raise ValueError('PREFIX_DESCRIPTOR_CHANGED')
    value=json.loads(raw)
    if value.get('schema')!='merit-sakana-prefix-v60' or value.get('completed_calls')!=3:raise ValueError('EXACT_PREFIX_REQUIRED')
    source=Path(value['source']);root=Path(root)
    for name,pin in value['sha256'].items():
        if Path(name).name!=name or sha(read(source/name))!=pin:raise ValueError('ORIGINAL_PREFIX_CHANGED')
    previous=json.loads(read(source/'identity.json'))
    if any(previous.get(k)!=identity.get(k) for k in KEYS):raise ValueError('PREFIX_SCIENTIFIC_INPUTS_CHANGED')
    first=json.loads(read(source/'001.json'))['payload']['drafts']
    if len(first)!=2:raise ValueError('TWO_ORIGINAL_ROOTS_REQUIRED')
    for hypothesis in first:engine.validate_hypothesis(hypothesis)
    for name in ('002.json','003.json'):engine.validate_score(json.loads(read(source/name))['payload'])
    path=root/'identity.json'
    if path.exists():
        if json.loads(read(path))!=identity:raise ValueError('NEW_PREFIX_IDENTITY_CHANGED')
    else:atomic(path,identity)
    for name in ('001.json','002.json','003.json'):
        path=root/name;raw=read(source/name)
        if path.exists():
            if read(path)!=raw:raise ValueError('IMPORTED_PREFIX_RECEIPT_CHANGED')
        else:
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    atomic(root/'prefix-import.json',value)


def check_real(runtime,repo,descriptor,pin):
    """Replay the real prefix on CPU; never call a model."""
    import importlib.util,sys,tempfile
    from unittest.mock import patch
    sys.path[:0]=[str(runtime),str(Path(repo)/'runtime/native-auth-v29'),str(Path(repo)/'runtime/native-auth-v29/src')]
    raw=read(descriptor)
    if sha(raw)!=pin:raise ValueError('PINNED_PREFIX_DESCRIPTOR_CHANGED')
    source=Path(json.loads(raw)['source']);identity=json.loads(read(source/'identity.json'))
    if os.environ.get('MERIT_MODEL_REVISION')!=identity['model_revision']:raise ValueError('PREFIX_MODEL_REVISION_CHANGED')
    path=Path(repo)/'runtime/native-auth-v29/src/merit/backends/sakana/engine.py'
    spec=importlib.util.spec_from_file_location('actual_prefix_engine',path);engine=importlib.util.module_from_spec(spec);spec.loader.exec_module(engine)
    engine._merit_request_v29=lambda cls,*a,**kw:cls(*a,**kw)
    from sakana_checkpoint_v58 import install
    calls=[]
    class NoNetwork(RuntimeError):pass
    def deny(request,timeout):
        value=json.loads(request.data);calls.append(value['seed']-engine.SEED)
        if calls!=[4] or value['max_tokens']!=6144:raise ValueError('REAL_PREFIX_WAS_NOT_REUSED')
        raise NoNetwork('CPU_STOP_BEFORE_NETWORK')
    with tempfile.TemporaryDirectory(prefix='real-prefix-cpu-') as td:
        env=dict(MERIT_SAKANA_PREFIX_V60=str(descriptor),MERIT_SAKANA_PREFIX_SHA_V60=pin,MERIT_SAKANA_CHECKPOINT_V58=str(Path(td)/'cache'))
        with patch.dict(os.environ,env),patch.object(engine.urllib.request,'urlopen',deny):
            install(engine)
            try:
                engine.run_sakana(request=identity['request'],model=identity['model'],base_url='http://127.0.0.1:1/v1',output_dir=Path(td)/'output',timeout=4200,
                    **{k:identity[k] for k in ('root_drafts','expansions','max_depth','max_children')})
            except NoNetwork:pass
            else:raise ValueError('REAL_PREFIX_CPU_BOUNDARY_NOT_REACHED')
    print('REAL_SAKANA_PREFIX_CPU=PASS; REUSED=3; NETWORK_REQUESTS=0; SCIENTIFIC_TEXT_NOT_PRINTED')


def patch_checkpoint(raw):
    from transition_control import once
    text=raw.decode()
    text=once(text,'    prepare=install_policy(engine,active)','    prepare=install_policy(engine,active)\n    from native_attempts_v60 import install as capture\n    capture(engine,active,atomic)')
    text=once(text,"        path=root/'identity.json'","        from checkpoint_prefix_v60 import adopt\n        adopt(root,identity,engine)\n        path=root/'identity.json'")
    text=once(text,"self.timeout=min(self.timeout,max(.1,active['deadline']-time.monotonic()))","self.timeout=max(.1,active['deadline']-time.monotonic())")
    text=once(text,"        atomic(Path(kwargs['output_dir'])/'result.json',result)","        from native_attempts_v60 import record_history\n        record_history(result)\n        atomic(Path(kwargs['output_dir'])/'result.json',result)")
    return text.encode()
