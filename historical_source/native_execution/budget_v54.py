"""Reuse only the unused portion of the already authorized 7200-GPU-second pilot."""
import hashlib
from continue_context_v53 import read,old_hold

JOB='61247527'
PROFILE='87f77580b897f2581301a01e80843ae824c81dfefcff8df1f8d612723e9d0dd6'


def previous(c):
    plan=read(c,c.folder/'c0-continuation-v53.json')
    hold=read(c,c.folder/'c0-new-hold-v53.json')
    if (plan.get('slurm_job_id')!=JOB or plan.get('state')!='SALLOC_COMMAND_EXITED'
            or plan.get('allocation_terminal_verified') is not True
            or plan.get('relay_final_sync_verified') is not True
            or plan.get('profile_sha256')!=PROFILE or hold.get('profile_sha256')!=PROFILE
            or hold.get('nonce')!=plan.get('nonce') or hold.get('state')!='ACCOUNTED'
            or hold.get('reserved_gpu_seconds')!=7200 or hold.get('spent_gpu_seconds')!=794):
        raise ValueError('CONFIRMED_PRIOR_PILOT_ACCOUNTING_REQUIRED')
    row=c.c.terminal_record(JOB,plan['job_name'])
    if row.get('State')!='FAILED' or row.get('ElapsedRaw')!='397':raise ValueError('PRIOR_PILOT_ACCOUNTING_CHANGED')
    if old_hold(c)!=plan.get('old_hold_sha256'):raise ValueError('ORIGINAL_HOLD_CHANGED')
    return hold


def failed(c,exchange):
    previous(c)
    status=exchange.read('status');claim=exchange.read('worker-claim')
    science=exchange.read('science');question=exchange.read('request-000001')
    queue=exchange.read('queue')['turns'];control=exchange.read('control')
    if (status.get('state')!='FAILED' or status.get('slurm_job_id')!=JOB
            or status.get('instance')!=claim.get('instance') or claim.get('slurm_job_id')!=JOB
            or status.get('error')!='ScienceFailure' or status.get('reason')!='SCIENCE_PROCESS_FAILED'
            or control.get('stop_requested') is not False
            or science.get('state')!='COVERAGE_ASSESSMENT' or science.get('grounding_imported') is not True
            or science.get('native_executed') is not False or science.get('community_executed') is not False):
        raise ValueError('EXACT_PRE_NATIVE_COVERAGE_FAILURE_REQUIRED')
    if len(queue)!=1 or queue[0].get('sequence')!=1 or queue[0].get('state')!='FAILED':
        raise ValueError('FAILED_FIRST_TURN_REQUIRED')
    if any(queue[0].get(key)!=question.get(key) for key in ('request_id','input_sha256')):
        raise ValueError('FAILED_QUESTION_BINDING_CHANGED')
    response=exchange.read('response-000001')
    message=('A research service problem stopped this attempt. Your request is saved. '
        'Please contact the MERIT operator with run reference '+exchange.read('manifest')['run_id']+'.')
    if (response.get('state')!='FAILED' or response.get('error')!='RESEARCH_SERVICE_UNAVAILABLE'
            or response.get('answer')!=message or response.get('science_verified') is not False
            or response.get('response_id') is not None
            or any(response.get(key)!=question.get(key) for key in ('sequence','request_id','input_sha256'))):
        raise ValueError('EXACT_SERVICE_FAILURE_NOTICE_REQUIRED')
    return True


def guard(c):
    previous(c)
    raw=c.api._read_file(c.folder/'c0-new-hold-v53.json')
    if hashlib.sha256(raw).hexdigest()!=c.profile.get('parent_pilot_hold_sha256'):raise ValueError('PARENT_PILOT_HOLD_CHANGED')
    if c.profile.get('prior_c0_spent_gpu_seconds')!=794 or c.profile.get('remaining_authorized_gpu_seconds')!=6406:
        raise ValueError('RETRY_BUDGET_PROFILE_CHANGED')
    if c.profile.get('proposed_new_wall_seconds')!=3180 or c.profile.get('proposed_separate_hold_gpu_seconds')!=6360:
        raise ValueError('RETRY_ALLOCATION_CAP_CHANGED')
