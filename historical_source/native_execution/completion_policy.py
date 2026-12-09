from pathlib import Path
"""Exact previous spend, visible research progress and bounded accounting settlement."""
import json
import re
import time
from continue_context_v53 import read, old_hold, sha, lock, write


def previous(c):
    from control_resume_v60 import audit
    return audit(c)






def guard(c):
    _, hashes = previous(c)
    if c.profile.get('prior_c0_gpu_seconds') != 11712 or c.profile.get('parent_hold_sha256') != hashes:
        raise ValueError('PARENT_C0_ACCOUNTING_CHANGED')
    if c.profile.get('proposed_new_wall_seconds') != 5400 or c.profile.get('total_c0_cap_gpu_seconds') != 22512:
        raise ValueError('COMPLETION_BUDGET_PROFILE_CHANGED')
    if sha(c.api._read_file(Path(c.profile['native_reuse_path'])))!=c.profile['native_reuse_sha256']:raise ValueError('NATIVE_REUSE_DESCRIPTOR_CHANGED')
    raw=c.api._read_file(Path(c.profile['prefix_path']))
    if sha(raw)!=c.profile['prefix_sha256']:raise ValueError('PREFIX_DESCRIPTOR_CHANGED')
    prefix=json.loads(raw)
    for name,pin in prefix['sha256'].items():
        if Path(name).name!=name or sha(c.api._read_file(Path(prefix['source'])/name))!=pin:raise ValueError('PREFIX_SOURCE_CHANGED')
    from context_policy import read as context_read
    proof=json.loads(context_read(c.profile['current_coverage_path'],c.profile['current_coverage_sha256']))
    if proof.get('model_binding_sha256')!=c.profile['model_binding_sha256']:raise ValueError('COVERAGE_MODEL_BINDING_CHANGED')


def paused(c,exchange):
    guard(c)
    from control_resume_v60 import paused as check
    return check(c,exchange)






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
        progress.update(native_completed=science.get('native_completed'),sakana_stage=enum(science.get('sakana_stage')),sakana_completed_calls=science.get('sakana_completed_calls'))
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
