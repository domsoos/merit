"""Preserve attempts 1-6; add bounded recovery attempts 7-9."""
import ast
import hashlib
import json
import time

ENGINE_SHA='b75c96a2c10255f087468d82e8c9f30e5ec23c9ffde96956667f23051709a769'

def guide(papers,kind):
    choices=[]
    for key,p in papers.items():
        abstract=' '.join(str(p.get('abstract') or '').split())
        quote=' '.join(str((p.get('evidence') or {}).get('supporting_excerpt') or '').split())
        if len(quote)<20 or quote not in abstract:
            quote=abstract[:240]
        if len(quote)<20:
            continue
        e=p.get('evidence') or {}
        role=e.get('role')
        stance=e.get('stance')
        choices.append(dict(
            work_id=key,excerpt=quote,role=role,stance=stance,
            relationship_choices=(
                ['contradicts','constrains'] if stance=='contradicts'
                else ['background','analogy'] if role=='Background'
                else ['supports','analogy','constrains','background']),
            substantive_eligible=(
                e.get('source_excerpt_verified') is True
                and role in {'Significant','Inferential'}
                and type(e.get('confidence')) in (int,float)
                and .55<=e['confidence']<=1
                and stance!='contradicts')))
    if not choices:
        raise ValueError('NO_USABLE_FROZEN_PASSAGES')
    return (
        '\nRECOVERY V66: Return a short JSON object only. '
        'No markdown or repeated context. '
        'Each citation must have: work_id (integer), statement '
        '(nonempty specific sourced assertion), excerpt '
        '(exact supplied passage), relationship. '
        'Select a relevant passage below and copy its ID and excerpt exactly. '
        'Write a scientifically appropriate statement; source membership '
        'alone does not prove support. Respect relationship_choices. '
        'For evidence_exchange, revision, evolution and synthesis include '
        'a substantive_eligible source with supports, analogy or constrains. '
        'Use one or two relevant citations. Cross_review must review all '
        'three peers, with brief critique and test for each. '
        'Aim below 1200 output tokens. Keep predictions distinct from '
        'established results. Preserve the original required_schema. '
        'Stage: '+kind+'\nPASSAGE_CHOICES='
        +json.dumps(choices,ensure_ascii=False))

def transport(invoke,current,folder,attempt,deadline):
    from community_journal import atomic,load
    for number in range(1,4):
        if time.monotonic()>=deadline:
            return dict(model=current['model'],
                        finish_reason='service_unavailable',
                        content=None,usage=None)
        path=folder/('attempt-%d-transport-%d.json'%(attempt,number))
        if path.exists():
            response=load(path)
        else:
            response=invoke(
                **current,timeout=max(.1,deadline-time.monotonic()))
            atomic(path,response)
        if (not isinstance(response,dict)
                or response.get('finish_reason')!='service_unavailable'):
            return response
        status=response.get('http_status')
        if status is not None and status not in {408,429,500,502,503,504}:
            return response
        if number<3:
            time.sleep(min(number*2,max(0,deadline-time.monotonic())))
    return response

def install(runtime):
    from citation_retry_v63 import install as previous
    previous(runtime)
    source=(runtime.root/'community_engine.py').read_bytes()
    if hashlib.sha256(source).hexdigest()!=ENGINE_SHA:
        raise ValueError('V66_ENGINE_SOURCE_CHANGED')
    engine=runtime.engine
    tree=ast.parse(source)
    fn=next(n for n in tree.body
            if isinstance(n,ast.FunctionDef) and n.name=='_run')
    repair=next(n for n in ast.walk(fn)
                if isinstance(n,ast.If)
                and isinstance(n.test,ast.Name)
                and n.test.id=='repair')
    repair.body+=ast.parse(
        "if attempt >= 4:\n"
        "    current['user_prompt'] += _citation_hint(papers)").body
    loop=next(n for n in ast.walk(fn)
              if isinstance(n,ast.For)
              and isinstance(n.target,ast.Name)
              and n.target.id=='attempt')
    loop.iter=ast.parse('range(1,10)',mode='eval').body
    pos=next(i for i,n in enumerate(loop.body) if n is repair)+1
    loop.body[pos:pos]=ast.parse("""if attempt >= 7:
    current['user_prompt'] += _v66_guide(papers,kind)
    messages=[
        {'role':'system','content':system},
        {'role':'user','content':current['user_prompt']}]
    available=context_limit-token_count(messages)-512 if token_count else 8192
    current['max_tokens']=min(8192,available)
    if current['max_tokens']<4096:
        return pause('CONTEXT_LIMIT',retry_stage=stage)
""").body

    class Adapt(ast.NodeTransformer):
        def visit_Constant(self,node):
            if node.value==4608:
                return ast.parse(
                    "current['max_tokens']+512",mode='eval').body
            return node

        def visit_Assign(self,node):
            if (len(node.targets)==1
                    and isinstance(node.targets[0],ast.Name)
                    and node.targets[0].id=='response'
                    and isinstance(node.value,ast.Call)
                    and isinstance(node.value.func,ast.Name)
                    and node.value.func.id=='invoke'):
                node.value=ast.parse(
                    '_v66_transport(invoke,current,folder,attempt,deadline) '
                    'if attempt>=7 else invoke(**current,'
                    'timeout=max(.1,deadline-time.monotonic()))',
                    mode='eval').body
            return self.generic_visit(node)

    fn=Adapt().visit(fn)
    from citation_retry_v63 import hint
    scope=dict(engine.__dict__,_citation_hint=hint,
               _v66_guide=guide,_v66_transport=transport)
    exec(compile(ast.fix_missing_locations(
        ast.Module(body=[fn],type_ignores=[])),
        'recovery-v66','exec'),scope)
    engine._run=scope['_run']
