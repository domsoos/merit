"""Preload source-checked MESH evidence through the installed native tool loop."""
import ast
import importlib
import importlib.util
import json
import os
from pathlib import Path
import sys
from source_trace_v61 import canonical,need
from study_bindings_v61 import read,sha
from mesh_native_tool_v62 import MeshTool,CitationIssue,repair,RULE

PINS={
'config.py':'d68794448095d3b5a15ee14b943a53c9ccca492a0886764b65ff3e8c6d6f9b35',
'agents/generation.py':'868356770baf4ebe0a57dbd8cf8d60098d965f2d4401cb283b16f8c84f9cd6b4',
'agents/metareview.py':'9c1f647496539d3450594752f26e2d09258b3a41ee0125e3c6c6d5987eb33886',
'agents/reflection.py':'bec609d0177890bc803643437b0f64b44e65c3be8f6533cc81c8d73e72f2bf91',
'agents/evolution.py':'b24535a3447ebb3d9a64b9b42f02e85dad4b23da329ee5b5c63953b924c57a53',
'agents/schemas.py':'a8935d1b3ef52a8aef079bcff22e2170102961de760cd2f5f2fc2ed84508e625',
'llm/tool_loop.py':'f42ff18cc4b2dff05328e8be4d9a0b503be5e03c5f16497a86c38723b4b8fc74',
'llm/types.py':'7970a8a2c3d2c49eafafd4298a660d2cdea1b284589f280e8bbf3f72029b6b20',
'tools/registry.py':'0d3954e5c4fada0b8324e61b85e938e054588f733072f72828d866e0de44e93a',
'tools/base.py':'51d77851214a74bb9d0c94a3e9287450c27b53883b833d7e20c88af1f71e7b52'}


def source_root():
    spec=importlib.util.find_spec('co_scientist');need(spec and spec.origin,'INSTALLED_COSCI_PACKAGE_REQUIRED')
    root=Path(spec.origin).resolve().parent
    for name,pin in PINS.items():need(sha(read(root/name))==pin,'COSCI_NATIVE_SOURCE_CHANGED:'+name)
    return root


def install_driven(loop,source,mesh):
    """Retain the native loop, URL filters, iteration limits and terminal tools."""
    tree=ast.parse(source);fn=next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='_run_driven')
    seen=calls=terminal=force=0
    wanted=ast.dump(ast.parse('any(getattr(b, "name", "") in terminal_set for b in tool_uses)').body[0].value,include_attributes=False)
    class Edit(ast.NodeTransformer):
        def visit_AnnAssign(self,node):
            nonlocal seen,calls
            if isinstance(node.target,ast.Name) and node.target.id=='seen_urls':seen+=1;node.value=ast.parse("set(_mesh_seed['seen'])").body[0].value
            if isinstance(node.target,ast.Name) and node.target.id=='tool_calls_log':calls+=1;node.value=ast.parse("list(_mesh_seed['calls'])").body[0].value
            return node
        def visit_If(self,node):
            nonlocal terminal,force
            if isinstance(node.test,ast.BoolOp) and any(isinstance(n,ast.Name) and n.id=='force_terminal_tool' for n in ast.walk(node.test)):
                force+=1;node.test=ast.BoolOp(op=ast.And(),values=[node.test,ast.parse('_mesh_repairs == 0').body[0].value])
            if ast.dump(node.test,include_attributes=False)==wanted:
                terminal+=1
                node.body=ast.parse('''try:
    _mesh_validate(tool_uses)
except _MeshCitationIssue as error:
    _mesh_repairs += 1
    if _mesh_repairs >= 2:
        raise ToolLoopExhausted(ctx.agent, iterations) from None
    current_spec = _mesh_repair(spec, str(error))
    continue
''').body+node.body
            return self.generic_visit(node)
    fn=Edit().visit(fn);need((seen,calls,terminal,force)==(1,1,1,1),'COSCI_LOOP_ANCHORS_CHANGED')
    at=1 if isinstance(fn.body[0],ast.Expr) and isinstance(fn.body[0].value,ast.Constant) else 0
    fn.body[at:at]=ast.parse('spec, _mesh_seed = await _mesh_preload(spec, ctx, registry)\n_mesh_repairs = 0').body
    async def preload(spec,ctx,registry):return await mesh.preload(loop,spec,ctx,registry)
    scope=dict(loop.__dict__,_mesh_preload=preload,_mesh_validate=mesh.validate_terminal,
        _MeshCitationIssue=CitationIssue,_mesh_repair=lambda spec,reason:repair(loop,spec,reason))
    exec(compile(ast.fix_missing_locations(ast.Module(body=[fn],type_ignores=[])),'source-bound-native-mesh-loop','exec'),scope)
    loop._run_driven=scope['_run_driven']
    async def unavailable(*args,**kwargs):raise ValueError('COSCI_MESH_REQUIRES_LOCAL_DRIVEN_BACKEND')
    loop._run_captured=unavailable


def install(pack,pack_sha):
    root=source_root()
    loop=importlib.import_module('co_scientist.llm.tool_loop')
    from co_scientist.tools.base import ToolResult
    from co_scientist.storage.artifacts import write_json
    mesh=MeshTool(pack,pack_sha,ToolResult,write_json)
    install_driven(loop,read(root/'llm/tool_loop.py'),mesh)
    generation=importlib.import_module('co_scientist.agents.generation');original=generation.render
    def render(template,**kwargs):
        if template=='generation.literature':
            kwargs=dict(kwargs,articles_with_reasoning=RULE,
                instructions='Use the preloaded frozen literature, propose one hypothesis, and call record_hypothesis once. '+RULE)
        return original(template,**kwargs)
    generation.render=render
    reflection=importlib.import_module('co_scientist.agents.reflection');old=reflection.render
    def review_render(template,**kwargs):
        if template=='reflection.full':kwargs=dict(kwargs,articles_block=RULE)
        return old(template,**kwargs)
    reflection.render=review_render
    return mesh


def main():
    os.umask(0o077);request=read(os.environ['MERIT_COSCI_REQUEST_V62'])
    need(sha(request)==os.environ['MERIT_COSCI_REQUEST_SHA_V62'],'COSCI_MESH_REQUEST_CHANGED')
    native=json.loads(request);text=native['metadata']['evidence_pack']
    need(sha(text.encode())==native['metadata']['evidence_pack_sha256'],'COSCI_MESH_PACK_CHANGED')
    install(json.loads(text),sha(text.encode()))
    from co_scientist.cli import app
    app()


if __name__=='__main__':main()
