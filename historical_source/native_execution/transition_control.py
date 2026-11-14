"""Audit settled attempts and derive a one-use resume within the approved cap."""
import ast

PROFILE='7902dd346365dc303c1c4740bc6662f71182eefd58319ae49475aca57d4560de'
HISTORY=(
('v53','61247527',397,794,7200,'87f77580b897f2581301a01e80843ae824c81dfefcff8df1f8d612723e9d0dd6','c0-new-hold-v53.json',1),
('v54','61249308',1314,2628,6360,'b3526e775eacee2cd4478cdabc4cac8a10b39472ed6f1e598da208162585358e','c0-resume-hold-v54.json',0),
('v55','61287348',434,868,7200,'ceee90adee2c5e99aae13c7ab355749483776a2852b25e7271c88786bb8bb781','c0-completion-hold-v55.json',0),
('v56','61293510',264,528,6240,PROFILE,'c0-context-hold-v56.json',1))


def audit(c):
    from continue_context_v53 import read,sha,old_hold
    rows=[];hashes={}
    for version,job,elapsed,spent,cap,pin,name,code in HISTORY:
        plan=read(c,c.folder/('c0-continuation-'+version+'.json'));hold=read(c,c.folder/name)
        if (plan.get('slurm_job_id')!=job or plan.get('exit_code')!=code
            or plan.get('allocation_terminal_verified') is not True or plan.get('relay_final_sync_verified') is not True
            or plan.get('profile_sha256')!=pin or hold.get('profile_sha256')!=pin or hold.get('nonce')!=plan.get('nonce')
            or hold.get('state')!='ACCOUNTED' or hold.get('spent_gpu_seconds')!=spent
            or hold.get('reserved_gpu_seconds')!=cap or old_hold(c)!=plan['old_hold_sha256']):
            raise ValueError('EXACT_SETTLED_C0_HISTORY_REQUIRED')
        row=c.c.terminal_record(job,plan['job_name'])
        if row['State']!=('FAILED' if code else 'COMPLETED') or row['ElapsedRaw']!=str(elapsed):raise ValueError('C0_ACCOUNTING_CHANGED')
        rows.append(row);hashes[name]=sha(c.api._read_file(c.folder/name))
    return rows,hashes


def failed(c,ex):
    status=ex.read('status');science=ex.read('science')
    if (status.get('state')!='FAILED' or status.get('slurm_job_id')!='61293510' or status.get('error')!='UnboundLocalError'
        or ex.read('worker-claim').get('slurm_job_id')!='61293510' or science.get('state')!='EVIDENCE_PACK_READY'
        or science.get('native_executed') is not False or science.get('community_executed') is not False):
        raise ValueError('EXACT_PRE_NATIVE_TRANSITION_FAILURE_REQUIRED')
    request=ex.read('request-000001');response=ex.read('response-000001');turns=ex.read('queue')['turns']
    if (len(turns)!=1 or turns[0].get('state')!='FAILED' or response.get('state')!='FAILED'
        or response.get('error')!='RESEARCH_SERVICE_UNAVAILABLE'
        or any(response.get(k)!=request.get(k) or turns[0].get(k)!=request.get(k) for k in ('sequence','request_id','input_sha256'))):
        raise ValueError('SAVED_FAILURE_BINDING_CHANGED')


def once(s,a,b):
    if s.count(a)!=1:raise ValueError('TRANSITION_SOURCE_ANCHOR_CHANGED')
    return s.replace(a,b,1)


def replace_function(source,name,body):
    node=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name==name)
    lines=source.splitlines(keepends=True)
    return ''.join(lines[:node.lineno-1])+body+'\n'+''.join(lines[node.end_lineno:])


def transform(name,s):
    if name=='continue_context_v53.py':
        for a,b in (('warm-relay-c0-v56-','warm-relay-c0-v57-'),('warm-v28.prepared-c0-v56','warm-v28.prepared-c0-v57'),
            ('warm-v28.saved-61287348','warm-v28.saved-61293510'),('c0-continuation-v56.json','c0-continuation-v57.json'),
            ('c0-context-hold-v56.json','c0-native-hold-v57.json')):s=once(s,a,b)
    elif name=='completion_policy.py':
        s=replace_function(s,'previous','def previous(c):\n    from transition_control import audit\n    return audit(c)\n')
        s=replace_function(s,'paused','def paused(c,exchange):\n    guard(c)\n    from transition_control import failed\n    return failed(c,exchange)\n')
        s=once(s,"c.profile.get('prior_c0_gpu_seconds') != 4290","c.profile.get('prior_c0_gpu_seconds') != 4818")
        s=once(s,"c.profile.get('proposed_new_wall_seconds') != 3120","c.profile.get('proposed_new_wall_seconds') != 2880")
    elif name=='continue_state_v53.py':
        s=s.replace('3120','2880').replace('6240','5760').replace('4290','4818')
        for a,b in (('merit-c0-v56-','merit-c0-v57-'),('61287348','61293510'),('c0-context-hold-v56.json','c0-native-hold-v57.json'),
            ('c0-binding-v56.json','c0-binding-v57.json'),('warm-c0-context-v56','warm-c0-native-v57')):s=s.replace(a,b)
    elif name=='continue_launch_v53.py':
        s=once(s,"'context_policy.py'}","'context_policy.py','transition_control.py'}")
        s=s.replace('--time=00:52:00','--time=00:48:00').replace('c0-binding-v56.json','c0-binding-v57.json')
    elif name=='continue_account_v53.py':
        s=once(s,'if spent>6240:','if spent>5760:')
        s=s.replace('ATTEMPT_CAP=6240; PRIOR_C0_SPEND=4290','ATTEMPT_CAP=5760; PRIOR_C0_SPEND=4818')
    ast.parse(s);return s
