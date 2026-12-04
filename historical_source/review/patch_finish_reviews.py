"""Retain every completed assigned review; select the primary cohort separately."""
import ast, hashlib
from pathlib import Path

PINS = {'queueing.py': '754b93306f25a3e03e63cda8c9af22ccfff9a5d1f5b57d4c8a9481f70be00e02', 'review_v96.py': '466ab6d6781aec94b4eafaebf6622bf36e2527a38a0ebef9bfd45067f6cc7348', 'app.js': '0d82dca25f4564645f488d36fdb15ea844a037ab92f705f39ff226660f6ffeac', 'ui.js': '4ba2224d76b4b09f3a749b5dcb2c391b35f2b87db9ab2dd66acb4bf272e74e1c', 'index.html': '80a45c00424ad6815de3d45a138ef52d68e5313adaf0927e630a8b4aa93e721d'}
PRIMARY_SQL = "SELECT COALESCE(SUM(n),0) FROM (SELECT MIN(2,COUNT(DISTINCT reviewer)) n FROM claims WHERE state='submitted' GROUP BY item)"

def once(source,old,new):
    if source.count(old)!=1:raise ValueError('SOURCE_ANCHOR_CHANGED: '+old[:120])
    return source.replace(old,new,1)

def patch(root):
    package=Path(root)/'services/review_v53'
    before={name:(package/name).read_text() for name in PINS}
    for name,pin in PINS.items():
        if hashlib.sha256((package/name).read_bytes()).hexdigest()!=pin:
            raise ValueError('CURRENT_SOURCE_DIFFERS: '+name)
    after=dict(before)
    source=before['queueing.py']
    start=source.index('                accepted = self.db.execute(')
    end=source.index('                self.db.execute("UPDATE claims SET state=\'submitted\'',start)
    source=source[:start]+'''                duplicate = self.db.execute("SELECT id FROM claims WHERE item=? AND reviewer=? AND id<>? AND state IN ('active','submitted')", (view['item_id'],user,claim)).fetchone()
                if duplicate:
                    raise ValueError('DUPLICATE_REVIEW_ASSIGNMENT_RESUME_EXISTING')
'''+source[end:]
    source=once(source,"elif view['state'] != 'active':", "elif view['state'] not in ('active','expired','released'):")
    source=once(source,"SELECT id FROM claims WHERE reviewer=? AND state='active' ORDER BY until",
        "SELECT c.id FROM claims c WHERE c.reviewer=? AND (c.state='active' OR (c.state IN ('expired','released') AND NOT EXISTS(SELECT 1 FROM claims x WHERE x.reviewer=c.reviewer AND x.item=c.item AND x.id<>c.id AND x.state IN ('active','submitted')))) ORDER BY c.until")
    # Keep old expired drafts resumable; do not create another assignment for that person/item.
    source=source.replace("c.reviewer=? AND c.state IN ('active','submitted')", "c.reviewer=? AND c.state IN ('active','expired','released','submitted')")
    source=source.replace("AND c.state IN ('active','submitted'))\"", "AND c.state IN ('active','expired','released','submitted'))\"")
    after['queueing.py']=source
    source=once(before['review_v96.py'],
        'total=self.db.execute("SELECT COUNT(*) FROM claims WHERE state=\'submitted\'").fetchone()[0]',
        'total=self.db.execute('+repr(PRIMARY_SQL)+').fetchone()[0]')
    source=once(source,'study_completed=total,', 'study_completed=total,total_submissions=self.db.execute("SELECT COUNT(*) FROM claims WHERE state=\'submitted\'").fetchone()[0],')
    after['review_v96.py']=source

    source=before['ui.js']
    source=once(source,"$('submit').disabled=on||Boolean(current?.item_complete||current?.personal_limit_reached);", "$('submit').disabled=on;")
    start=source.index("$('submit').disabled=Boolean(claim.item_complete||claim.personal_limit_reached);")
    end=source.index("$('problemTitle').scrollIntoView",start)
    source=source[:start]+"$('submit').disabled=false;notice('Your assigned review can be submitted even when the study target is filled. All completed reviews are retained with their submission times.');"+source[end:]
    after['ui.js']=source

    source=before['app.js']
    source=once(source,"c.item_complete?'View assignment (target filled)':c.personal_limit_reached?'View assignment (personal limit)':'Continue'", "'Continue saved review'")
    source=source.replace('Open queue: assignments do not reserve slots. The first two valid submissions from different reviewers count for each hypothesis. Your existing assignments and drafts remain available.',
        'All completed assigned reviews are saved. The first two independent submissions per hypothesis can be selected separately for analysis. Continue your existing assignments below.')
    source=source.replace('No additional hypotheses are available to you right now. Continue one of your existing assignments below; each hypothesis counts its first two valid submissions from different reviewers.',
        'No new hypotheses are available to you right now. You can still finish and submit your existing assignments below.')
    source=source.replace('The December 4 review deadline has passed. Your submitted reviews and saved drafts are retained.',
        'New assignments have closed. Your saved reviews below can still be finished and submitted.')
    source=source.replace('You have submitted 13 counted reviews, or the study has reached 50. Your existing assignments and drafts remain available below.',
        'No new assignments are available under the current limits. You can still finish and submit your existing assignments below.')
    source=once(source,'`${data.study_completed||0} of 50 completed`',
        '`${data.study_completed||0} of 50 primary review slots completed · ${data.total_submissions??data.study_completed??0} total reviews received`')
    after['app.js']=source

    source=once(before['index.html'],
        'Assignments do not reserve slots: the first two valid submissions from different reviewers count for each hypothesis, until the study reaches 50.',
        'Every completed assigned review is saved with its submission time. The first two independent submissions per hypothesis may be selected separately for analysis.')
    source=once(source,'Assignments remain available through December 4, 2026, at 4:20 p.m. Eastern;',
        'New assignments close December 4, 2026, at 4:20 p.m. Eastern; existing assignments can still be finished afterward;')
    source=once(source,'/review/ui.js?v=extra-three-1','/review/ui.js?v=finish-all-1')
    after['index.html']=once(source,'/review/app.js?v=extra-three-1','/review/app.js?v=finish-all-1')
    for name,source in after.items():
        if name.endswith('.py'):compile(source,name,'exec')
    # Immutability, transactions, ownership and rubric/artifact checks stay present.
    for token in ('BEGIN IMMEDIATE','SUBMISSION_CONFLICT','ARTIFACT_OR_RUBRIC_CHANGED','CLAIM_NOT_AVAILABLE'):
        if token not in after['queueing.py']:raise ValueError('PROTECTED_CONTRACT_CHANGED: '+token)
    for name,source in after.items():
        (package/name).write_text(source);(package/name).chmod(0o644)
    print('FINISH_ALL_PATCH=PASS; NO_REVIEW_DATABASE_OPENED_OR_RECORDS_RELEASED')

if __name__=='__main__':patch('/app')
