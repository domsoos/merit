"""Build a private derivative with grammar enforcement and prompt pause exits."""
import ast
import json
import os
from pathlib import Path
import subprocess
from build_continue_v53 import inventory, sha
from private_fix import PINS, checked, patch_sources

PARENT = 'ae03de6545dfb248221e1099c1911a36231434df90570d9bc8e9eb600beb2f40'
STARTUP = '''import os,sys
from pathlib import Path
if os.environ.get('MERIT_VLLM_VENV') and Path(sys.prefix).resolve() == Path(os.environ['MERIT_VLLM_VENV']).resolve():
    try:
        from private_fix import install
        install(Path(__file__).parent)
    except BaseException:
        raise SystemExit('PRIVATE_GLIMMER_FIX_STARTUP_FAILED')
'''
CANARY = '''import runpy
from private_fix import require_active
require_active()
runpy.run_module('enforcement_probe',run_name='__main__')
'''
PAUSE = '''        if not (science.state.get('all_four_native_outputs') is True and science.state.get('community_executed') is True):
            turn = exchange.next_turn()
            if turn is not None:
                notice = science.state.get('user_message') or getattr(science,'notice',None) or 'Research paused before completion. Your question and completed work are saved.'
                exchange.finish_turn(turn,state='ANSWERED',answer=notice)
            exchange.update_status(stop_reason='RESEARCH_PAUSED',generation_paused=True)
            final = 'STOPPED'
            print('C0_RESEARCH_PAUSED; GPU_WORKER_EXITING',flush=True)
            return
'''
CPU_CHECK = '''
from private_fix import require_active
require_active()
from vllm.reasoning.muse_glimmer_reasoning_parser import MuseGlimmerReasoningParser
from vllm.v1.structured_output import StructuredOutputManager
from types import SimpleNamespace
parser=MuseGlimmerReasoningParser(tokenizer)
text='<|start|>assistant to=self<|message|>synthetic test<|eom|>to=user<|message|>'
ids=tokenizer.encode(text,add_special_tokens=False)
assert not parser.is_reasoning_end(ids),'TOOL_HANDOFF_CHANGED'
assert parser.is_grammar_start_allowed(ids,[]),'ANSWER_GRAMMAR_NOT_ENABLED'
manager=StructuredOutputManager.__new__(StructuredOutputManager)
manager.enable_in_reasoning=False;manager.reasoner_cls=type(parser)
request=SimpleNamespace(use_structured_output=True,all_token_ids=ids,prompt_token_ids=[],
    num_computed_tokens=0,num_output_placeholders=0,
    structured_output_request=SimpleNamespace(reasoner=parser,reasoning_ended=False))
assert manager.should_advance(request,ids),'REAL_TOKENIZER_GRAMMAR_GATE_FAILED'
assert manager.should_fill_bitmask(request),'REAL_TOKENIZER_BITMASK_NOT_ENABLED'
print('INSTALLED_PARSER_AND_REAL_TOKENIZER_CPU=PASS')
'''


def publish(path, raw):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.exists() or path.is_symlink():
        checked(path, sha(raw))
        return
    with path.open('xb') as stream:
        os.fchmod(stream.fileno(), 0o700 if path.suffix == '.sh' else 0o600)
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def assemble(repo, stage):
    meta, files = inventory(repo, repo/'runtime/warm-c0-coverage-v54', PARENT)
    script = "import importlib.util,json;from pathlib import Path;print(json.dumps(str(Path(importlib.util.find_spec('vllm').origin).parent)))"
    proof = subprocess.run([str(Path(os.environ['MERIT_VLLM_VENV'])/'bin/python'), '-B', '-c', script],
        capture_output=True, text=True, check=True, timeout=30)
    installed = Path(json.loads(proof.stdout))
    original = {name: checked(installed/name, pin) for name, pin in PINS.items()}
    for name, raw in patch_sources(original).items():
        files['vllm_fix/'+name] = raw
    for name in ('private_fix.py', 'enforcement_probe.py'):
        files[name] = (stage/name).read_bytes()
    files['sitecustomize.py'] = STARTUP.encode()
    name = 'worker/pilot_worker_v46.py'
    source = files[name].decode()
    tree = ast.parse(source)
    node = next(n for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t,ast.Name) and t.id=='CANARY' for t in n.targets))
    lines = source.splitlines(keepends=True)
    start = sum(map(len,lines[:node.value.lineno-1])) + node.value.col_offset
    end = sum(map(len,lines[:node.value.end_lineno-1])) + node.value.end_col_offset
    files[name] = (source[:start]+repr(CANARY)+source[end:]).encode()
    name = 'worker/workspace_warm_grounding_v29.py'
    source = files[name].decode()
    anchor = '        science.run()\n'
    if source.count(anchor) != 1:
        raise ValueError('SCIENCE_PAUSE_EXIT_ANCHOR_CHANGED')
    files[name] = source.replace(anchor,anchor+PAUSE,1).encode()
    for name, raw in files.items():
        if name.endswith('.py'):
            ast.parse(raw)
    meta.update(derivative='private-glimmer-completion-v55',vllm_original_source_sha256=PINS,
        glimmer_grammar_fix=True,requires_adversarial_live_canary=True,pause_releases_allocation=True,
        ready_to_execute=False)
    meta['source_sha256'] = {name:sha(raw) for name,raw in sorted(files.items())}
    runtime = repo/'runtime/warm-c0-completion-v55'
    for name, raw in files.items():
        publish(runtime/name,raw)
    payload = json.dumps(meta,sort_keys=True,separators=(',',':')).encode()
    publish(runtime/'source-manifest.json',payload)
    print('PRIVATE_GLIMMER_RUNTIME=PASS; MANIFEST_SHA256='+sha(payload)+'; INSTALLED_VLLM_UNCHANGED; NEW_ALLOCATIONS=0')
    return runtime, sha(payload)
