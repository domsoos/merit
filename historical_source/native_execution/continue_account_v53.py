"""Account a granted allocation even if the child fails before writing its binding."""
from datetime import datetime,timezone
import subprocess
from continue_context_v53 import lock,read,write,old_hold


def discover(c,plan,run=subprocess.run):
    # The cryptographic nonce is part of this attempt's job name; never match a prefix.
    start=datetime.fromtimestamp(plan['requested_at']-86400,timezone.utc).strftime('%Y-%m-%d')
    result=run(['sacct','-X','-n','-P','-u',c.c.B.OWNER,'-S',start,
        '--name='+plan['job_name'],'--format=JobIDRaw,JobName%96,User%32'],
        check=True,capture_output=True,text=True,timeout=30)
    rows=[line.strip().split('|') for line in result.stdout.splitlines() if line.strip()]
    rows=[r for r in rows if len(r)>=3 and r[1].strip()==plan['job_name'] and r[2].strip()==c.c.B.OWNER]
    if len(rows)!=1 or not rows[0][0].strip().isdecimal():raise ValueError('EXACT_NEW_ALLOCATION_DISCOVERY_UNCONFIRMED')
    return rows[0][0].strip()


def reconcile(c):
    with lock(c):
        plan=read(c,c.plan);job=plan.get('slurm_job_id') or discover(c,plan)
        # terminal_record rechecks exact name, owner, account, QoS, GPU count and end state.
        row=terminal(c,job,plan['job_name']);spent=2*int(row['ElapsedRaw'])
        from budget_v54 import guard
        guard(c)
        if spent>6360:raise ValueError('NEW_HOLD_BUDGET_EXCEEDED_RECONCILE_REQUIRED')
        hold=read(c,c.hold);hold.update(state='ACCOUNTED',spent_gpu_seconds=spent,terminal_allocation=row)
        write(c,c.hold,hold)
        plan.update(slurm_job_id=job,allocation_terminal_verified=True,new_spent_gpu_seconds=spent);write(c,c.plan,plan)
        if old_hold(c)!=plan['old_hold_sha256']:raise ValueError('ORIGINAL_HOLD_CHANGED')
    print('NEW_HOLD_ACCOUNTED; GPU_SECONDS='+str(spent)+'; ATTEMPT_CAP=6360; PRIOR_C0_SPEND=794; TOTAL_CAP=7200; ORIGINAL_HOLD_UNCHANGED')


def terminal(c,job,name):
    # Extend the pinned parser's terminal states only for this NEW allocation.
    # The original nine-job policy and original controller remain unchanged.
    import ast
    import inspect
    from types import FunctionType
    original=c.c.terminal_record
    if not isinstance(original,FunctionType) or original.__name__!='terminal_record':return original(job,name)
    text=inspect.getsource(original)
    tree=ast.parse(text)
    replacements=0
    for node in ast.walk(tree):
        if isinstance(node,ast.Set) and {getattr(value,'value',None) for value in node.elts}=={'FAILED','COMPLETED','CANCELLED'}:
            node.elts.extend(ast.Constant(value=value) for value in ('TIMEOUT','OUT_OF_MEMORY','NODE_FAIL','PREEMPTED','BOOT_FAIL','DEADLINE','REVOKED'))
            replacements+=1
    if replacements!=1:raise ValueError('NEW_ACCOUNTING_TERMINAL_POLICY_ANCHOR_CHANGED')
    scope=dict(original.__globals__)
    exec(compile(ast.fix_missing_locations(tree),'new-allocation-terminal-policy','exec'),scope)
    return scope[original.__name__](job,name)


def finalize(c,primary):
    try:reconcile(c)
    except BaseException as failure:
        if primary is None:raise
        primary.add_note('NEW_ALLOCATION_ACCOUNTING_UNCONFIRMED:'+type(failure).__name__)
        print('NEW_HOLD_ACCOUNTING=UNCONFIRMED; HOLD_PRESERVED; ERROR_CLASS='+type(failure).__name__,flush=True)
