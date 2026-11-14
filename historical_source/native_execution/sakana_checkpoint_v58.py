"""Checkpoint real Sakana responses, preserving stage inputs, seeds and usage."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time


def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def sha(raw):return hashlib.sha256(raw).hexdigest()
def read(path):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>16*1024*1024:raise ValueError('INVALID_NATIVE_CHECKPOINT')
    return path.read_bytes()
def atomic(path,value):
    path=Path(path);path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.checkpoint-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as stream:
            os.fchmod(stream.fileno(),0o600);stream.write(canonical(value));stream.flush();os.fsync(stream.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def install(engine):
    original_run=engine.run_sakana;original_chat=engine.LocalOpenAIClient.chat
    active={}
    from native_tune_v59 import install_policy
    prepare=install_policy(engine,active)
    def chat(self,**kwargs):
        kwargs=prepare(kwargs)
        root=active['root'];index=self.call_index+1
        signature=sha(canonical(dict(model=self.model,call_index=index,seed=engine.SEED+index,**kwargs)))
        path=root/('%03d.json'%index)
        atomic(root/'progress.json',dict(stage=kwargs['stage'].upper(),completed_calls=self.call_index,total_calls=active['calls']))
        if path.exists():
            saved=json.loads(read(path))
            if saved.get('signature')!=signature or saved.get('sha256')!=sha(canonical(dict(payload=saved.get('payload'),telemetry=saved.get('telemetry')))):raise ValueError('SAKANA_CHECKPOINT_INPUT_OR_OUTPUT_CHANGED')
            row=saved['telemetry']
            if row.get('call_index')!=index or row.get('stage')!=kwargs['stage'] or row.get('model')!=self.model or row.get('finish_reason')!='stop':raise ValueError('SAKANA_CHECKPOINT_TELEMETRY_CHANGED')
            self.call_index=index;self.telemetry.append(dict(row,cache_hit=True));value=saved['payload'];active['cached']+=1
        else:
            self.timeout=min(self.timeout,max(.1,active['deadline']-time.monotonic()))
            if self.timeout<1:raise TimeoutError('SAKANA_CHECKPOINT_DEADLINE')
            active['executed']+=1
            value=original_chat(self,**kwargs)
            if self.telemetry[-1].get('finish_reason')!='stop':raise ValueError('SAKANA_INCOMPLETE_MODEL_RESPONSE')
            row=dict(self.telemetry[-1],origin_job=os.environ.get('SLURM_JOB_ID'))
            self.telemetry[-1]=row
            proof=dict(payload=value,telemetry=row)
            atomic(path,dict(signature=signature,sha256=sha(canonical(proof)),**proof))
        atomic(root/'progress.json',dict(stage=kwargs['stage'].upper(),completed_calls=self.call_index,total_calls=active['calls']))
        print('SAKANA_STAGE='+json.dumps(dict(stage=kwargs['stage'],completed_calls=self.call_index,total_calls=active['calls'])),flush=True)
        return value
    def run(**kwargs):
        root=Path(os.environ['MERIT_SAKANA_CHECKPOINT_V58'])
        if root.is_symlink():raise ValueError('PRIVATE_SAKANA_CHECKPOINT_REQUIRED')
        root.mkdir(mode=0o700,parents=True,exist_ok=True)
        identity={k:kwargs[k] for k in ('request','model','root_drafts','expansions','max_depth','max_children')}
        identity.update(policy_sha256=engine.__merit_policy_sha256,schema='merit-sakana-checkpoint-v58',model_revision=os.environ.get('MERIT_MODEL_REVISION'),engine_sha256=sha(read(Path(engine.__file__))),
            checkpoint_source_sha256=sha(read(Path(__file__))))
        path=root/'identity.json'
        if path.exists():
            if json.loads(read(path))!=identity:raise ValueError('SAKANA_RESUME_IDENTITY_CHANGED')
        else:atomic(path,identity)
        active.update(root=root,calls=1+kwargs['root_drafts']+2*kwargs['expansions']+1,
            deadline=time.monotonic()+int(os.environ.get('MERIT_SAKANA_WALL_V58','1800'))-10,cached=0,executed=0)
        active['output']=kwargs['output_dir']
        result=original_run(**kwargs)
        result['checkpoint_accounting']=dict(reused_stage_calls=active['cached'],model_calls_in_this_attempt=active['executed'],historical_usage_preserved=True)
        atomic(Path(kwargs['output_dir'])/'result.json',result)
        return result
    engine.LocalOpenAIClient.chat=chat;engine.run_sakana=run


def main():
    import runpy
    import sys
    root=Path(os.environ['MERIT_NATIVE_AUTH_V29_ROOT'])
    pins={
        'scripts/runners/sakana_runner.py':'30d039262ae79570f2960cddcd81f4b010bd3bb8114d2a3f4cd6024c2a180c97',
        'src/merit/backends/sakana/engine.py':'19a3fc2ee0b602a6f0f4255535e8c04d86f638010c2c28705a00f39845e3ae3b',
        'src/merit/backends/sakana/prompts.py':'897f3ab7283f1a75cc964edbb91900d9aecd2c5c6950eacdb18755033fb50d1d'}
    for name,pin in pins.items():
        if sha(read(root/name))!=pin:raise ValueError('PINNED_SAKANA_SOURCE_CHANGED')
    sys.path.insert(0,str(root/'src'))
    from merit.backends.sakana import engine
    install(engine)
    sys.argv[0]=str(root/'scripts/runners/sakana_runner.py')
    runpy.run_path(sys.argv[0],run_name='__main__')


if __name__=='__main__':main()
