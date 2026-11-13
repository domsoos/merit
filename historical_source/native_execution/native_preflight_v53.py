"""No GPU/model calls: check actual native plans and exact coverage tokenizer fit."""
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from legacy_pack_v53 import active_view

TOKEN_CHECK="import json,os,sys\nfrom pathlib import Path\nfrom transformers import AutoTokenizer\nfrom coverage_assessment import assess_pack\nfolder=Path(sys.argv[1]);pack=json.loads((folder/'pack.json').read_text())\ntokenizer=AutoTokenizer.from_pretrained(os.environ['MERIT_MODEL_PATH'],local_files_only=True)\ntemplate=Path(os.environ['MERIT_MODEL_PATH'])/'chat_template.jinja'\nif template.is_file():tokenizer.chat_template=template.read_text()\nif not tokenizer.chat_template:raise ValueError('MODEL_CHAT_TEMPLATE_REQUIRED')\nclass Captured(Exception):pass\ndef inspect(**request):\n    messages=[{'role':'system','content':request['system_prompt']},{'role':'user','content':request['user_prompt']}]\n    count=len(tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True))\n    if count+request['max_tokens']+512>int(os.environ['MERIT_MAX_MODEL_LEN']):raise ValueError('COVERAGE_CONTEXT_EXCEEDS_MODEL')\n    raise Captured\ntry:assess_pack(goal=pack['claim'],pack=pack,chat_fn=inspect,output=folder/'unused.json')\nexcept Captured:print('EXACT_COVERAGE_CONTEXT_CPU=PASS')\n\nimport xgrammar as xgr\nfrom typed_coverage_v54 import schema\nxgr.Grammar.from_json_schema(json.dumps(schema(pack)))\nprint('TYPED_COVERAGE_SCHEMA_CPU=PASS')\n"


def check(repo,runtime,claim,pack,review,env,run=subprocess.run):
    _,active=active_view(runtime,claim,pack,review)
    native=repo/'runtime/native-auth-v29'
    document=json.loads((native/'commands.json').read_bytes())
    if document.get('schema')!='merit-native-auth-plans-v29' or set(document.get('systems',{}))!={'direct','cosci','robin','sakana'}:
        raise ValueError('EXACT_NATIVE_AUTH_PLANS_REQUIRED')
    for item in document['systems'].values():
        command=item.get('command')
        if not isinstance(command,list) or not command or any(not isinstance(a,str) or '\x00' in a for a in command):
            raise ValueError('INVALID_NATIVE_AUTH_COMMAND')
        executable=Path(command[0]) if '/' in command[0] else Path(shutil.which(command[0]) or '/MISSING')
        if not executable.is_file() or not os.access(executable,os.X_OK):raise ValueError('NATIVE_INTERPRETER_MISSING')
    helper=repo/'scripts/perlmutter/merit_workspace_science_v8.py'
    spec=importlib.util.spec_from_file_location('cpu_native_helper',helper)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    serialized,_=module.extract_pack(dict(evidence_pack=active))
    for name in ('contracts','materials_brief'):
        spec=importlib.util.spec_from_file_location(name,runtime/(name+'.py'))
        loaded=importlib.util.module_from_spec(spec);sys.modules[name]=loaded;spec.loader.exec_module(loaded)
    request=loaded.native_request(module,claim,serialized);request['mode']='merit_grounded'
    child=dict(env,CUDA_VISIBLE_DEVICES='',MERIT_NATIVE_AUTH_V29_ROOT=str(native))
    child['PYTHONPATH']=os.pathsep.join(map(str,(runtime/'worker',runtime,native,native/'src',repo/'src')))+os.pathsep+env.get('PYTHONPATH','')
    with tempfile.TemporaryDirectory(prefix='merit-c0-cpu-') as name:
        folder=Path(name)
        for filename,value in (('request.json',request),('pack.json',active)):
            path=folder/filename;path.write_text(json.dumps(value));path.chmod(0o600)
        result=run([sys.executable,'-B',str(runtime/'worker/merit_4native_driver_v29.py'),
            '--request',str(folder/'request.json'),'--run-dir',str(folder/'native'),'--preflight'],
            env=child,capture_output=True,text=True,check=True,timeout=30)
        if 'LIVE_NATIVE_PREFLIGHT=PASS' not in result.stdout.splitlines():raise ValueError('ACTUAL_NATIVE_PREFLIGHT_MISSING')
        python=Path(env['MERIT_VLLM_VENV'])/'bin/python'
        result=run([str(python),'-B','-c',TOKEN_CHECK,str(folder)],env=child,
            capture_output=True,text=True,check=True,timeout=90)
        if 'EXACT_COVERAGE_CONTEXT_CPU=PASS' not in result.stdout.splitlines():raise ValueError('EXACT_COVERAGE_CONTEXT_NOT_CHECKED')
    return dict(actual_native_preflight=True,coverage_context_cpu_verified=True,model_calls=0,gpu_allocations=0)


def model_binding(env):
    fields={name:env[name] for name in ('MERIT_MODEL_REVISION','MERIT_MAX_MODEL_LEN','MERIT_MODEL_PATH','MERIT_VLLM_VENV')}
    model=Path(env['MERIT_MODEL_PATH'])
    fields['tokenizer_sha256']={name:hashlib.sha256((model/name).read_bytes()).hexdigest()
        for name in ('tokenizer.json','tokenizer_config.json','chat_template.jinja') if (model/name).is_file()}
    return hashlib.sha256(json.dumps(fields,sort_keys=True,separators=(',',':')).encode()).hexdigest()
