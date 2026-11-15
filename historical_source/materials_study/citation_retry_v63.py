"""Preserve saved attempts; add frozen-source instructions on repair attempts 4-6."""
import ast
import json
from source_trace_v61 import need


def hint(papers):
    rows=[]
    for work_id,paper in papers.items():
        abstract=' '.join(str(paper.get('abstract') or '').split())
        excerpt=' '.join(str((paper.get('evidence') or {}).get('supporting_excerpt') or '').split())
        if len(excerpt)<20 or excerpt not in abstract:excerpt=abstract[:600]
        if len(excerpt)<20:continue
        rows.append(dict(work_id=work_id,verbatim_excerpt=excerpt,
            role=(paper.get('evidence') or {}).get('role'),stance=(paper.get('evidence') or {}).get('stance')))
    return ('\nCITATION REPAIR: work_id must be an integer from the frozen records below, without a W prefix. '
        'Copy an excerpt exactly; do not paraphrase quotations or invent source IDs. Choose records relevant '
        'to your statement, preserve their evidentiary role, and distinguish analogy from direct support. '
        'These are excerpts of already supplied abstracts, not new evidence or proof of your prediction. '
        'Preserve the required schema, peer targets and incoming review IDs.\n'+json.dumps(rows,sort_keys=True))


def install(runtime):
    engine=runtime.engine;source=(runtime.root/'community_engine.py').read_bytes();tree=ast.parse(source)
    fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_run')
    matches=[]
    for node in ast.walk(fn):
        if isinstance(node,ast.If) and isinstance(node.test,ast.Name) and node.test.id=='repair':matches.append(node)
    need(len(matches)==1,'REPAIR_LOOP_ANCHOR_CHANGED')
    matches[0].body+=ast.parse("if attempt >= 4:\n    current['user_prompt'] += _citation_hint(papers)").body
    scope=dict(engine.__dict__,_citation_hint=hint)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[fn],type_ignores=[])),'citation-repair-v63','exec'),scope)
    engine._run=scope['_run']
    original=engine.run_community
    def run(**kwargs):
        kwargs=dict(kwargs,repair_limit=6)
        return original(**kwargs)
    engine.run_community=run
