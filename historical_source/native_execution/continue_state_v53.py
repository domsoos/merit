"""CPU prepare, explicit new hold, and one-use activation; preserve old artifacts."""
import secrets
import time
from continue_context_v53 import lock,read,write,old_hold,sha,fingerprint,prepared
from preflight_continue_v53 import accounting,RID
from completion_policy import paused,guard


def prepare(c):
    with lock(c):
        if c.plan.exists():
            plan,relay=prepared(c)
            if plan['state']!='PREPARED':raise ValueError('CONTINUATION_ALREADY_RESERVED')
            relay.cycle();return plan
        accounting(c.c)
        original=c.api.Exchange(c.current);original.owned('domsoos')
        paused(c,original)
        if any(p.exists() or p.is_symlink() for p in (c.fresh,c.parent,c.archive,c.hold)):
            raise ValueError('CONTINUATION_ARTIFACT_ALREADY_EXISTS')
        quota_sha=old_hold(c);question=original.read('request-000001')
        prior=original.read('manifest')
        fresh=c.api.Exchange.create(c.fresh,run_id=RID,owner='domsoos',model=prior['model'],wall_seconds=5400,
            idle_seconds=min(prior['idle_seconds'],300),max_turns=prior['max_turns'])
        fresh.seed('domsoos',question['request_id'],question['text'])
        c.parent.mkdir(mode=0o700)
        workspace=c.api._read_file(c.folder/'workspace-request.json')
        c.api._atomic(c.parent/'workspace-request.json',workspace)
        relay=c.R.Relay.clone(c.api,fresh,c.control);relay.cycle()
        nonce=secrets.token_hex(16)
        plan=dict(schema='merit-single-c0-continuation-v53',state='PREPARED',nonce=nonce,
            profile_sha256=c.profile_sha,old_hold_sha256=quota_sha,old_cfs_sha256=fingerprint(c,original),
            old_dispatch_sha256=sha(c.api._read_file(c.folder/'dispatch.json')),
            workspace_sha256=sha(workspace),wall_seconds=5400,gpus=2,new_hold_gpu_seconds=10800,
            job_name='merit-c0-v60-'+RID[:8]+'-'+nonce,created_at=time.time(),automatic_restart=False)
        write(c,c.plan,plan)
    print('C0_FRESH_EXCHANGE_AND_RELAY=PASS; OLD_HOLD_UNCHANGED; NEW_HOLD_NOT_AUTHORIZED; NEW_ALLOCATIONS=0')
    return plan


def authorize(c,confirmation):
    if confirmation!='I_AUTHORIZE_TOTAL_C0_22512_GPU_SECONDS':raise ValueError('EXPLICIT_NEW_BUDGET_AUTHORIZATION_REQUIRED')
    with lock(c):
        guard(c)
        plan,_=prepared(c)
        if plan['state']!='PREPARED' or c.hold.exists() or c.hold.is_symlink():raise ValueError('NEW_HOLD_ALREADY_EXISTS_OR_ATTEMPT_USED')
        hold=dict(schema='merit-separate-c0-hold-v53',state='HELD',owner_id='domsoos',run_id=RID,
            reserved_gpu_seconds=10800,gpus=2,wall_seconds=5400,nonce=plan['nonce'],
            profile_sha256=c.profile_sha,original_hold_unchanged=True,total_c0_cap_gpu_seconds=22512,prior_c0_gpu_seconds=11712,additional_gpu_seconds=7826,authorized_at=time.time())
        write(c,c.hold,hold)
    print('C0_SELECTIVE_NATIVE_HOLD=10800; PRIOR_C0_SPEND=11712; TOTAL_C0_CAP=22512; ADDITIONAL_AUTHORIZATION=7826; ORIGINAL_14400_HOLD_UNCHANGED; NEW_ALLOCATIONS=0')


def held(c,plan):
    if not c.hold.is_file() or c.hold.is_symlink():raise ValueError('NEW_SEPARATE_HOLD_REQUIRED')
    hold=read(c,c.hold)
    expected=dict(state='HELD',reserved_gpu_seconds=10800,gpus=2,wall_seconds=5400,
        nonce=plan['nonce'],profile_sha256=c.profile_sha,owner_id='domsoos',run_id=RID)
    if any(hold.get(k)!=v for k,v in expected.items()):raise ValueError('NEW_SEPARATE_HOLD_NOT_VALID')
    return hold


def reserve(c):
    with lock(c):
        plan,relay=prepared(c);guard(c);held(c,plan);accounting(c.c)
        if plan['state']!='PREPARED':raise ValueError('NO_AUTOMATIC_RESTART_OR_SECOND_ALLOCATION')
        old=c.api.Exchange(c.current)
        archived=c.folder/'dispatch.saved-61303292.json'
        if archived.exists() or archived.is_symlink():raise ValueError('OLD_DISPATCH_ARCHIVE_ALREADY_EXISTS')
        with c.R.bounded_lock(c.api,old):
            if fingerprint(c,old)!=plan['old_cfs_sha256'] or sha(c.api._read_file(c.folder/'dispatch.json'))!=plan['old_dispatch_sha256']:
                raise ValueError('WEBSITE_CHANGED_SINCE_CPU_PREPARATION')
            if c.archive.exists():raise ValueError('OLD_EXCHANGE_ARCHIVE_ALREADY_EXISTS')
            plan.update(state='ACTIVATING');write(c,c.plan,plan)
            old.path.rename(c.archive);c.fresh.rename(c.current)
        relay=c.R.Relay(c.api,c.api.Exchange(c.current),c.api.Exchange(c.control));relay.cycle()
        dispatch=read(c,c.folder/'dispatch.json')
        write(c,archived,dispatch)
        dispatch.update(state='INTERACTIVE_PREPARED',slurm_job_id=None,previous_slurm_job_id='61303292',
            science_manifest_sha256=c.profile['runtime_manifest_sha256'],worker_runtime='warm-c0-native-v60',
            reserved_gpu_seconds=10800,separate_budget_hold='c0-prefix-hold-v60.json',
            interactive_binding_record='c0-binding-v60.json')
        write(c,c.folder/'dispatch.json',dispatch)
        plan.update(state='ALLOCATION_REQUEST_RESERVED',requested_at=time.time())
        write(c,c.plan,plan)
        if old_hold(c)!=plan['old_hold_sha256']:raise ValueError('OLD_HOLD_CHANGED_DURING_ACTIVATION')
    return plan,relay
