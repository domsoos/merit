"""Exact previous spend, visible research progress and bounded accounting settlement."""
import json
import re
import time
from continue_context_v53 import read, old_hold, sha, lock, write


def previous(c):
    rows = []
    hashes = {}
    for version, job, elapsed, spent, profile, hold_name in (
        ('v53', '61247527', '397', 794,
         '87f77580b897f2581301a01e80843ae824c81dfefcff8df1f8d612723e9d0dd6', 'c0-new-hold-v53.json'),
        ('v54', '61249308', '1314', 2628,
         'b3526e775eacee2cd4478cdabc4cac8a10b39472ed6f1e598da208162585358e', 'c0-resume-hold-v54.json'),
        ('v55', '61287348', '434', 868,
         'ceee90adee2c5e99aae13c7ab355749483776a2852b25e7271c88786bb8bb781', 'c0-completion-hold-v55.json'),
    ):
        plan = read(c, c.folder / ('c0-continuation-' + version + '.json'))
        hold = read(c, c.folder / hold_name)
        if (plan.get('slurm_job_id') != job or plan.get('exit_code') != (1 if version == 'v53' else 0)
                or plan.get('state') != 'SALLOC_COMMAND_EXITED'
                or plan.get('allocation_terminal_verified') is not True
                or plan.get('relay_final_sync_verified') is not True
                or plan.get('profile_sha256') != profile or hold.get('profile_sha256') != profile
                or hold.get('state') != 'ACCOUNTED' or hold.get('spent_gpu_seconds') != spent
                or hold.get('reserved_gpu_seconds') != (6360 if version == 'v54' else 7200)
                or hold.get('nonce') != plan.get('nonce') or old_hold(c) != plan['old_hold_sha256']):
            raise ValueError('EXACT_PRIOR_C0_ACCOUNTING_REQUIRED')
        row = c.c.terminal_record(job, plan['job_name'])
        if row['ElapsedRaw'] != elapsed or row['State'] != ('FAILED' if version == 'v53' else 'COMPLETED'):
            raise ValueError('PRIOR_C0_SLURM_RECORD_CHANGED')
        rows.append(row)
        hashes[hold_name] = sha(c.api._read_file(c.folder / hold_name))
    return rows, hashes


def guard(c):
    _, hashes = previous(c)
    if c.profile.get('prior_c0_gpu_seconds') != 4290 or c.profile.get('parent_hold_sha256') != hashes:
        raise ValueError('PARENT_C0_ACCOUNTING_CHANGED')
    if c.profile.get('proposed_new_wall_seconds') != 3120 or c.profile.get('total_c0_cap_gpu_seconds') != 10622:
        raise ValueError('COMPLETION_BUDGET_PROFILE_CHANGED')
    from context_policy import read as context_read
    proof=json.loads(context_read(c.profile['current_coverage_path'],c.profile['current_coverage_sha256']))
    if proof.get('model_binding_sha256')!=c.profile['model_binding_sha256']:raise ValueError('COVERAGE_MODEL_BINDING_CHANGED')


def paused(c, exchange):
    guard(c)
    status = exchange.read('status')
    science = exchange.read('science')
    if (status.get('state') != 'STOPPED' or status.get('slurm_job_id') != '61287348'
            or exchange.read('worker-claim').get('slurm_job_id') != '61287348'
            or science.get('state') != 'NEEDS_RETRY' or science.get('grounding_imported') is not True
            or science.get('native_executed') is not False or science.get('community_executed') is not False
            or exchange.read('control').get('stop_requested') is not False):
        raise ValueError('EXACT_COVERAGE_PAUSE_REQUIRED')
    turns = exchange.read('queue')['turns']
    if len(turns) != 1 or turns[0].get('sequence') != 1 or turns[0].get('state') != 'ANSWERED':
        raise ValueError('EXACT_SAVED_FIRST_TURN_REQUIRED')
    request = exchange.read('request-000001')
    response = exchange.read('response-000001')
    if (not response.get('answer') or response.get('error') is not None or response.get('state') != 'ANSWERED'
            or any(response.get(k) != request.get(k) or turns[0].get(k) != request.get(k)
                   for k in ('sequence', 'request_id', 'input_sha256'))):
        raise ValueError('PAUSE_RESPONSE_BINDING_CHANGED')


class ObservedRelay:
    def __init__(self, c, relay):
        self.c, self.relay, self.last, self.at = c, relay, None, 0
    def __getattr__(self, name):
        return getattr(self.relay, name)
    def cycle(self):
        result = self.relay.cycle()
        exchange = self.c.api.Exchange(self.c.control)
        status = exchange.read('status')
        science = exchange.read('science') if (self.c.control / 'science.json').exists() else {}
        enum = lambda value: value if isinstance(value, str) and re.fullmatch('[A-Z][A-Z0-9_]{0,70}', value) else None
        progress = dict(worker=enum(status.get('state')), research=enum(science.get('state')),
            native_complete=science.get('all_four_native_outputs') is True,
            community_complete=science.get('community_executed') is True,
            recorded_reply=science.get('community_reply_source') == 'RECORDED_C0_SYNTHESIS')
        encoded = json.dumps(progress, sort_keys=True)
        if encoded != self.last or time.monotonic() - self.at >= 30:
            print('C0_PROGRESS=' + encoded, flush=True)
            self.last, self.at = encoded, time.monotonic()
        return result


def settle(c, primary, reconcile):
    for attempt in range(8):
        try:
            reconcile(c)
            return
        except BaseException as failure:
            retry = isinstance(failure, ValueError) and str(failure).startswith(('WAIT_FOR_TERMINAL_ACCOUNTING:', 'PRIOR_ALLOCATION_NOT_CONFIRMED_RELEASED:'))
            if not retry or attempt == 7:
                if primary is None:
                    raise
                primary.add_note('ACCOUNTING_UNCONFIRMED:' + type(failure).__name__)
                print('ACCOUNTING_UNCONFIRMED; HOLD_PRESERVED', flush=True)
                return
            print('WAITING_FOR_SLURM_ACCOUNTING; ATTEMPT=' + str(attempt+1), flush=True)
            time.sleep(2)


def outcome(c):
    ex = c.api.Exchange(c.control)
    science = ex.read('science') if (c.control / 'science.json').exists() else {}
    complete = all(science.get(k) is True for k in ('all_four_native_outputs', 'native_executed', 'community_executed'))
    complete &= science.get('community_reply_source') == 'RECORDED_C0_SYNTHESIS'
    with lock(c):
        plan = read(c, c.plan)
        plan.update(scientific_completion_verified=complete)
        write(c, c.plan, plan)
    print('C0_OUTCOME=' + ('COMPLETED_WITH_RECORDED_REPLY' if complete else 'PAUSED_OR_INCOMPLETE'), flush=True)
    return complete
