"""Validate the cutoff using isolated SQLite and compare all application sources."""
import ast, hashlib, json, secrets, sqlite3
from pathlib import Path
from patch_deadline import NEW_DEADLINE, OLD_DEADLINE

def manifest(root):
    paths=list((root/'services').rglob('*'))+list(root.glob('*.py'))
    return {str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in paths if p.is_file() and not p.is_symlink() and p.suffix in ('.py','.js','.html','.css')}

def main():
    root=Path('/app');package=root/'services/review_v53'
    before=json.loads(Path('/tmp/review-deadline-v124/before.json').read_text())
    after=manifest(root)
    changed={key for key in set(before)|set(after) if before.get(key)!=after.get(key)}
    allowed={'services/review_v53/'+name for name in ('balance_v101.py','index.html','app.js')}
    if changed!=allowed:raise ValueError('UNEXPECTED_APPLICATION_SOURCE_CHANGES: '+str(changed))
    namespace={}
    for node in ast.parse((package/'balance_v101.py').read_text()).body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='REVIEW_DEADLINE' for t in node.targets):
            namespace['REVIEW_DEADLINE']=ast.literal_eval(node.value)
    if namespace.get('REVIEW_DEADLINE')!=NEW_DEADLINE:raise ValueError('WRONG_DEADLINE')
    for name in ('queueing.py','review_v96.py'):
        tree=ast.parse((package/name).read_text())
        if not any(isinstance(n,ast.ImportFrom) and n.module=='balance_v101'
                   and any(a.name=='REVIEW_DEADLINE' for a in n.names) for n in tree.body):
            raise ValueError('DEADLINE_IMPORT_CONTRACT_CHANGED: '+name)
    tree=ast.parse((package/'queueing.py').read_text())
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='Reviews')
    namespace.update(Store=type('FixtureStore',(),{}),json=json,hashlib=hashlib,secrets=secrets,
                     PROBLEMS={},VERSION='naacl-demo-v4',answers=None,
                     encoded=lambda x:json.dumps(x,sort_keys=True,separators=(',',':')))
    exec(compile(ast.Module(body=[cls],type_ignores=[]),'current-image-review-class','exec'),namespace)
    db=sqlite3.connect(':memory:')
    db.executescript('CREATE TABLE items(id,problem,artifact,rubric,output,display_sha);'
                    'CREATE TABLE claims(id,item,reviewer,rubric_snapshot,until,state,draft);'
                    'CREATE TABLE events(reviewer,claim,event,at);')
    db.execute('INSERT INTO items VALUES (?,?,?,?,?,?)',('item','q1','artifact','naacl-demo-v4','{}','display'))
    draft=json.dumps({'ratings':{'relevance':3},'comment':'Saved draft unchanged'})
    for state in ('active','submitted','released'):
        db.execute('INSERT INTO claims VALUES (?,?,?,?,?,?,?)',(state,'item','reviewer','naacl-demo-v4',OLD_DEADLINE,state,draft))
    db.commit();review=namespace['Reviews']();review.db=db
    original=list(db.execute('SELECT * FROM claims'))
    review.expire(OLD_DEADLINE+12*3600)
    active=review.claim_view('reviewer','active',OLD_DEADLINE+12*3600)
    if active['state']!='active' or active['lease_until']!=NEW_DEADLINE or active['draft']!=json.loads(draft):
        raise ValueError('EXISTING_ACTIVE_DRAFT_NOT_EXTENDED')
    if review.claim_view('reviewer','submitted',NEW_DEADLINE+1)['state']!='submitted':
        raise ValueError('SUBMITTED_REVIEW_STATE_CHANGED')
    if list(db.execute('SELECT * FROM claims'))!=original:raise ValueError('FIXTURE_ROWS_WERE_REWRITTEN')
    if review.claim_view('reviewer','active',NEW_DEADLINE)['state']!='expired':raise ValueError('CUTOFF_NOT_ENFORCED')
    if list(db.execute('SELECT * FROM claims'))!=original:raise ValueError('FIXTURE_ROWS_WERE_REWRITTEN')
    print('DEADLINE_TESTS=PASS; ONLY_THREE_SOURCE_FILES_CHANGED; EXISTING_CLAIM_ROWS_AND_DRAFTS_UNCHANGED')

if __name__=='__main__':main()
