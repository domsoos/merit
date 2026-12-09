"""Patch audited application source; never open the production database."""
import ast
import hashlib
import json
from pathlib import Path

PINS = {
    'queueing.py': '7ddd511c178bf8a2ce8451fd54f5c7fe80b8016b7ad5dda477ac9dbc61c95c18',
    'review_v96.py': '2c5227f7d724b6aa1fb50549b3d405c5924c811e0a7034d8191bef2615ee2808',
    'app.js': '59d3c63743fa41eed7dc5d3d50eb2fbe3b202d7167a1822e16b9006ec7dd8ea1',
    'index.html': 'e00092b829511381a5f1b1ae48fca5f0d66bca6d00fd655e688fa6ee82931718',
}

def once(text, before, after):
    if text.count(before) != 1:
        raise ValueError('AUDITED_SOURCE_ANCHOR_CHANGED: ' + before[:120])
    return text.replace(before, after, 1)

def prepare(root):
    package = root / 'services/review_v53'
    original = {}
    for name, pin in PINS.items():
        raw = (package / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != pin:
            raise ValueError('AUDITED_SOURCE_CHANGED: ' + name)
        original[name] = raw.decode('utf-8')
    if (package/'balance_v101.py').exists():
        raise ValueError('UNEXPECTED_EXISTING_V101_HELPER')

    source = original['queueing.py']
    source = once(
        source,
        'from .storage import Store, PROBLEMS, VERSION, answers, encoded',
        'from .storage import Store, PROBLEMS, VERSION, answers, encoded\n'
        'from .balance_v101 import admissible_items, REVIEW_DEADLINE'
    )
    source = once(
        source,
        "available = {p: 0 for p in profile['expertise']}",
        'available = {p: 0 for p in PROBLEMS}\n            eligible = []'
    )
    source = once(
        source,
        '                    available[problem] += 1',
        '                    eligible.append((item, problem))'
    )
    source = once(
        source,
        '            done = self.db.execute(',
        '            allowed = admissible_items(self.db, user, [item for item, _ in eligible])\n'
        '            for item, problem in eligible:\n'
        '                if item in allowed:\n'
        '                    available[problem] += 1\n'
        '            done = self.db.execute('
    )
    source = once(
        source,
        "if problem is not None and problem not in profile['expertise']:",
        'if problem is not None and problem not in PROBLEMS:'
    )
    source = once(
        source,
        "raise ValueError('PROBLEM_NOT_IN_EXPERTISE')",
        "raise ValueError('UNKNOWN_PROBLEM')"
    )
    source = once(
        source,
        "rows = [r for r in rows if r[1] in profile['expertise'] and (problem is None or r[1] == problem) and (r[2] < 2)]",
        "rows = [r for r in rows if (problem is None or r[1] == problem) and (r[2] < 2)]\n"
        "                allowed = admissible_items(self.db, user, [r[0] for r in rows])\n"
        "                rows = [r for r in rows if r[0] in allowed]"
    )
    source = once(
        source,
        "rows.sort(key=lambda r: (r[3], -r[2], hashlib.sha256((user + '|' + r[0]).encode()).hexdigest()))",
        """# Allocation and occupancy checks remain in the existing transaction.
                    problem_load = dict(self.db.execute(
                        "SELECT i.problem,COUNT(*) FROM claims c JOIN items i ON i.id=c.item "
                        "WHERE c.state IN ('active','submitted') GROUP BY i.problem"))
                    personal_load = dict(self.db.execute(
                        "SELECT i.problem,COUNT(*) FROM claims c JOIN items i ON i.id=c.item "
                        "WHERE c.reviewer=? AND c.state IN ('active','submitted') GROUP BY i.problem",
                        (user,)))
                    rows.sort(key=lambda r: (
                        problem_load.get(r[1], 0), personal_load.get(r[1], 0),
                        r[2], r[3], hashlib.sha256((user + '|' + r[0]).encode()).hexdigest()))"""
    )

    before_tree, after_tree = ast.parse(original['queueing.py']), ast.parse(source)
    for method in ('event', 'change'):
        def find(tree):
            return next(
                n for cls in tree.body if isinstance(cls, ast.ClassDef)
                for n in cls.body
                if isinstance(n, ast.FunctionDef) and n.name == method
            )
        if ast.dump(find(before_tree)) != ast.dump(find(after_tree)):
            raise ValueError('PROTECTED_REVIEW_METHOD_CHANGED: ' + method)

    # Existing active rows retain their stored values. The application honors
    # the extended deadline when displaying, saving and submitting them.
    source = once(
        source,
        '"SELECT id,reviewer FROM claims WHERE state=\'active\' AND until<=?", (now,)',
        '"SELECT id,reviewer FROM claims WHERE state=\'active\' AND MAX(until,?)<=?", (REVIEW_DEADLINE, now)'
    )
    source = once(
        source,
        "        if state == 'active' and until <= now:",
        "        if state == 'active':\n"
        "            until = max(until, REVIEW_DEADLINE)\n"
        "        if state == 'active' and until <= now:"
    )
    source = once(
        source,
        "user, request, now + 86400, 'active'",
        "user, request, REVIEW_DEADLINE, 'active'"
    )
    source = once(
        source,
        '            else:\n'
        '                if self.db.execute("SELECT COUNT(*) FROM claims WHERE reviewer=? AND state IN (\'active\',\'submitted\')", (user,)).fetchone()[0] >= 10:',
        '            else:\n'
        '                if now >= REVIEW_DEADLINE:\n'
        '                    raise ValueError("STUDY_REVIEW_DEADLINE_PASSED")\n'
        '                if self.db.execute("SELECT COUNT(*) FROM claims WHERE reviewer=? AND state IN (\'active\',\'submitted\')", (user,)).fetchone()[0] >= 10:'
    )
    changed = {'queueing.py': source}

    source = original['review_v96.py']
    source = once(
        source,
        "        if problem not in profile['expertise']:continue\n",
        ''
    )
    source = once(
        source,
        "if not profile or not profile['approved'] or problem not in profile['expertise']:raise PermissionError('REVIEW_NOT_AVAILABLE')",
        "if not profile or not profile['approved']:raise PermissionError('REVIEW_NOT_AVAILABLE')"
    )
    before_tree, after_tree = ast.parse(original['review_v96.py']), ast.parse(source)
    for method in ('packets', 'migrate', 'ensure', 'literature_agreement'):
        before = next(
            n for n in before_tree.body
            if isinstance(n, ast.FunctionDef) and n.name == method
        )
        after = next(
            n for n in after_tree.body
            if isinstance(n, ast.FunctionDef) and n.name == method
        )
        if ast.dump(before) != ast.dump(after):
            raise ValueError('PROTECTED_LITERATURE_METHOD_CHANGED: ' + method)
    source = once(
        source,
        'from .storage import encoded',
        'from .storage import encoded\nfrom .balance_v101 import REVIEW_DEADLINE'
    )
    source = once(
        source,
        'or total>=50,literature=literature(self,user))',
        'or total>=50 or now>=REVIEW_DEADLINE,literature=literature(self,user),'
        'review_deadline=REVIEW_DEADLINE,assignment_deadline_passed=now>=REVIEW_DEADLINE)'
    )
    changed['review_v96.py'] = source

    source = original['app.js']
    replacements = (
        ('Assign from any of my areas', 'Assign across all five problems'),
        ('${p.title} · ${p.available} available',
         '${p.title} · ${p.available} hypotheses available'),
        ('The queue balances blinded settings and independent reviews.',
         'The queue balances remaining work across all five problems. Each hypothesis receives two independent reviews; active assignments reserve a reviewer slot.'),
        ('No reviews are available in your areas yet. New tasks appear after real outputs are finalized.',
         'No additional hypotheses are available to you right now. Completed reviews and active assignments fill the two reviewer slots; continue an existing assignment or check again later.'),
        ("'Your 10 reviews are submitted or assigned, or the study is complete. Continue any active reviews below.'",
         "data.assignment_deadline_passed?'The December 1 review deadline has passed. Your submitted reviews and saved drafts are retained.':'Your 10 reviews are submitted or assigned, or the study is complete. Continue any active reviews below.'"),
    )
    for before, after in replacements:
        source = once(source, before, after)
    changed['app.js'] = source

    source = original['index.html']
    replacements = (
        ('Review a hypothesis in your area of expertise.',
         'Review hypotheses across five materials-science problems.'),
        ('Only claim problems you feel able to evaluate. You can still mark a particular criterion “Cannot assess.”',
         'Record your expertise for study context. All five problems are available to every reviewer. You can mark a particular criterion “Cannot assess.”'),
        ('Choose a problem, or let the queue select one from your areas of expertise.',
         'Let the queue balance assignments across all five problems, or choose a problem. Each hypothesis needs two different reviewers.'),
        ('Assign from any of my areas', 'Assign across all five problems'),
        ('Assess the shared literature once per problem in your area of expertise.',
         'Please assess the shared literature for each of the five problems once, regardless of your selected areas of expertise.'),
        ('Assignments last 24 hours; submitted reviews are retained.',
         'Assignments remain available through December 1, 2026, at 11:59 p.m. Eastern; submitted reviews and saved drafts are retained.'),
    )
    for before, after in replacements:
        source = once(source, before, after)
    changed['index.html'] = source
    changed['balance_v101.py'] = Path(__file__).with_name('balance_v101.py').read_text()

    for name, source in changed.items():
        if name.endswith('.py'):
            compile(source, name, 'exec')
    return package, changed

def patch(root):
    package, changed = prepare(root)
    for name, source in changed.items():
        path = package / name
        path.write_text(source, encoding='utf-8')
        path.chmod(0o644)
    record = {
        'release': 'review-v101-balanced-dec01',
        'parent': 'registry.nersc.gov/m5216/domsoos/merit-gateway:review-v99-autoapprove',
        'audited_parent_source_sha256': PINS,
        'patched_source_sha256': {
            name: hashlib.sha256(text.encode()).hexdigest()
            for name, text in changed.items()
        },
        'database_migration': False,
        'new_assignment_prerequisites': False,
        'reviewers_per_hypothesis': 2,
        'personal_target': 10,
        'study_target': 50,
        'review_deadline_utc': '2026-12-02T05:00:00Z',
        'reviewer_count_limit': None,
    }
    path = package / 'release_v101.json'
    path.write_text(json.dumps(record, indent=2) + '\n')
    path.chmod(0o644)
    print('V101_SOURCE_PATCH=PASS; DATABASE_NOT_OPENED')

if __name__ == '__main__':
    patch(Path('/app'))
