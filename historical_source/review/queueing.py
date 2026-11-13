"""Atomic claims, private drafts, immutable final reviews and balanced allocation."""
import hashlib
import json
import secrets
from .storage import Store,PROBLEMS,VERSION,answers,encoded

class Reviews(Store):
    def event(self,user,claim,kind,now):
        self.db.execute('INSERT INTO events(reviewer,claim,event,at) VALUES (?,?,?,?)',(user,claim,kind,now))
    def expire(self,now):
        for claim,user in self.db.execute("SELECT id,reviewer FROM claims WHERE state='active' AND until<=?",(now,)).fetchall():
            self.db.execute("UPDATE claims SET state='expired' WHERE id=?",(claim,));self.event(user,claim,'expired',now)
    def claim_view(self,user,claim,now):
        row=self.db.execute('''SELECT c.id,i.id,i.problem,i.artifact,i.rubric,c.until,c.state,c.draft,i.output,i.display_sha
            FROM claims c JOIN items i ON i.id=c.item WHERE c.id=? AND c.reviewer=?''',(claim,user)).fetchone()
        if not row:raise PermissionError('CLAIM_NOT_AVAILABLE')
        cid,item,problem,artifact,rubric,until,state,draft,output,display=row
        if state=='active' and until<=now:state='expired'
        return dict(claim_id=cid,item_id=item,problem=problem,artifact_sha256=artifact,
            rubric_version=rubric,lease_until=until,state=state,
            draft=json.loads(draft) if draft else None,output=json.loads(output),display_sha256=display)
    def catalog(self,user,now):
        profile=self.reviewer(user)
        if not profile or not profile['approved']:raise PermissionError('REVIEWER_NOT_APPROVED')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            self.expire(now)
            active=[self.claim_view(user,c[0],now) for c in self.db.execute(
                "SELECT id FROM claims WHERE reviewer=? AND state='active' ORDER BY until",(user,)).fetchall()]
            available={p:0 for p in profile['expertise']}
            for item,problem,used,seen in self.db.execute('''SELECT i.id,i.problem,
              (SELECT COUNT(*) FROM claims c WHERE c.item=i.id AND c.state IN ('active','submitted')),
              (SELECT COUNT(*) FROM claims c WHERE c.item=i.id AND c.reviewer=? AND c.state IN ('active','submitted'))
              FROM items i''',(user,)):
                if problem in available and used<2 and not seen:available[problem]+=1
            done=self.db.execute("SELECT COUNT(*) FROM claims WHERE reviewer=? AND state='submitted'",(user,)).fetchone()[0]
            self.db.execute('COMMIT')
            return dict(problems=[dict(id=p,title=PROBLEMS[p],available=n) for p,n in available.items()],
                active=active,completed=done,total_target=50,published_outputs=self.db.execute('SELECT COUNT(*) FROM items').fetchone()[0])
        except BaseException:self.db.execute('ROLLBACK');raise
    def claim(self,user,request,problem,now):
        profile=self.reviewer(user)
        if not profile or not profile['approved']:raise PermissionError('REVIEWER_NOT_APPROVED')
        if problem is not None and problem not in profile['expertise']:raise ValueError('PROBLEM_NOT_IN_EXPERTISE')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            self.expire(now)
            old=self.db.execute('SELECT id,state FROM claims WHERE reviewer=? AND request=?',(user,request)).fetchone()
            if old:
                if old[1]!='active':raise ValueError('CLAIM_REQUEST_FINISHED')
                result=self.claim_view(user,old[0],now)
            else:
                if self.db.execute("SELECT COUNT(*) FROM claims WHERE reviewer=? AND state='active'",(user,)).fetchone()[0]>=2:
                    raise ValueError('TWO_ACTIVE_TASK_LIMIT')
                rows=self.db.execute('''SELECT i.id,i.problem,
                  (SELECT COUNT(*) FROM claims c WHERE c.item=i.id AND c.state IN ('active','submitted')) used,
                  (SELECT COUNT(*) FROM claims c JOIN items x ON x.id=c.item WHERE c.reviewer=?
                    AND c.state IN ('active','submitted') AND x.condition=i.condition) balance
                  FROM items i WHERE NOT EXISTS(SELECT 1 FROM claims c WHERE c.item=i.id AND c.reviewer=?
                    AND c.state IN ('active','submitted'))''',(user,user)).fetchall()
                rows=[r for r in rows if r[1] in profile['expertise'] and (problem is None or r[1]==problem) and r[2]<2]
                if not rows:result=None
                else:
                    rows.sort(key=lambda r:(r[3],-r[2],hashlib.sha256((user+'|'+r[0]).encode()).hexdigest()))
                    cid=secrets.token_hex(16)
                    self.db.execute('INSERT INTO claims(id,item,reviewer,request,until,state) VALUES (?,?,?,?,?,?)',
                        (cid,rows[0][0],user,request,now+86400,'active'))
                    self.event(user,cid,'claimed',now);result=self.claim_view(user,cid,now)
            self.db.execute('COMMIT');return result
        except BaseException:self.db.execute('ROLLBACK');raise
    def change(self,user,claim,kind,value,now,artifact=None,rubric=None):
        if kind not in {'draft','submit','release'}:raise ValueError('INVALID_ACTION')
        if kind!='release':answers(value,final=kind=='submit')
        raw=encoded(value);digest=hashlib.sha256(raw.encode()).hexdigest()
        self.db.execute('BEGIN IMMEDIATE')
        try:
            view=self.claim_view(user,claim,now)
            row=self.db.execute('SELECT payload_sha,submitted_at FROM claims WHERE id=?',(claim,)).fetchone()
            if kind=='submit' and (artifact!=view['artifact_sha256'] or rubric!=view['rubric_version']):
                raise ValueError('ARTIFACT_OR_RUBRIC_CHANGED')
            if view['state']=='submitted' and kind=='submit':
                if row[0]!=digest:raise ValueError('SUBMISSION_CONFLICT')
            elif view['state']!='active':raise ValueError('CLAIM_EXPIRED_OR_FINISHED')
            elif kind=='submit':
                self.db.execute("UPDATE claims SET state='submitted',payload=?,payload_sha=?,submitted_at=? WHERE id=?",(raw,digest,now,claim))
                self.event(user,claim,'submitted',now)
            elif kind=='draft':
                self.db.execute('UPDATE claims SET draft=? WHERE id=?',(raw,claim));self.event(user,claim,'draft_saved',now)
            else:
                self.db.execute("UPDATE claims SET state='released' WHERE id=?",(claim,));self.event(user,claim,'released',now)
            self.db.execute('COMMIT')
            return dict(status='saved' if kind!='release' else 'released',claim_id=claim,
                receipt_sha256=digest if kind=='submit' else None)
        except BaseException:self.db.execute('ROLLBACK');raise
