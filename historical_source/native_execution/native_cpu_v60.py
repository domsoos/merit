"""Test actual adapters with synthetic responses only."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch


def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module;spec.loader.exec_module(module);return module


def check(runtime,repo):
    runtime,repo=Path(runtime),Path(repo);sys.path.insert(0,str(runtime))
    from sakana_checkpoint_v58 import install,sha,canonical
    reuse=load('cpu_native_reuse',runtime/'native_reuse_v58.py')
    driver=load('cpu_native_driver',runtime/'worker/merit_4native_driver_v29.py')
    with tempfile.TemporaryDirectory(prefix='native-recovery-cpu-') as td:
        base=Path(td);native=base/'origin/native';native.mkdir(parents=True)
        evidence=json.dumps(dict(claim='SYNTHETIC ONLY',papers=[dict(work_id=1)]))
        request=dict(run_id='CPU_FIXTURE_'+base.name,goal='SYNTHETIC ONLY',systems=driver.SYSTEMS,mode='merit_grounded',metadata=dict(evidence_pack=evidence,evidence_pack_sha256=sha(evidence.encode())))
        raw=canonical(request);request_path=base/'origin/native-input.json';request_path.write_bytes(raw);rows=[]
        for name in ('direct','cosci','robin'):
            folder=native/name;folder.mkdir();result=dict(system=name,status='completed',final_hypothesis='SYNTHETIC CPU PROPOSAL',native_return_code=0,architecture='co_scientist')
            body=canonical(result);(folder/'result.json').write_bytes(body)
            if name!='cosci':(folder/'SUCCESS').touch()
            rows.append(dict(system=name,completed=name!='cosci',exit_code=0,timed_out=False,error_class=None,result_sha256=sha(body)))
        (native/'native-manifest.json').write_bytes(canonical(dict(systems=rows,request_sha256=sha(raw),evidence_sha256=sha(evidence.encode()),model_revision='CPU_FIXTURE')))
        bundle=reuse.inspect(native.parent);descriptor=base/'reuse.json';descriptor.write_bytes(canonical(bundle));calls=[]
        def runner(plan,request,root,*args):
            calls.append(plan);folder=root/'sakana';folder.mkdir()
            result=canonical(dict(final_hypothesis='SYNTHETIC SAKANA'))
            (folder/'result.json').write_bytes(result);(folder/'SUCCESS').touch()
            return dict(system='sakana',completed=True,exit_code=0,timed_out=False,result_sha256=sha(result))
        reuse.install(driver)
        with patch.dict(os.environ,MERIT_NATIVE_REUSE_V58=str(descriptor),MERIT_NATIVE_REUSE_SHA_V58=sha(descriptor.read_bytes()),MERIT_MODEL_REVISION='CPU_FIXTURE'),patch.object(driver,'run_system',runner):
            result=driver.execute(request_path,base/'new-native',[('sakana',[sys.executable,'sakana_runner.py'],1800)],base_url='http://127.0.0.1:1/v1',model='CPU_FIXTURE')
        assert len(calls)==1 and all(r['completed'] for r in result['systems'])
        assert sum(r['executed_in_this_job'] for r in result['systems'])==1
        assert calls[0][1][-len(reuse.PARAMETERS):]==reuse.PARAMETERS
        for path in (repo/'scripts/runners/cosci.py',runtime/'cosci_runner_v58.py'):
            module=load('cpu_cosci',path);output=base/('patched' if path.parent==runtime else 'old')
            def cli(command,*args):
                import tomllib
                config=tomllib.loads(Path(command[command.index('--config')+1]).read_text())
                folder=Path(config['storage']['data_dir'])
                overview=folder/'artifacts/CPU/final/overview.md';overview.parent.mkdir(parents=True,exist_ok=True)
                overview.write_text('SYNTHETIC CLI OUTPUT ONLY');return 0
            argv=['cosci.py','--request',str(request_path),'--output-dir',str(output),'--cosci-bin',sys.executable]
            with patch.object(sys,'argv',argv),patch.object(module,'run_command',cli):assert module.main()==0
            assert (output/'SUCCESS').exists()==(path.parent==runtime)
        shutil.rmtree(Path('/tmp')/('merit-cosci-'+request['run_id']+'-'+str(os.getpid())))
        auth=repo/'runtime/native-auth-v29';sys.path[:0]=[str(auth),str(auth/'src')]
        engine=load('cpu_sakana_engine',auth/'src/merit/backends/sakana/engine.py');engine._merit_request_v29=lambda cls,*a,**kw:cls(*a,**kw);install(engine)
        stages=['draft_roots','score_root','score_root']+['expand','score_child']*6+['final_select'];seen=[];fail=[True]
        hypothesis={k:'SYNTHETIC '+k for k in ('title','hypothesis','mechanism','predicted_outcome','falsification_test','rationale')}
        score={k:8 for k in ('grounding','plausibility','mechanism','specificity','falsifiability','novelty','experimental_value','overall')};score['critique']='SYNTHETIC'
        class Response:
            def __init__(self,body):self.body=body
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self):return self.body
        def http(request,timeout):
            payload=json.loads(request.data);index=payload['seed']-engine.SEED;seen.append(index)
            if index==5 and fail[0]:fail[0]=False;raise TimeoutError('SYNTHETIC TRANSPORT INTERRUPTION')
            kind=stages[index-1]
            from native_tune_v59 import CAPS
            assert payload['max_tokens']==CAPS[kind] and payload['response_format']['type']=='json_schema'
            assert timeout>200
            value=dict(drafts=[hypothesis,hypothesis]) if kind=='draft_roots' else score if kind.startswith('score') else hypothesis if kind=='expand' else dict(winner_id='n000',reasoning='SYNTHETIC')
            return Response(canonical(dict(choices=[dict(message=dict(content=json.dumps(value)),finish_reason='stop')],usage=dict(prompt_tokens=10,completion_tokens=20,total_tokens=30))))
        kwargs=dict(request=request,base_url='http://127.0.0.1:1/v1',model='CPU_FIXTURE',timeout=600,root_drafts=2,expansions=6,max_depth=3,max_children=2)
        with patch.dict(os.environ,MERIT_SAKANA_CHECKPOINT_V58=str(base/'checkpoint')),patch.object(engine.urllib.request,'urlopen',http):
            try:engine.run_sakana(output_dir=base/'interrupted',**kwargs)
            except TimeoutError:pass
            else:raise AssertionError('EXPECTED_SYNTHETIC_INTERRUPTION')
            result=engine.run_sakana(output_dir=base/'resumed',**kwargs)
            assert result['usage']['llm_calls']==16 and result['usage']['token_counts_complete'] is True
            assert result['checkpoint_accounting']['reused_stage_calls']==4
            assert result['checkpoint_accounting']['model_calls_in_this_attempt']==12
            before=len(seen);engine.run_sakana(output_dir=base/'replayed',**kwargs);assert len(seen)==before
        print('COSCI_MARKER_REPAIR=PASS; THREE_OUTPUT_IMPORT=PASS; SAKANA_16_STAGES_AND_RESUME=PASS; SYNTHETIC_ONLY; MODEL_CALLS=0; GPU_JOBS=0')


if __name__=='__main__':
    check(*sys.argv[1:3])
    from native_tune_v59 import check_progress
    check_progress(sys.argv[1])

if __name__=='__main__':
    from checkpoint_prefix_v60 import check_real
    check_real(*sys.argv[1:5])
