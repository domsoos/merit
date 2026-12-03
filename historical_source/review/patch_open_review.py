"""Open overlapping assignments; atomically count the first two submissions."""
import ast
import hashlib
import json
import textwrap
from pathlib import Path

PINS = {
    'queueing.py': '98b0d19627301a9a760873ccdaebf73907017bb0630e0708d197aa38a8209dc8',
    'review_v96.py': 'a5183a574a1154d0dcbae4ca008009cb675f646016db616a1e6c3bb4c6413f39',
    'app.js': 'b5ddbb6613d957c221c4957440000f0bf1b3854851e10bdcc88a2ba0e6790368',
    'ui.js': '154c627cdb3d321e1b54ef1a4858ea94d6e23d05f12e3e9c460e6d44c2b445f5',
    'index.html': '40dd8b8aab2f2d9256568179d5a106971d4afe1a5589609149424cb535d825e6',
}


def once(source, old, new):
    if source.count(old) != 1:
        raise ValueError('SOURCE_ANCHOR_DIFFERS: ' + old[:100])
    return source.replace(old, new, 1)


def prepare(root):
    package = Path(root) / 'services/review_v53'
    original = {name: (package / name).read_text() for name in PINS}
    for name, pin in PINS.items():
        if hashlib.sha256((package / name).read_bytes()).hexdigest() != pin:
            raise ValueError('SOURCE_CHANGED; NEED_CURRENT_SOURCE: ' + name)
    changed = dict(original)
    source = original['queueing.py']
    source = once(source,
        "(SELECT COUNT(*) FROM claims c WHERE c.item=i.id AND c.state IN ('active','submitted')),",
        "(SELECT COUNT(*) FROM claims c WHERE c.item=i.id AND c.state='submitted'),")
    source = once(source,
        "(SELECT COUNT(*) FROM claims c WHERE c.item=i.id AND c.state IN ('active','submitted')) used,",
        "(SELECT COUNT(*) FROM claims c WHERE c.item=i.id AND c.state='submitted') used,")
    source = once(source,
        'allowed = admissible_items(self.db, user, [item for item, _ in eligible])',
        'allowed = {item for item, _ in eligible}')
    source = once(source,
        'allowed = admissible_items(self.db, user, [r[0] for r in rows])',
        'allowed = {r[0] for r in rows}')
    source = once(source,
        "SELECT COUNT(*) FROM claims WHERE reviewer=? AND state IN ('active','submitted')",
        "SELECT COUNT(*) FROM claims WHERE reviewer=? AND state='submitted'")
    source = once(source,
        'output=json.loads(output), display_sha256=display)',
        'output=json.loads(output), display_sha256=display, '
        'item_complete=self.db.execute("SELECT COUNT(*) FROM claims WHERE item=? AND state=\'submitted\'", (item,)).fetchone()[0]>=2, '
        'personal_limit_reached=self.db.execute("SELECT COUNT(*) FROM claims WHERE reviewer=? AND state=\'submitted\'", (user,)).fetchone()[0]>=10)')
    guard = textwrap.dedent('''\
        accepted = self.db.execute("SELECT COUNT(*) FROM claims WHERE item=? AND state='submitted'", (view['item_id'],)).fetchone()[0]
        duplicate = self.db.execute("SELECT COUNT(*) FROM claims WHERE item=? AND reviewer=? AND state='submitted'", (view['item_id'], user)).fetchone()[0]
        personal = self.db.execute("SELECT COUNT(*) FROM claims WHERE reviewer=? AND state='submitted'", (user,)).fetchone()[0]
        reason = 'ITEM_REVIEW_TARGET_FILLED' if accepted >= 2 else 'ALREADY_REVIEWED_ITEM' if duplicate else 'PERSONAL_REVIEW_LIMIT' if personal >= 10 else None
        if reason:
            self.db.execute('UPDATE claims SET draft=? WHERE id=?', (raw, claim))
            self.event(user, claim, 'submission_not_counted_' + reason.lower(), now)
            self.db.execute('COMMIT')
            return dict(status='not_counted', reason=reason, claim_id=claim, draft_saved=True, receipt_sha256=None)
    ''')
    source = once(source, "            elif kind == 'submit':\n",
        "            elif kind == 'submit':\n" + textwrap.indent(guard, '                '))
    # The guard must remain under the original BEGIN IMMEDIATE, after immutable retries.
    method = next(n for cls in ast.parse(source).body if isinstance(cls, ast.ClassDef)
                  for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == 'change')
    method_source = ast.get_source_segment(source, method)
    if not (method_source.index('BEGIN IMMEDIATE') < method_source.index("view['state'] == 'submitted'") < method_source.index("reason = 'ITEM_REVIEW_TARGET_FILLED'")):
        raise ValueError('ATOMIC_SUBMISSION_ORDER_CHANGED')
    changed['queueing.py'] = source
    changed['review_v96.py'] = once(original['review_v96.py'],
        "claim_limit_reached=result['completed']+len(result['active'])>=10 or total>=50",
        "claim_limit_reached=result['completed']>=10 or total>=50")

    source = original['app.js']
    for old, new in (
        ('The queue balances remaining work across all five problems. Each hypothesis receives two independent reviews; active assignments reserve a reviewer slot.',
         'Open queue: assignments do not reserve slots. The first two valid submissions from different reviewers count for each hypothesis. Your existing assignments and drafts remain available.'),
        ('No additional hypotheses are available to you right now. Completed reviews and active assignments fill the two reviewer slots; continue an existing assignment or check again later.',
         'No additional hypotheses are available to you right now. Continue one of your existing assignments below; each hypothesis counts its first two valid submissions from different reviewers.'),
        ('Your 10 reviews are submitted or assigned, or the study is complete. Continue any active reviews below.',
         'You have submitted 10 counted reviews, or the study has reached 50. Your existing assignments and drafts remain available below.'),
        ("const b=node('button','Continue','secondary');",
         "const b=node('button',c.item_complete?'View assignment (target filled)':c.personal_limit_reached?'View assignment (personal limit)':'Continue','secondary');"),
        ("const receipt=await send(`/claims/${encodeURIComponent(claim.claim_id)}/submit`,body);current=null;",
         "const receipt=await send(`/claims/${encodeURIComponent(claim.claim_id)}/submit`,body);if(receipt.status==='not_counted'){current=null;draftDirty=false;await desk();notice(notCountedMessage(receipt.reason),true);return;}current=null;"),
    ):
        source = once(source, old, new)
    changed['app.js'] = source

    source = original['ui.js']
    source = once(source, "function busy(on){$('ratingForm').querySelectorAll('input,select,textarea,button').forEach(n=>n.disabled=on);$('back').disabled=on;}",
        "function busy(on){$('ratingForm').querySelectorAll('input,select,textarea,button').forEach(n=>n.disabled=on);$('back').disabled=on;$('submit').disabled=on||Boolean(current?.item_complete||current?.personal_limit_reached);}")
    source = once(source,
        "notice('Review independently. Other reviewers’ judgments are not shown.');",
        "$('submit').disabled=Boolean(claim.item_complete||claim.personal_limit_reached);notice(claim.item_complete?notCountedMessage('ITEM_REVIEW_TARGET_FILLED'):claim.personal_limit_reached?notCountedMessage('PERSONAL_REVIEW_LIMIT'):'Review independently. The first two valid submissions from different reviewers count; assignments do not reserve slots.');")
    source += "\nfunction notCountedMessage(reason){return reason==='PERSONAL_REVIEW_LIMIT'?'You have reached 10 counted reviews. This review was not counted; your draft is retained.':reason==='ALREADY_REVIEWED_ITEM'?'You already have a counted review for this hypothesis. This review was not counted; your draft is retained.':'Two valid independent reviews have already been submitted for this hypothesis. This review was not counted; your draft is retained.';}\n"
    changed['ui.js'] = source

    source = original['index.html']
    source = once(source,
        'Complete up to 10 hypothesis reviews, until the study reaches 50.',
        'Submit up to 10 counted hypothesis reviews. Assignments do not reserve slots: the first two valid submissions from different reviewers count for each hypothesis, until the study reaches 50.')
    source = once(source, '/review/ui.js"', '/review/ui.js?v=open-queue-1"')
    source = once(source, '/review/app.js"', '/review/app.js?v=open-queue-1"')
    changed['index.html'] = source
    for name, content in changed.items():
        if name.endswith('.py'):
            compile(content, name, 'exec')
    return package, original, changed


def patch(root):
    package, original, changed = prepare(root)
    for name, content in changed.items():
        (package/name).write_text(content)
        (package/name).chmod(0o644)
    print('OPEN_REVIEW_PATCH=PASS; NO_DATABASE_OPENED; NO_RESERVATIONS_RELEASED')
    return changed


if __name__ == '__main__':
    patch('/app')

