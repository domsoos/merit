import concurrent.futures, importlib.util, json, sqlite3, threading, unittest
from pathlib import Path
from services.review_v53.queueing import Reviews
from services.review_v53.balance_v101 import REVIEW_DEADLINE

# Use fixture helpers only; do not inherit the superseded quota-rejection tests.
oldpath=Path('/tmp/merit-review-open-v1/test_open_review.py')
if not oldpath.exists():oldpath=Path(__file__).resolve().parents[1]/'review-cap13/test_open_review.py'
spec=importlib.util.spec_from_file_location('previous_fixture',oldpath)
previous=importlib.util.module_from_spec(spec);spec.loader.exec_module(previous)

class FinishTests(unittest.TestCase):
    fixture=previous.OpenQueueTests.fixture
    payload=previous.OpenQueueTests.payload
    submit=previous.OpenQueueTests.submit
    overlap=previous.OpenQueueTests.overlap

    def test_every_submission_retained_and_primary_coverage_still_two(self):
        _,s=self.fixture();claims=self.overlap(s)
        receipts=[self.submit(s,u,claims[u]) for u in ('0','1','2')]
        self.assertTrue(all(r['status']=='saved' and r['receipt_sha256'] for r in receipts))
        self.assertEqual(s.db.execute("SELECT COUNT(*) FROM claims WHERE state='submitted'").fetchone()[0],3)
        self.assertEqual(s.catalog('3',3)['study_completed'],2)
        self.assertEqual(s.catalog('3',3)['total_submissions'],3)
        self.assertEqual(self.submit(s,'2',claims['2']),receipts[2])
        with self.assertRaisesRegex(ValueError,'SUBMISSION_CONFLICT'):
            s.change('2',claims['2']['claim_id'],'submit',self.payload(4),3,artifact=claims['2']['artifact_sha256'],rubric=claims['2']['rubric_version'])

    def test_existing_work_submits_after_personal_limit(self):
        _,s=self.fixture();claims=[s.claim('0',str(i),None,1) for i in range(14)]
        for c in claims:self.assertTrue(self.submit(s,'0',c)['receipt_sha256'])
        self.assertEqual(s.catalog('0',3)['completed'],14)
        with self.assertRaisesRegex(ValueError,'PERSONAL_REVIEW_LIMIT'):s.claim('0','new',None,3)

    def test_expired_and_released_drafts_resume_without_rebinding(self):
        _,s=self.fixture();a=s.claim('0','a',None,1);b=s.claim('0','b',None,1)
        for c in (a,b):s.change('0',c['claim_id'],'draft',self.payload(),2)
        s.change('0',b['claim_id'],'release',{},3)
        s.expire(REVIEW_DEADLINE+1)
        before=s.db.execute('SELECT * FROM claims ORDER BY id').fetchall()
        catalog=s.catalog('0',REVIEW_DEADLINE+2)
        self.assertEqual({c['claim_id'] for c in catalog['active']},{a['claim_id'],b['claim_id']})
        self.assertEqual(before,s.db.execute('SELECT * FROM claims ORDER BY id').fetchall())
        for c in (a,b):
            self.assertEqual(s.claim_view('0',c['claim_id'],REVIEW_DEADLINE+2)['draft'],self.payload())
            s.change('0',c['claim_id'],'draft',self.payload(4),REVIEW_DEADLINE+2)
            receipt=s.change('0',c['claim_id'],'submit',self.payload(4),REVIEW_DEADLINE+3,artifact=c['artifact_sha256'],rubric=c['rubric_version'])
            self.assertTrue(receipt['receipt_sha256'])
        with self.assertRaisesRegex(ValueError,'DEADLINE_PASSED'):s.claim('1','new',None,REVIEW_DEADLINE+3)

    def test_concurrent_finishers_all_receive_receipts(self):
        path,s=self.fixture();claims=self.overlap(s);self.submit(s,'0',claims['0'])
        barrier=threading.Barrier(2)
        def finish(user):
            local=Reviews(path)
            try:barrier.wait(timeout=10);return self.submit(local,user,claims[user])
            finally:local.close()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            out=[f.result(timeout=20) for f in [pool.submit(finish,u) for u in ('1','2')]]
        self.assertTrue(all(r['receipt_sha256'] for r in out))
        self.assertEqual(s.db.execute("SELECT COUNT(*) FROM claims WHERE state='submitted'").fetchone()[0],3)
        self.assertEqual(s.db.execute("SELECT COUNT(*) FROM claims WHERE state='released'").fetchone()[0],0)

    def test_other_owners_and_invalid_scores_still_rejected(self):
        _,s=self.fixture();c=s.claim('0','one',None,1)
        with self.assertRaises(PermissionError):self.submit(s,'1',c)
        with self.assertRaises(ValueError):s.change('0',c['claim_id'],'submit',self.payload(9),2,artifact=c['artifact_sha256'],rubric=c['rubric_version'])
        self.assertEqual(s.db.execute("SELECT COUNT(*) FROM claims WHERE state='submitted'").fetchone()[0],0)

    def test_primary_selection_uses_timestamps_then_stable_ids(self):
        from select_primary_reviews import select
        _,s=self.fixture();claims=self.overlap(s)
        for u in ('0','1','2'):self.submit(s,u,claims[u])
        chosen=select(s.db)
        expected=sorted(c['claim_id'] for c in claims.values())[:2]
        self.assertEqual(sorted(r[0] for r in chosen),expected)
        s.db.execute('UPDATE claims SET submitted_at=1 WHERE id=?',(claims['2']['claim_id'],))
        self.assertEqual(select(s.db)[0][0],claims['2']['claim_id'])
        self.assertEqual(s.db.execute("SELECT COUNT(*) FROM claims WHERE state='submitted'").fetchone()[0],3)

    def test_many_extras_do_not_close_new_assignments_early(self):
        _,s=self.fixture();problem=next(iter(previous.PROBLEMS))
        # Existing overlapping assignments must be acquired before the target fills.
        pending=[(u,s.claim(u,str(i),problem,1)) for u in map(str,range(8)) for i in range(5)]
        for u,c in pending:self.submit(s,u,c)
        cat=s.catalog('0',3)
        self.assertEqual(cat['total_submissions'],40)
        self.assertEqual(cat['study_completed'],10)
        self.assertFalse(cat['claim_limit_reached'])
        self.assertIsNotNone(s.claim('0','other-problem',None,3))

if __name__=='__main__':unittest.main(verbosity=2)
