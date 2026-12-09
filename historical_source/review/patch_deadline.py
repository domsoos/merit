"""Change the review cutoff and its display text; never open a database."""
import ast, hashlib, json
from datetime import datetime, timezone
from pathlib import Path
NEW_DEADLINE=1796419200  # 2026-12-04 21:20 UTC = 16:20 Eastern.
OLD_DEADLINE=1796187600

def prepare(root):
    package=Path(root)/'services/review_v53'
    names=('balance_v101.py','index.html','app.js')
    before={name:(package/name).read_text() for name in names}
    after=dict(before)
    tree=ast.parse(before['balance_v101.py'])
    nodes=[n for n in tree.body if isinstance(n,ast.Assign)
           and any(isinstance(t,ast.Name) and t.id=='REVIEW_DEADLINE' for t in n.targets)]
    if len(nodes)!=1 or ast.literal_eval(nodes[0].value)!=OLD_DEADLINE:
        raise ValueError('CURRENT_DEADLINE_DIFFERS; NEED_CURRENT_SOURCE')
    node=nodes[0];lines=before['balance_v101.py'].splitlines(keepends=True)
    after['balance_v101.py']=''.join(lines[:node.lineno-1])+f'REVIEW_DEADLINE = {NEW_DEADLINE}\n'+''.join(lines[node.end_lineno:])
    after['balance_v101.py']=after['balance_v101.py'].replace(
        '# Exclusive cutoff: midnight after December 1 in America/New_York.',
        '# Exclusive cutoff: December 4, 2026, 16:20 America/New_York.')
    replacements={
        'index.html':('December 1, 2026, at 11:59 p.m. Eastern','December 4, 2026, at 4:20 p.m. Eastern'),
        'app.js':('The December 1 review deadline has passed.','The December 4 review deadline has passed.')}
    for name,(old,new) in replacements.items():
        if before[name].count(old)!=1:raise ValueError('CURRENT_DEADLINE_TEXT_DIFFERS: '+name)
        after[name]=before[name].replace(old,new,1)
    # Every Python statement except this integer assignment is identical.
    expected=ast.parse(before['balance_v101.py'])
    next(n for n in expected.body if isinstance(n,ast.Assign)
         and any(isinstance(t,ast.Name) and t.id=='REVIEW_DEADLINE' for t in n.targets)).value=ast.Constant(NEW_DEADLINE)
    if ast.dump(expected,include_attributes=False)!=ast.dump(ast.parse(after['balance_v101.py']),include_attributes=False):
        raise ValueError('UNEXPECTED_BEHAVIOR_CHANGE')
    return package,before,after

def patch(root):
    package,before,after=prepare(root)
    for name,source in after.items():
        if name.endswith('.py'):compile(source,name,'exec')
        (package/name).write_text(source)
    report=dict(deadline_eastern='2026-12-04T16:20:00-05:00',
        deadline_utc=datetime.fromtimestamp(NEW_DEADLINE,timezone.utc).isoformat(),
        deadline_epoch=NEW_DEADLINE,changed=list(after),database_opened=False,
        before_sha256={k:hashlib.sha256(v.encode()).hexdigest() for k,v in before.items()},
        after_sha256={k:hashlib.sha256(v.encode()).hexdigest() for k,v in after.items()})
    print(json.dumps(report,sort_keys=True))
    return report

if __name__=='__main__':patch('/app')
