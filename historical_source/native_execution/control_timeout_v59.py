"""Resume within the approved C0 cap after an exactly accounted native timeout."""
from pathlib import Path
import ast

PROFILE='6028d5aa75a94dddc73bd4e944bd88bc4853b9fe912b64bf5ca14523df974857'


def audit(c):
    from native_control_v58 import audit as previous
    from continue_context_v53 import read,sha,old_hold
    rows,pins=previous(c)
    plan=read(c,c.folder/'c0-continuation-v58.json');name='c0-native-reuse-hold-v58.json';hold=read(c,c.folder/name)
    if (plan.get('slurm_job_id')!='61298805' or plan.get('exit_code')!=0 or plan.get('profile_sha256')!=PROFILE
        or plan.get('allocation_terminal_verified') is not True or plan.get('relay_final_sync_verified') is not True
        or hold.get('state')!='ACCOUNTED' or hold.get('spent_gpu_seconds')!=1040 or hold.get('reserved_gpu_seconds')!=5760
        or hold.get('profile_sha256')!=PROFILE or hold.get('nonce')!=plan.get('nonce') or old_hold(c)!=plan['old_hold_sha256']):raise ValueError('EXACT_V58_ACCOUNTING_REQUIRED')
    row=c.c.terminal_record('61298805',plan['job_name'])
    if row['ElapsedRaw']!='520' or row['State']!='COMPLETED':raise ValueError('V58_TERMINAL_CHANGED')
    rows.append(row);pins[name]=sha(c.api._read_file(c.folder/name));return rows,pins


def paused(c,ex):
    status=ex.read('status');science=ex.read('science')
    if (status.get('state')!='STOPPED' or status.get('slurm_job_id')!='61298805' or ex.read('worker-claim').get('slurm_job_id')!='61298805'
        or science.get('state')!='NATIVE_INCOMPLETE' or science.get('all_four_native_outputs') is not False
        or science.get('community_executed') is not False or ex.read('control').get('stop_requested') is not False):raise ValueError('EXACT_V58_NATIVE_PAUSE_REQUIRED')
    turns=ex.read('queue')['turns'];request=ex.read('request-000001');response=ex.read('response-000001')
    if (len(turns)!=1 or turns[0].get('state')!='ANSWERED' or response.get('state')!='ANSWERED' or response.get('error') is not None
        or any(response.get(k)!=request.get(k) or turns[0].get(k)!=request.get(k) for k in ('sequence','request_id','input_sha256'))):raise ValueError('V58_TURN_BINDING_CHANGED')


def transform(name,s):
    from transition_control import once,replace_function
    if name=='continue_context_v53.py':
        for a,b in (('warm-relay-c0-v58-','warm-relay-c0-v59-'),('warm-v28.prepared-c0-v58','warm-v28.prepared-c0-v59'),
            ('warm-v28.saved-61295597','warm-v28.saved-61298805'),('c0-continuation-v58.json','c0-continuation-v59.json'),
            ('c0-native-reuse-hold-v58.json','c0-timeout-hold-v59.json')):s=once(s,a,b)
    elif name=='completion_policy.py':
        s=replace_function(s,'previous','def previous(c):\n    from control_timeout_v59 import audit\n    return audit(c)\n')
        s=replace_function(s,'paused','def paused(c,exchange):\n    guard(c)\n    from control_timeout_v59 import paused as check\n    return check(c,exchange)\n')
        s=once(s,"c.profile.get('prior_c0_gpu_seconds') != 8926","c.profile.get('prior_c0_gpu_seconds') != 9966")
        s=once(s,"c.profile.get('proposed_new_wall_seconds') != 2880","c.profile.get('proposed_new_wall_seconds') != 2340")
    elif name=='continue_state_v53.py':
        s=s.replace('2880','2340').replace('5760','4680').replace('8926','9966')
        s=s.replace('additional_gpu_seconds=4064','additional_gpu_seconds=0').replace('ADDITIONAL_AUTHORIZATION=4064','ADDITIONAL_AUTHORIZATION=0')
        s=once(s,'I_AUTHORIZE_TOTAL_C0_14686_GPU_SECONDS','I_RESUME_WITHIN_C0_14686_GPU_SECONDS')
        for a,b in (('merit-c0-v58-','merit-c0-v59-'),('61295597','61298805'),('c0-native-reuse-hold-v58.json','c0-timeout-hold-v59.json'),
            ('c0-binding-v58.json','c0-binding-v59.json'),('warm-c0-native-v58','warm-c0-native-v59')):s=s.replace(a,b)
    elif name=='continue_launch_v53.py':
        s=once(s,"'native_control_v58.py'}","'native_control_v58.py','control_timeout_v59.py'}")
        s=s.replace('--time=00:48:00','--time=00:39:00').replace('c0-binding-v58.json','c0-binding-v59.json')
    elif name=='continue_account_v53.py':s=s.replace('spent>5760','spent>4680').replace('ATTEMPT_CAP=5760; PRIOR_C0_SPEND=8926','ATTEMPT_CAP=4680; PRIOR_C0_SPEND=9966')
    ast.parse(s);return s


def patch_checkpoint(raw):
    from transition_control import once
    text=raw.decode()
    text=once(text,'    active={}\n','    active={}\n    from native_tune_v59 import install_policy\n    prepare=install_policy(engine,active)\n')
    text=once(text,'    def chat(self,**kwargs):\n','    def chat(self,**kwargs):\n        kwargs=prepare(kwargs)\n')
    text=once(text,"        result=original_run(**kwargs)","        active['output']=kwargs['output_dir']\n        result=original_run(**kwargs)")
    text=once(text,"identity.update(schema='merit-sakana-checkpoint-v58',","identity.update(policy_sha256=engine.__merit_policy_sha256,schema='merit-sakana-checkpoint-v58',")
    return text.encode()


def cpu_source(raw):
    from transition_control import once
    s=once(raw.decode(),';install(engine)',";engine._merit_request_v29=lambda cls,*a,**kw:cls(*a,**kw);install(engine)")
    s=once(s,",patch.object(engine,'_merit_request_v29',lambda cls,*a,**kw:cls(*a,**kw))",'')
    s=once(s,'timeout=180,root_drafts=2','timeout=600,root_drafts=2')
    s=once(s,"            kind=stages[index-1]","            kind=stages[index-1]\n            from native_tune_v59 import CAPS\n            assert payload['max_tokens']==CAPS[kind] and payload['response_format']['type']=='json_schema'\n            assert timeout>200")
    s=once(s,"if __name__=='__main__':check(*sys.argv[1:3])","if __name__=='__main__':\n    check(*sys.argv[1:3])\n    from native_tune_v59 import check_progress\n    check_progress(sys.argv[1])")
    return s


def patch_reuse(raw):
    from transition_control import once
    text=once(raw.decode(),"'--timeout','180'","'--timeout','600'")
    text=once(text,"        row=driver.run_system(","        os.environ['MERIT_SAKANA_WALL_V58']=str(time_budget)\n        row=driver.run_system(")
    return text.encode()
