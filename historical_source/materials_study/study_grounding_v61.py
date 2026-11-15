"""Select the pinned parallel grounding path and its existing typed coverage repair."""
import ast
import importlib
import json
from pathlib import Path
import runpy
import sys
from source_trace_v61 import need
from study_bindings_v61 import read,sha


def install(runtime,repo):
    runtime,repo=Path(runtime),Path(repo)
    meta=json.loads(read(runtime/'source-manifest.json'))
    for name in ('merit/tools/live_grounding.py','merit/tools/paper_grounding.py','live_phase_v53.py',
                 'grounding_handoff.py','coverage_assessment.py','typed_coverage_v54.py'):
        need(sha(read(runtime/name))==meta['source_sha256'][name],'PINNED_GROUNDING_SOURCE_CHANGED')
    # A regular installed merit package must not hide the pinned overlay modules.
    sys.path[:0]=[str(runtime),str(repo/'src')]
    import merit
    merit.__path__=[str(runtime/'merit')]+[p for p in merit.__path__ if p!=str(runtime/'merit')]
    import merit.tools
    merit.tools.__path__=[str(runtime/'merit/tools')]+[p for p in merit.tools.__path__ if p!=str(runtime/'merit/tools')]
    import grounding_handoff,coverage_assessment,typed_coverage_v54
    from community_validation import ModelOutputIssue
    checker=coverage_assessment.check
    def checked(value,goal,pack):
        try:return checker(value,goal,pack)
        except ValueError as exc:
            # Keep source/quote checks intact while allowing the existing model repair loop.
            if isinstance(exc,ModelOutputIssue):raise
            raise ModelOutputIssue(str(exc)) from None
    coverage_assessment.check=checked
    # Use the installed typed wrapper with its import bound to the original function.
    tree=ast.parse(read(runtime/'typed_coverage_v54.py'))
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='review_result')
    imports=[n for n in fn.body if isinstance(n,ast.ImportFrom) and n.module=='grounding_handoff']
    need(len(imports)==1 and [a.name for a in imports[0].names]==['reviewed_result'],'TYPED_COVERAGE_ANCHOR_CHANGED')
    fn.body.remove(imports[0]);scope=dict(typed_coverage_v54.__dict__,reviewed_result=grounding_handoff.reviewed_result)
    exec(compile(ast.Module(body=[fn],type_ignores=[]),'source-bound-typed-coverage','exec'),scope)
    grounding_handoff.reviewed_result=scope['review_result']
    module=importlib.import_module('merit.tools.live_grounding')
    need(Path(module.__file__).resolve()==(runtime/'merit/tools/live_grounding.py').resolve(),'PINNED_PARALLEL_GROUNDING_NOT_SELECTED')
    need(Path(importlib.import_module('merit.tools.paper_grounding').__file__).resolve()==(runtime/'merit/tools/paper_grounding.py').resolve(),'PINNED_MODEL_CLIENT_NOT_SELECTED')
    return module


if __name__=='__main__':
    import os
    os.umask(0o077)
    if len(sys.argv)!=4:raise SystemExit('REQUIRE_RUNTIME_REQUEST_OUTPUT')
    runtime,request,output=map(Path,sys.argv[1:]);repo=Path.home()/'merit'
    install(runtime,repo)
    path=repo/'scripts/perlmutter/merit_live_run.py'
    meta=json.loads(read(runtime/'source-manifest.json'))
    need(sha(read(path))==meta['entrypoints']['scripts/perlmutter/merit_live_run.py'],'LIVE_DRIVER_CHANGED')
    sys.argv=[str(path),'--request',str(request),'--run-dir',str(output)]
    runpy.run_path(str(path),run_name='__main__')
