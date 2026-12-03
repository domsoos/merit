
import hashlib
from pathlib import Path

PINS = {
    'queueing.py': '0eb96db88f2beae91640c9f130774dd63d5737ed0c64bf98514d4f41ba8fdfea',
    'review_v96.py': 'e2021c7bab75590b25a24e8dd4056ed843042e3b53852fb3e58a33aca6eb5f10',
    'app.js': '019c9dcc797451019d3d3c2f183c83dca364833a185a170896e3903088865317',
    'ui.js': 'e1020024667c0060a06cb047994e268aa339400e8229484d615517c0eec5dc91',
    'index.html': 'e61b13d9dca7ed4aee06dd85df7c8f01b5c1e328c5e844420c2d93fb0b43e460',
}

def once(source, old, new):
    if source.count(old) != 1:
        raise ValueError('SOURCE_ANCHOR_CHANGED: ' + old[:100])
    return source.replace(old, new, 1)

def patch(root):
    package = Path(root)/'services/review_v53'
    files = {name:(package/name).read_text() for name in PINS}
    for name, pin in PINS.items():
        if hashlib.sha256((package/name).read_bytes()).hexdigest() != pin:
            raise ValueError('CURRENT_SOURCE_DIFFERS: ' + name)

    source = files['queueing.py']
    source = once(source, "(user,)).fetchone()[0]>=10)",
                          "(user,)).fetchone()[0]>=13)")
    source = once(source, "(user,)).fetchone()[0] >= 10:",
                          "(user,)).fetchone()[0] >= 13:")
    source = once(source, 'if personal >= 10 else None',
                          'if personal >= 13 else None')
    files['queueing.py'] = source

    files['review_v96.py'] = once(
        files['review_v96.py'],
        "claim_limit_reached=result['completed']>=10",
        "claim_limit_reached=result['completed']>=13")
    files['app.js'] = once(
        files['app.js'],
        'You have submitted 10 counted reviews, or the study has reached 50.',
        'You have submitted 13 counted reviews, or the study has reached 50.')
    files['ui.js'] = once(
        files['ui.js'], 'You have reached 10 counted reviews.',
        'You have reached 13 counted reviews.')

    source = once(
        files['index.html'], 'Submit up to 10 counted hypothesis reviews.',
        'The original target is 10 reviews. You may submit up to 3 additional counted reviews to help complete the study.')
    source = once(source, '/review/ui.js?v=open-queue-1',
                          '/review/ui.js?v=extra-three-1')
    files['index.html'] = once(
        source, '/review/app.js?v=open-queue-1',
        '/review/app.js?v=extra-three-1')

    if 'personal_target=10' not in files['review_v96.py'] or \
       "${data.completed||0} of 10 completed" not in files['app.js']:
        raise ValueError('ORIGINAL_TARGET_DISPLAY_CHANGED')

    for name, source in files.items():
        if name.endswith('.py'):
            compile(source, name, 'exec')
    for name, source in files.items():
        (package/name).write_text(source)
        (package/name).chmod(0o644)
    print('CAP_13_ORIGINAL_TARGET_10=PASS; NO_REVIEW_DATABASE_OPENED')

if __name__ == '__main__':
    patch('/app')
