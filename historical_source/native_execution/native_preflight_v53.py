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

TOKEN_CHECK="import json,os,sys\nfrom pathlib import Path\nfrom transformers import AutoTokenizer\nfrom coverage_assessment import assess_pack\nfolder=Path(sys.argv[1]);pack=json.loads((folder/'pack.json').read_text())\ntokenizer=AutoTokenizer.from_pretrained(os.environ['MERIT_MODEL_PATH'],local_files_only=True)\ntemplate=Path(os.environ['MERIT_MODEL_PATH'])/'chat_template.jinja'\nif template.is_file():tokenizer.chat_template=template.read_text()\nif not tokenizer.chat_template:raise ValueError('MODEL_CHAT_TEMPLATE_REQUIRED')\nclass Captured(Exception):pass\ndef inspect(**request):\n    messages=[{'role':'system','content':request['system_prompt']},{'role':'user','content':request['user_prompt']}]\n    count=len(tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True))\n    if count+request['max_tokens']+512>int(os.environ['MERIT_MAX_MODEL_LEN']):raise ValueError('COVERAGE_CONTEXT_EXCEEDS_MODEL')\n    raise Captured\ntry:assess_pack(goal=pack['claim'],pack=pack,chat_fn=inspect,output=folder/'unused.json')\nexcept Captured:print('EXACT_COVERAGE_CONTEXT_CPU=PASS')\n\nfrom private_fix import require_active\nrequire_active()\nfrom vllm.reasoning.muse_glimmer_reasoning_parser import MuseGlimmerReasoningParser\nfrom vllm.v1.structured_output import StructuredOutputManager\nfrom types import SimpleNamespace\nparser=MuseGlimmerReasoningParser(tokenizer)\ntext='<|start|>assistant to=self<|message|>synthetic test<|eom|>to=user<|message|>'\nids=tokenizer.encode(text,add_special_tokens=False)\nassert not parser.is_reasoning_end(ids),'TOOL_HANDOFF_CHANGED'\nassert parser.is_grammar_start_allowed(ids,[]),'ANSWER_GRAMMAR_NOT_ENABLED'\nmanager=StructuredOutputManager.__new__(StructuredOutputManager)\nmanager.enable_in_reasoning=False;manager.reasoner_cls=type(parser)\nrequest=SimpleNamespace(use_structured_output=True,all_token_ids=ids,prompt_token_ids=[],\n    num_computed_tokens=0,num_output_placeholders=0,\n    structured_output_request=SimpleNamespace(reasoner=parser,reasoning_ended=False))\nassert manager.should_advance(request,ids),'REAL_TOKENIZER_GRAMMAR_GATE_FAILED'\nassert manager.should_fill_bitmask(request),'REAL_TOKENIZER_BITMASK_NOT_ENABLED'\nprint('INSTALLED_PARSER_AND_REAL_TOKENIZER_CPU=PASS')\n"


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
        if 'INSTALLED_PARSER_AND_REAL_TOKENIZER_CPU=PASS' not in result.stdout.splitlines():raise ValueError('PRIVATE_GLIMMER_FIX_CPU_CHECK_MISSING')
        if 'EXACT_COVERAGE_CONTEXT_CPU=PASS' not in result.stdout.splitlines():raise ValueError('EXACT_COVERAGE_CONTEXT_NOT_CHECKED')
    return dict(actual_native_preflight=True,coverage_context_cpu_verified=True,model_calls=0,gpu_allocations=0)


def model_binding(env):
    fields={name:env[name] for name in ('MERIT_MODEL_REVISION','MERIT_MAX_MODEL_LEN','MERIT_MODEL_PATH','MERIT_VLLM_VENV')}
    model=Path(env['MERIT_MODEL_PATH'])
    fields['tokenizer_sha256']={name:hashlib.sha256((model/name).read_bytes()).hexdigest()
        for name in ('tokenizer.json','tokenizer_config.json','chat_template.jinja') if (model/name).is_file()}
    return hashlib.sha256(json.dumps(fields,sort_keys=True,separators=(',',':')).encode()).hexdigest()
