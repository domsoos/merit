"""Private scratch checkpoints and complete model-attempt accounting."""
import json
import os
from pathlib import Path
import secrets


class IntegrityFailure(RuntimeError):
    pass


def load(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 8 * 1024 * 1024:
        raise IntegrityFailure('INVALID_COMMUNITY_ARTIFACT')
    return json.loads(path.read_text())


def atomic(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + '.tmp-' + secrets.token_hex(6))
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'w') as handle:
            json.dump(value, handle, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False)
            handle.write('\n'); handle.flush(); os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def accounting(root):
    responses = [load(path) for path in sorted(Path(root).glob('*/*-response.json'))]
    totals = [(x.get('usage') or {}).get('total_tokens')
              if isinstance(x, dict) and isinstance(x.get('usage') or {}, dict) else None for x in responses]
    known = [x for x in totals if type(x) is int and x >= 0]
    return {'attempt_responses': len(responses), 'known_total_tokens': sum(known),
            'total_tokens': sum(known) if len(known) == len(totals) else None,
            'unknown_usage_attempts': len(totals) - len(known)}


def publish(root, state):
    result = {**state, 'accounting': accounting(root)}
    atomic(Path(root) / 'result.json', result)
    return result
