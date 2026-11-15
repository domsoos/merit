"""Check actual engine receipts and preserve exact upstream scientific artifacts."""
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import types
from source_trace_v61 import canonical,fingerprint,need

CORE=('contracts','community_journal','community_prompts','community_validation','community_engine','community_model','materials_brief')


def read(path):
    path=Path(path)
    need(not path.is_symlink() and path.is_file() and path.stat().st_size<=16*1024*1024,'REGULAR_BOUNDED_ARTIFACT_REQUIRED')
    return path.read_bytes()


def sha(raw):return hashlib.sha256(raw).hexdigest()


def write(path,raw):
    path=Path(path);path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if path.exists() or path.is_symlink():
        need(read(path)==raw,'IMMUTABLE_STUDY_ARTIFACT_CHANGED');return
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())


def load_runtime(root,manifest_sha):
    root=Path(root);raw=read(root/'source-manifest.json');need(sha(raw)==manifest_sha,'RUNTIME_MANIFEST_CHANGED')
    meta=json.loads(raw);modules={}
    for name in CORE:
        path=root/(name+'.py');source=read(path);need(sha(source)==meta['source_sha256'][name+'.py'],'RUNTIME_SOURCE_CHANGED')
    for name in CORE:
        path=root/(name+'.py');source=read(path);module=sys.modules.get(name)
        if module is not None:
            need(Path(module.__file__).resolve()==path.resolve() and sha(read(module.__file__))==sha(source),'DIFFERENT_RUNTIME_ALREADY_LOADED')
        else:
            module=types.ModuleType(name);module.__file__=str(path);sys.modules[name]=module
            exec(compile(source,str(path),'exec'),module.__dict__)
        modules[name]=module
    return types.SimpleNamespace(root=root,manifest_sha256=manifest_sha,meta=meta,modules=modules,
        engine=modules['community_engine'],contracts=modules['contracts'],journal=modules['community_journal'],
        validation=modules['community_validation'])


def audit(runtime,root,pack,initial,level,seed,model,revision,backend='live'):
    root=Path(root);c=runtime.contracts
    need(backend in {'live','test_fixture'},'EXPLICIT_AUDIT_BACKEND_REQUIRED')
    identity=dict(protocol=c.PROTOCOL_VERSION,level=level,goal=pack['claim'],model=model,model_revision=revision,
        backend=backend,seed=seed,initial_sha256=fingerprint(initial),evidence_sha256=fingerprint(pack),
        feedback_sha256=fingerprint(()),novelty_policy_sha256=fingerprint(c.NOVELTY_POLICY))
    need(json.loads(read(root/'identity.json'))==identity,'ENGINE_IDENTITY_CHANGED')
    raw=read(root/'result.json');result=json.loads(raw);schedule=c.stages(level)
    need(all(result.get(k)==v for k,v in identity.items()) and result.get('status')=='COMPLETED'
         and result.get('community_executed') is True and result.get('completed_stages')==len(schedule)
         and result.get('protocol_model_calls')==len(schedule),'COMPLETED_ENGINE_BINDING_REQUIRED')
    prompts=runtime.modules['community_prompts'];papers={p['work_id']:p for p in pack['papers']}
    latest=copy.deepcopy(initial);history=[];kind_before=None;receipts=[]
    for index,stage in enumerate(schedule,1):
        kind,actor=stage['kind'],stage['actor']
        if kind!=kind_before:kind_before=kind;view=copy.deepcopy(latest);past=copy.deepcopy(history)
        system,user=prompts.prompt(kind,actor,pack['claim'],initial,view,past,fingerprint(pack),papers,())
        stage_seed=int.from_bytes(hashlib.sha256(('%d|%s|%s'%(seed,kind,actor)).encode()).digest()[:4],'big')
        expected=dict(system_prompt=system,user_prompt=user,model=model,seed=stage_seed,temperature=.2,max_tokens=4096)
        folder=root/('%02d-%s-%s'%(index,kind,actor));request=json.loads(read(folder/'request.json'));saved=json.loads(read(folder/'validated.json'))
        need(request==expected and saved.get('request_sha256')==fingerprint(request) and saved.get('backend')==backend
             and saved.get('output_sha256')==fingerprint(saved.get('output')),'STAGE_RECEIPT_CHANGED')
        incoming=[x['review_id'] for x in prompts.incoming(past,actor)] if kind=='rebuttal' else ()
        value=saved['output'];runtime.validation.validate(kind,value,actor,papers,expected_reviews=incoming)
        matches=[]
        for path in sorted(folder.glob('attempt-*-response.json')):
            response_raw=read(path);response=json.loads(response_raw)
            if response.get('model')!=model or response.get('finish_reason')!='stop':continue
            content=response.get('content')
            try:parsed=json.loads(content) if isinstance(content,str) else content
            except ValueError:continue
            if parsed==value:matches.append(sha(response_raw))
        need(matches,'MATCHING_LIVE_MODEL_RESPONSE_REQUIRED')
        receipts.append(dict(index=index,request_sha256=fingerprint(request),output_sha256=fingerprint(value),response_sha256=matches))
        history.append(dict(id='stage-%02d'%index,kind=kind,actor=actor,output=value))
        if kind in {'revision','evolution'}:latest[actor]=value
    need(result['result']==history[-1]['output'] and result['accounting']==runtime.journal.accounting(root),'FINAL_OR_ACCOUNTING_CHANGED')
    return result,dict(schema='merit-engine-audit-v61',result_artifact_sha256=sha(raw),stage_receipts=receipts,
        runtime_manifest_sha256=runtime.manifest_sha256,backend=backend,scientific_validity_certified=False)

