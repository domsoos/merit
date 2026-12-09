"""One source-bound checkpoint resume with a separately approved larger allocation."""
import ast
from pathlib import Path

PROFILE='5c5c3e5d4c7e8d1c0117537ee6029cbcc739a927a7ac9c616722b8a0d96ad566'


def audit(c):
    from control_timeout_v59 import audit as previous
    from continue_context_v53 import read,sha,old_hold
    rows,pins=previous(c)
    plan=read(c,c.folder/'c0-continuation-v59.json');name='c0-timeout-hold-v59.json';hold=read(c,c.folder/name)
    if (plan.get('slurm_job_id')!='61303292' or plan.get('exit_code')!=0 or plan.get('profile_sha256')!=PROFILE
        or plan.get('allocation_terminal_verified') is not True or plan.get('relay_final_sync_verified') is not True
        or hold.get('state')!='ACCOUNTED' or hold.get('spent_gpu_seconds')!=1746 or hold.get('reserved_gpu_seconds')!=4680
        or hold.get('profile_sha256')!=PROFILE or hold.get('nonce')!=plan.get('nonce') or old_hold(c)!=plan['old_hold_sha256']):raise ValueError('EXACT_V59_ACCOUNTING_REQUIRED')
    row=c.c.terminal_record('61303292',plan['job_name'])
    if row['ElapsedRaw']!='873' or row['State']!='COMPLETED':raise ValueError('V59_TERMINAL_RECORD_CHANGED')
    rows.append(row);pins[name]=sha(c.api._read_file(c.folder/name));return rows,pins


def paused(c,ex):
    status=ex.read('status');science=ex.read('science')
    if (status.get('state')!='STOPPED' or status.get('slurm_job_id')!='61303292' or ex.read('worker-claim').get('slurm_job_id')!='61303292'
        or science.get('state')!='NATIVE_INCOMPLETE' or science.get('all_four_native_outputs') is not False
        or science.get('community_executed') is not False or ex.read('control').get('stop_requested') is not False):raise ValueError('EXACT_SAKANA_OUTPUT_PAUSE_REQUIRED')
    request=ex.read('request-000001');response=ex.read('response-000001');turns=ex.read('queue')['turns']
    if (len(turns)!=1 or response.get('state')!='ANSWERED' or response.get('error') is not None or turns[0].get('state')!='ANSWERED'
        or any(response.get(k)!=request.get(k) or turns[0].get(k)!=request.get(k) for k in ('sequence','request_id','input_sha256'))):raise ValueError('V59_TURN_BINDING_CHANGED')


def transform(name,s):
    from transition_control import once,replace_function
    if name=='continue_context_v53.py':
        for a,b in (('warm-relay-c0-v59-','warm-relay-c0-v60-'),('warm-v28.prepared-c0-v59','warm-v28.prepared-c0-v60'),
            ('warm-v28.saved-61298805','warm-v28.saved-61303292'),('c0-continuation-v59.json','c0-continuation-v60.json'),
            ('c0-timeout-hold-v59.json','c0-prefix-hold-v60.json')):s=once(s,a,b)
    elif name=='completion_policy.py':
        s=replace_function(s,'previous','def previous(c):\n    from control_resume_v60 import audit\n    return audit(c)\n')
        s=replace_function(s,'paused','def paused(c,exchange):\n    guard(c)\n    from control_resume_v60 import paused as check\n    return check(c,exchange)\n')
        s=once(s,"c.profile.get('prior_c0_gpu_seconds') != 9966","c.profile.get('prior_c0_gpu_seconds') != 11712")
        s=once(s,"c.profile.get('proposed_new_wall_seconds') != 2340","c.profile.get('proposed_new_wall_seconds') != 5400")
        s=once(s,"c.profile.get('total_c0_cap_gpu_seconds') != 14686","c.profile.get('total_c0_cap_gpu_seconds') != 22512")
        block="    raw=c.api._read_file(Path(c.profile['prefix_path']))\n    if sha(raw)!=c.profile['prefix_sha256']:raise ValueError('PREFIX_DESCRIPTOR_CHANGED')\n    prefix=json.loads(raw)\n    for name,pin in prefix['sha256'].items():\n        if Path(name).name!=name or sha(c.api._read_file(Path(prefix['source'])/name))!=pin:raise ValueError('PREFIX_SOURCE_CHANGED')\n"
        s=once(s,"    from context_policy import read as context_read",block+"    from context_policy import read as context_read")
    elif name=='continue_state_v53.py':
        s=s.replace('2340','5400').replace('4680','10800').replace('9966','11712').replace('14686','22512')
        s=s.replace('additional_gpu_seconds=0','additional_gpu_seconds=7826').replace('ADDITIONAL_AUTHORIZATION=0','ADDITIONAL_AUTHORIZATION=7826')
        s=once(s,'I_RESUME_WITHIN_C0_22512_GPU_SECONDS','I_AUTHORIZE_TOTAL_C0_22512_GPU_SECONDS')
        for a,b in (('merit-c0-v59-','merit-c0-v60-'),('61298805','61303292'),('c0-timeout-hold-v59.json','c0-prefix-hold-v60.json'),
            ('c0-binding-v59.json','c0-binding-v60.json'),('warm-c0-native-v59','warm-c0-native-v60')):s=s.replace(a,b)
    elif name=='continue_launch_v53.py':
        s=once(s,"'control_timeout_v59.py'}","'control_timeout_v59.py','control_resume_v60.py'}")
        s=s.replace('--time=00:39:00','--time=01:30:00').replace('c0-binding-v59.json','c0-binding-v60.json')
        s=once(s,"    job=info['JobId']","    environment.update(MERIT_SAKANA_PREFIX_V60=c.profile['prefix_path'],MERIT_SAKANA_PREFIX_SHA_V60=c.profile['prefix_sha256'])\n    job=info['JobId']")
    elif name=='continue_account_v53.py':s=s.replace('spent>4680','spent>10800').replace('ATTEMPT_CAP=4680; PRIOR_C0_SPEND=9966; TOTAL_C0_CAP=14686','ATTEMPT_CAP=10800; PRIOR_C0_SPEND=11712; TOTAL_C0_CAP=22512')
    ast.parse(s);return s


def patch(files):
    from transition_control import once
    name='community_prompts.py';text=files[name].decode()
    marker='    schema = copy.deepcopy(SCHEMAS'
    text=once(text,marker,"    if kind=='synthesis' and not history and initial==latest:\n        context.pop('current_proposals')\n        context['current_proposals_reference']='initial_proposals'\n"+marker)
    files[name]=text.encode()
    name='community_engine.py';files[name]=once(files[name].decode(),'min(300, deadline - time.monotonic())','deadline - time.monotonic()').encode()
    name='native_tune_v59.py';text=files[name].decode()
    for a,b in (("'expand':3072","'expand':6144"),("'score_child':1536","'score_child':2048"),("'final_select':1536","'final_select':3072")):
        text=once(text,a,b)
    text=once(text,"kwargs=dict(kwargs);stage=kwargs['stage']","kwargs=dict(kwargs);stage=kwargs['stage'];active['stage']=stage")
    files[name]=text.encode()
    from checkpoint_prefix_v60 import patch_checkpoint
    name='sakana_checkpoint_v58.py';files[name]=patch_checkpoint(files[name])
    name='native_reuse_v58.py';files[name]=once(files[name].decode(),"'--timeout','600'","'--timeout','4200'").encode()
    name='worker/science_session_legacy_v29.py';files[name]=once(files[name].decode(),'min(1800, int(self.deadline','min(4200, int(self.deadline').encode()
    name='worker/merit_4native_driver_v29.py';files[name]=once(files[name].decode(),'args.time_budget <= 1800','args.time_budget <= 4200').encode()
