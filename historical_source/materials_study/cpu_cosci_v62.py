"""Exercise the installed native citation/tool/artifact path with synthetic replies."""
import asyncio
import copy
from dataclasses import is_dataclass,replace
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
from source_trace_v61 import canonical,need
from study_bindings_v61 import sha
from cosci_bridge_v62 import source_root,install_driven
from mesh_native_tool_v62 import MeshTool


def copied(value,**changes):
    if is_dataclass(value):return replace(value,**changes)
    return value.model_copy(update=changes)


async def check():
    root=source_root()
    from co_scientist.config import Config
    from co_scientist.llm import tool_loop as loop
    from co_scientist.llm.types import AgentCallSpec,CachedBlock,CallContext,ToolUseBlock
    from co_scientist.tools.base import ToolResult
    from co_scientist.tools.registry import ToolRegistry
    from co_scientist.storage.artifacts import write_json
    from co_scientist.agents.generation import _filter_to_seen_urls,RECORD_HYPOTHESIS_TOOL
    from co_scientist.agents.metareview import MetaReviewAgent
    passage='This synthetic supplied abstract describes a mechanistic analogy for a CPU-only citation test.'
    pack=dict(claim='SYNTHETIC CPU TASK',papers=[dict(work_id=1,title='Synthetic source',abstract=passage,
        evidence=dict(role='Significant',confidence=.9,source_excerpt_verified=True))])
    raw=canonical(pack);url='https://openalex.org/W1'
    with tempfile.TemporaryDirectory(prefix='cosci-native-source-cpu-') as td:
        folder=Path(td);cfg=Config();cfg=copied(cfg,storage=copied(cfg.storage,data_dir=folder))
        need(Path(cfg.data_dir).resolve()==folder.resolve(),'COSCI_CPU_STORAGE_MUST_BE_TEMPORARY')
        saved=[]
        async def persist(*args,**kwargs):
            path=await write_json(*args,**kwargs);saved.append(path);return path
        mesh=MeshTool(pack,sha(raw),ToolResult,persist)
        install_driven(loop,(root/'llm/tool_loop.py').read_bytes(),mesh)
        record=dict(title='Synthetic hypothesis',statement='Synthetic prediction',mechanism='Synthetic mechanism',entities=[],
            anticipated_outcomes='Untested',novelty_argument='Unverified',citations=[dict(url=url,title='Synthetic source',excerpt=passage)])
        spec=AgentCallSpec(route=None,user_blocks=[CachedBlock(text='SYNTHETIC CPU ONLY')],tools=[copy.deepcopy(RECORD_HYPOTHESIS_TOOL)])
        ctx=CallContext(session_id='CPU_FIXTURE',task_id='CPU_TASK',agent='generation',action='CPU_CHECK',mode='literature')
        class Client:
            runs_own_loop=False
            def __init__(self,bad=False):self.calls=0;self.bad=bad
            async def call(self,spec,ctx):
                self.calls+=1;value=copy.deepcopy(record)
                if self.bad:value['citations'][0]['excerpt']='This invented quote is absent from the source.'
                self.spec=spec
                return SimpleNamespace(raw=SimpleNamespace(stop_reason='tool_use',content=[ToolUseBlock(name='record_hypothesis',input=value,id='CPU_RECORD')]))
        client=Client();result=await loop.run_tool_loop(client,spec=spec,ctx=ctx,registry=ToolRegistry(cfg),max_iters=3,
            force_terminal_tool='record_hypothesis')
        need(client.calls==1 and result.iterations==1 and url in result.seen_urls,'COSCI_PRELOAD_ADDED_MODEL_ROUND_OR_LOST_URL')
        value=result.response.raw.content[0].input
        need(not _filter_to_seen_urls(record['citations'],[]) and len(_filter_to_seen_urls(value['citations'],result.seen_urls))==1,
             'ACTUAL_NATIVE_CITATION_FILTER_NOT_CONNECTED')
        artifact=await write_json(cfg,'CPU_FIXTURE','hypotheses','cpu-hypothesis',dict(record=value))
        host=SimpleNamespace(deps=SimpleNamespace(cfg=cfg))
        host._read_record=MetaReviewAgent._read_record.__get__(host)
        class Hypothesis:
            id='CPU_HYPOTHESIS';artifact_path=artifact
            def model_copy(self,update):return SimpleNamespace(id=self.id,**update)
        hyps,reviews=await MetaReviewAgent._hydrate_sources(host,[Hypothesis()],[])
        block=MetaReviewAgent._source_block(hyps,reviews)
        need(url in block and passage in block,'ACTUAL_NATIVE_OVERVIEW_LOST_SUPPLIED_SOURCE')
        need(saved and all(json.loads((folder/p).read_text())==mesh.payload for p in saved),
             'ACTUAL_NATIVE_MESH_ARTIFACT_MISSING')
        bad=Client(bad=True)
        try:await loop.run_tool_loop(bad,spec=spec,ctx=ctx,registry=ToolRegistry(cfg),max_iters=8,force_terminal_tool='record_hypothesis')
        except loop.ToolLoopExhausted:pass
        else:raise ValueError('COSCI_FORGED_PASSAGE_WAS_ACCEPTED')
        need(bad.calls==2,'COSCI_CITATION_REPAIR_LIMIT_CHANGED')
    print('ACTUAL_COSCI_MESH_TOOL_AND_CITATION_ARTIFACTS=PASS; SYNTHETIC_ONLY; MODEL_CALLS=0; GPU_JOBS=0')


if __name__=='__main__':asyncio.run(check())
