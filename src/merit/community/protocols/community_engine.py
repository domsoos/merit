"""Run C0-C4 stages with round barriers, bounded repairs and scratch checkpoints."""
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import time
from .contracts import ALIASES, NOVELTY_POLICY, PROTOCOL_VERSION, fingerprint, stages
from .community_journal import IntegrityFailure, atomic, load, publish
from .community_prompts import ALGORITHM_POLICY, incoming, prompt
from .community_validation import ModelOutputIssue, validate


def run_community(*, level, goal, initial, evidence_pack, invoke, output, model, model_revision,
                  backend, deadline, seed=10000, feedback=(), progress=lambda **value: None,
                  token_count=None, context_limit=None, stopped=lambda: False, repair_limit=3,
                  algorithms=False):
    root = Path(output)
    if root.is_symlink():
        raise IntegrityFailure('INVALID_COMMUNITY_DIRECTORY')
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(root / '.lock', os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {'status': 'BUSY', 'community_executed': False}
        return _run(root=root, level=level, goal=goal, initial=initial, evidence_pack=evidence_pack,
                    invoke=invoke, model=model, model_revision=model_revision, backend=backend,
                    deadline=deadline, seed=seed, feedback=copy.deepcopy(feedback), progress=progress,
                    token_count=token_count, context_limit=context_limit, stopped=stopped, repair_limit=repair_limit,
                    algorithms=algorithms)
    finally:
        os.close(fd)


def _run(*, root, level, goal, initial, evidence_pack, invoke, model, model_revision, backend,
         deadline, seed, feedback, progress, token_count, context_limit, stopped, repair_limit, algorithms):
    if (set(initial) != set(ALIASES) or any(not isinstance(v, dict) or not v for v in initial.values())
            or not isinstance(goal, str) or not goal.strip()):
        raise IntegrityFailure('FOUR_FROZEN_NATIVE_PROPOSALS_REQUIRED')
    if evidence_pack.get('claim') != goal:
        raise IntegrityFailure('FROZEN_EVIDENCE_GOAL_MISMATCH')
    rows = evidence_pack.get('papers') or []
    if any(not isinstance(p, dict) or type(p.get('work_id')) is not int or p['work_id'] < 1 for p in rows):
        raise IntegrityFailure('INVALID_FROZEN_EVIDENCE_SOURCE')
    papers = {p['work_id']: p for p in rows}
    if len(papers) != len(rows):
        raise IntegrityFailure('DUPLICATE_FROZEN_EVIDENCE_SOURCE')
    if backend not in {'live', 'test_fixture'} or not model_revision or type(seed) is not int:
        raise IntegrityFailure('MODEL_PROVENANCE_REQUIRED')
    if backend == 'live' and (token_count is None or type(context_limit) is not int):
        raise IntegrityFailure('MODEL_CONTEXT_VERIFICATION_REQUIRED')
    schedule = stages(level)
    if repair_limit not in (3, 6):
        raise IntegrityFailure('INVALID_COMMUNITY_REPAIR_BUDGET')
    identity = {'protocol': PROTOCOL_VERSION, 'level': level, 'goal': goal, 'model': model,
                'model_revision': model_revision, 'backend': backend, 'seed': seed,
                'initial_sha256': fingerprint(initial), 'evidence_sha256': fingerprint(evidence_pack),
                'feedback_sha256': fingerprint(feedback), 'novelty_policy_sha256': fingerprint(ALGORITHM_POLICY if algorithms else NOVELTY_POLICY)}
    header = root / 'identity.json'
    if header.exists():
        if load(header) != identity:
            raise IntegrityFailure('COMMUNITY_INPUT_OR_PROTOCOL_CHANGED')
    else:
        atomic(header, identity)
    latest, history, final = copy.deepcopy(initial), [], None
    def pause(status, **fields):
        return publish(root, {**identity, 'status': status, 'community_executed': False,
                              'completed_stages': len(history), **fields})
    if not papers:
        return pause('NEEDS_EVIDENCE')
    round_kind, round_history, round_latest = None, [], {}
    for index, stage in enumerate(schedule, 1):
        if stopped():
            return pause('STOPPED')
        if time.monotonic() >= deadline:
            return pause('BUDGET_EXHAUSTED')
        kind, actor = stage['kind'], stage['actor']
        if round_kind != kind:
            round_kind = kind
            round_history, round_latest = copy.deepcopy(history), copy.deepcopy(latest)
        progress(phase=kind, actor=actor, completed_stages=len(history), total_stages=len(schedule))
        system, user = prompt(kind, actor, goal, initial, round_latest, round_history,
                              identity['evidence_sha256'], papers, feedback, algorithms=algorithms)
        expected = [x['review_id'] for x in incoming(round_history, actor)] if kind == 'rebuttal' else ()
        folder = root / ('%02d-%s-%s' % (index, kind, actor)); folder.mkdir(mode=0o700, exist_ok=True)
        stage_seed = int.from_bytes(hashlib.sha256(('%d|%s|%s' % (seed, kind, actor)).encode()).digest()[:4], 'big')
        request = {'system_prompt': system, 'user_prompt': user, 'seed': stage_seed,
                   'temperature': .2, 'max_tokens': 4096, 'model': model}
        request_sha = fingerprint(request)
        path = folder / 'request.json'
        if path.exists() and load(path) != request:
            raise IntegrityFailure('COMMUNITY_STAGE_CONTEXT_CHANGED')
        if not path.exists():
            atomic(path, request)
        cached = folder / 'validated.json'
        accepted = None
        if cached.exists():
            saved = load(cached)
            if (saved.get('request_sha256') != request_sha
                    or saved.get('output_sha256') != fingerprint(saved.get('output'))):
                raise IntegrityFailure('COMMUNITY_STAGE_ARTIFACT_CHANGED')
            accepted = saved['output']; validate(kind, accepted, actor, papers, expected_reviews=expected)
        else:
            repair = None
            for attempt in range(1, repair_limit + 1):
                if time.monotonic() >= deadline or stopped():
                    break
                current = dict(request)
                if repair:
                    current['user_prompt'] += '\nCORRECT YOUR PREVIOUS OUTPUT: ' + repair
                    current['seed'] = (current['seed'] + attempt - 1) % (2**32)
                if token_count and token_count([{'role': 'system', 'content': system},
                                                {'role': 'user', 'content': current['user_prompt']}]) + 4608 > context_limit:
                    return pause('CONTEXT_LIMIT', retry_stage=stage)
                response_path = folder / ('attempt-%d-response.json' % attempt)
                attempt_path = folder / ('attempt-%d-request.json' % attempt)
                if response_path.exists():
                    if load(attempt_path) != current:
                        raise IntegrityFailure('COMMUNITY_REPAIR_CONTEXT_CHANGED')
                    response = load(response_path)
                else:
                    atomic(attempt_path, current)
                    response = invoke(**current, timeout=max(.1, min(300, deadline - time.monotonic())))
                    atomic(response_path, response)
                try:
                    if (not isinstance(response, dict) or response.get('model') != model
                            or response.get('finish_reason') != 'stop'):
                        raise ModelOutputIssue('INCOMPLETE_OR_DIFFERENT_MODEL_RESPONSE')
                    content = response.get('content')
                    def nonfinite(_): raise ModelOutputIssue('NONFINITE_MODEL_JSON_VALUE')
                    value = json.loads(content, parse_constant=nonfinite) if isinstance(content, str) else content
                    validate(kind, value, actor, papers, expected_reviews=expected)
                except (ModelOutputIssue, json.JSONDecodeError) as exc:
                    repair = str(exc)
                    atomic(folder / ('attempt-%d-repair.json' % attempt), {'reason': repair})
                    continue
                accepted = value
                atomic(cached, {'request_sha256': request_sha, 'output': value,
                                'output_sha256': fingerprint(value), 'backend': backend})
                break
        if accepted is None:
            status = 'STOPPED' if stopped() else 'BUDGET_EXHAUSTED' if time.monotonic() >= deadline else 'NEEDS_RETRY'
            return pause(status, retry_stage=stage)
        history.append({'id': 'stage-%02d' % index, 'kind': kind, 'actor': actor, 'output': accepted})
        if kind in {'revision', 'evolution'}:
            latest[actor] = accepted
        if kind == 'synthesis':
            final = accepted
    return publish(root, {**identity, 'status': 'COMPLETED', 'community_executed': True,
        'completed_stages': len(history), 'protocol_model_calls': len(schedule), 'result': final,
        'novelty_assessment_status': 'PENDING_INDEPENDENT_SEARCH', 'physical_properties_validated': False,
        'claim_support_verified': False, 'eligible_scientific_result': False if backend == 'test_fixture'
        else 'REQUIRES_EVIDENCE_AND_NOVELTY_AUDIT'})
