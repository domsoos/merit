"""Derive a single reviewed recovery attempt; original sources and holds stay intact."""
import ast
from pathlib import Path

PROFILE='41c57500d95928e908c83412644c5ea4353fe30ada16f7214515ac543dd112ab'


def audit(c):
    from transition_control import audit as older
    from continue_context_v53 import read,sha,old_hold
    rows,pins=older(c)
    plan=read(c,c.folder/'c0-continuation-v57.json');name='c0-native-hold-v57.json';hold=read(c,c.folder/name)
    if (plan.get('slurm_job_id')!='61295597' or plan.get('exit_code')!=0
        or plan.get('allocation_terminal_verified') is not True or plan.get('relay_final_sync_verified') is not True
        or plan.get('profile_sha256')!=PROFILE or hold.get('profile_sha256')!=PROFILE or hold.get('nonce')!=plan.get('nonce')
        or hold.get('state')!='ACCOUNTED' or hold.get('spent_gpu_seconds')!=4108 or hold.get('reserved_gpu_seconds')!=5760
        or old_hold(c)!=plan['old_hold_sha256']):raise ValueError('EXACT_V57_ACCOUNTING_REQUIRED')
    row=c.c.terminal_record('61295597',plan['job_name'])
    if row['ElapsedRaw']!='2054' or row['State']!='COMPLETED':raise ValueError('V57_TERMINAL_RECORD_CHANGED')
    rows.append(row);pins[name]=sha(c.api._read_file(c.folder/name))
    return rows,pins


def paused(c,ex):
    status=ex.read('status');science=ex.read('science')
    if (status.get('state')!='STOPPED' or status.get('slurm_job_id')!='61295597'
        or ex.read('worker-claim').get('slurm_job_id')!='61295597' or science.get('state')!='NATIVE_INCOMPLETE'
        or science.get('all_four_native_outputs') is not False or science.get('community_executed') is not False
        or ex.read('control').get('stop_requested') is not False):raise ValueError('EXACT_NATIVE_INCOMPLETE_EXCHANGE_REQUIRED')
    turns=ex.read('queue')['turns'];request=ex.read('request-000001');response=ex.read('response-000001')
    if (len(turns)!=1 or turns[0].get('state')!='ANSWERED' or response.get('state')!='ANSWERED' or response.get('error') is not None
        or any(response.get(k)!=request.get(k) or turns[0].get(k)!=request.get(k) for k in ('sequence','request_id','input_sha256'))):raise ValueError('PAUSED_TURN_BINDING_CHANGED')


def transform(name,s):
    from transition_control import once,replace_function
    if name=='continue_context_v53.py':
        for a,b in (('warm-relay-c0-v57-','warm-relay-c0-v58-'),('warm-v28.prepared-c0-v57','warm-v28.prepared-c0-v58'),
            ('warm-v28.saved-61293510','warm-v28.saved-61295597'),('c0-continuation-v57.json','c0-continuation-v58.json'),
            ('c0-native-hold-v57.json','c0-native-reuse-hold-v58.json')):s=once(s,a,b)
    elif name=='completion_policy.py':
        s=replace_function(s,'previous','def previous(c):\n    from native_control_v58 import audit\n    return audit(c)\n')
        s=replace_function(s,'paused','def paused(c,exchange):\n    guard(c)\n    from native_control_v58 import paused as check\n    return check(c,exchange)\n')
        s=once(s,"c.profile.get('prior_c0_gpu_seconds') != 4818","c.profile.get('prior_c0_gpu_seconds') != 8926")
        s=once(s,"c.profile.get('total_c0_cap_gpu_seconds') != 10622","c.profile.get('total_c0_cap_gpu_seconds') != 14686")
        s=once(s,"    from context_policy import read as context_read","    if sha(c.api._read_file(Path(c.profile['native_reuse_path'])))!=c.profile['native_reuse_sha256']:raise ValueError('NATIVE_REUSE_DESCRIPTOR_CHANGED')\n    from context_policy import read as context_read")
        s='from pathlib import Path\n'+s
        s=once(s,"        encoded = json.dumps(progress, sort_keys=True)","        progress.update(native_completed=science.get('native_completed'),sakana_stage=enum(science.get('sakana_stage')),sakana_completed_calls=science.get('sakana_completed_calls'))\n        encoded = json.dumps(progress, sort_keys=True)")
    elif name=='continue_state_v53.py':
        s=s.replace('4818','8926').replace('10622','14686').replace('additional_gpu_seconds=0','additional_gpu_seconds=4064').replace('ADDITIONAL_AUTHORIZATION=0','ADDITIONAL_AUTHORIZATION=4064')
        s=s.replace('I_RESUME_WITHIN_C0_14686_GPU_SECONDS','I_AUTHORIZE_TOTAL_C0_14686_GPU_SECONDS').replace('C0_EXISTING_BUDGET_RESERVED','C0_SELECTIVE_NATIVE_HOLD')
        for a,b in (('merit-c0-v57-','merit-c0-v58-'),('61293510','61295597'),('c0-native-hold-v57.json','c0-native-reuse-hold-v58.json'),
            ('c0-binding-v57.json','c0-binding-v58.json'),('warm-c0-native-v57','warm-c0-native-v58')):s=s.replace(a,b)
    elif name=='continue_launch_v53.py':
        s=once(s,"'transition_control.py'}","'transition_control.py','native_control_v58.py'}")
        s=s.replace('c0-binding-v57.json','c0-binding-v58.json')
        s=once(s,"    job=info['JobId']","    environment.update(MERIT_NATIVE_REUSE_V58=c.profile['native_reuse_path'],MERIT_NATIVE_REUSE_SHA_V58=c.profile['native_reuse_sha256'],MERIT_SAKANA_CHECKPOINT_V58=c.profile['sakana_checkpoint_root'])\n    job=info['JobId']")
    elif name=='continue_account_v53.py':s=s.replace('PRIOR_C0_SPEND=4818; TOTAL_C0_CAP=10622','PRIOR_C0_SPEND=8926; TOTAL_C0_CAP=14686')
    ast.parse(s);return s


def patch_outputs(files,repo):
    from transition_control import once
    from sakana_checkpoint_v58 import read,sha
    name='worker/pilot_worker_v40.py';before=sha(files[name]);text=files[name].decode()
    text=once(text,'Generated using saved source-checked reviews, a current coverage assessment, and four new native framework runs.',
        'Generated using saved source-checked evidence and four native framework outputs; three are reused from job 61295597 and Sakana ran in this attempt.')
    files[name]=text.encode();name='worker/pilot_worker_v46.py';files[name]=once(files[name].decode(),before,sha(text.encode())).encode()
    raw=read(repo/'scripts/runners/cosci.py')
    if sha(raw)!='8a72f5552729b614c4131cb890dd7cd28fc06de2a7f173965a08664997b3c7d9':raise ValueError('PINNED_COSCI_SOURCE_CHANGED')
    text=once(raw.decode(),'    request = json.loads(','    (output_dir / "SUCCESS").unlink(missing_ok=True)\n    request = json.loads(')
    text=once(text,'    if not final_text:\n        return 3\n\n    return 0','    if not final_text:\n        return 3\n\n    (output_dir / "SUCCESS").touch()\n    return 0')
    files['cosci_runner_v58.py']=text.encode()


def check_full_method(runtime,repo,profile):
    import subprocess,sys,hashlib
    path=repo/'staging/c0-v57/transition_smoke.py'
    if hashlib.sha256(path.read_bytes()).hexdigest()!=profile['full_worker_smoke_source_sha256']:raise ValueError('OLD_CPU_SMOKE_CHANGED')
    subprocess.run([sys.executable,'-B',str(path),str(runtime),str(repo),'fixed'],check=True)
