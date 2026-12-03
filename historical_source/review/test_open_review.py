"""Run against the actual image code with disposable SQLite databases only."""
import concurrent.futures
import hashlib
import hmac
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from services.review_v53 import rubrics
from services.review_v53.balance_v101 import REVIEW_DEADLINE
from services.review_v53.queueing import Reviews
from services.review_v53.storage import PROBLEMS, encoded


class OpenQueueTests(unittest.TestCase):
    def fixture(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'study.sqlite'
        store = Reviews(path)
        self.addCleanup(store.close)
        store.db.executescript('''
          CREATE TABLE IF NOT EXISTS literature_packets(problem TEXT PRIMARY KEY,packet TEXT NOT NULL,sha TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS literature_reviews(reviewer TEXT NOT NULL REFERENCES reviewers(id),
            problem TEXT NOT NULL REFERENCES literature_packets(problem),packet_sha TEXT NOT NULL,
            payload TEXT NOT NULL,payload_sha TEXT NOT NULL,at REAL NOT NULL,PRIMARY KEY(reviewer,problem));
        ''')
        for problem in PROBLEMS:
            store.db.execute('INSERT INTO cases VALUES (?,?)', (problem, 'fixture'))
            output = {'research_question': problem, 'hypothesis': 'Fixture hypothesis',
                      'sources': [{'title': 'Fixture paper', 'excerpt': 'Fixture evidence'}]}
            packet = encoded({'question': problem, 'sources': output['sources']})
            store.db.execute('INSERT INTO literature_packets VALUES (?,?,?)',
                             (problem, packet, hashlib.sha256(packet.encode()).hexdigest()))
            for condition in range(5):
                store.db.execute('INSERT INTO items VALUES (?,?,?,?,?,?,?)', (
                    problem + str(condition), problem, 'C' + str(condition), 'a'*64,
                    'b'*64, encoded(output), rubrics.VERSION))
        for user in range(8):
            store.enroll(str(user), 'naacl-demo-v1', [list(PROBLEMS)[user % 5]], True, 1)
        return path, store

    def payload(self, score=3):
        return dict(ratings=dict.fromkeys(rubrics.METRICS, score), cannot_assess={}, comment='Fixture assessment')

    def submit(self, store, user, claim):
        return store.change(user, claim['claim_id'], 'submit', self.payload(), 2,
                            artifact=claim['artifact_sha256'], rubric=claim['rubric_version'])

    def overlap(self, store):
        problem = next(iter(PROBLEMS))
        claims = {str(u): [store.claim(str(u), 'request-'+str(i), problem, 1) for i in range(5)] for u in range(3)}
        item = claims['0'][0]['item_id']
        return {u: next(c for c in group if c['item_id'] == item) for u, group in claims.items()}

    def test_active_reservations_do_not_block_others_and_rows_are_preserved(self):
        _, store = self.fixture()
        problem = next(iter(PROBLEMS))
        for user in ('0', '1'):
            for i in range(5):
                claim = store.claim(user, str(i), problem, 1)
                store.change(user, claim['claim_id'], 'draft', self.payload(), 1)
        before = store.db.execute('SELECT * FROM claims ORDER BY id').fetchall()
        catalog = store.catalog('2', 2)
        self.assertEqual(sum(p['available'] for p in catalog['problems']), 25)
        self.assertEqual(before, store.db.execute('SELECT * FROM claims ORDER BY id').fetchall())
        third = store.claim('2', 'overlap', problem, 2)
        self.assertIsNotNone(third)
        for original in before:
            self.assertEqual(original, store.db.execute('SELECT * FROM claims WHERE id=?', (original[0],)).fetchone())

    def test_first_two_count_and_late_submission_saves_draft_without_releasing(self):
        _, store = self.fixture()
        claims = self.overlap(store)
        accepted = [self.submit(store, u, claims[u]) for u in ('0', '1')]
        self.assertTrue(all(r['receipt_sha256'] for r in accepted))
        final_rows = store.db.execute("SELECT * FROM claims WHERE state='submitted' ORDER BY id").fetchall()
        late = self.submit(store, '2', claims['2'])
        self.assertEqual(late['status'], 'not_counted')
        self.assertEqual(late['reason'], 'ITEM_REVIEW_TARGET_FILLED')
        view = store.claim_view('2', claims['2']['claim_id'], 3)
        self.assertEqual(view['state'], 'active')
        self.assertEqual(view['draft'], self.payload())
        self.assertTrue(view['item_complete'])
        self.assertEqual(final_rows, store.db.execute("SELECT * FROM claims WHERE state='submitted' ORDER BY id").fetchall())
        self.assertEqual(self.submit(store, '0', claims['0']), accepted[0])
        with self.assertRaisesRegex(ValueError, 'SUBMISSION_CONFLICT'):
            store.change('0', claims['0']['claim_id'], 'submit', self.payload(4), 3,
                         artifact=claims['0']['artifact_sha256'], rubric=claims['0']['rubric_version'])

    def test_concurrent_final_slot_has_one_winner(self):
        path, store = self.fixture()
        claims = self.overlap(store)
        self.submit(store, '0', claims['0'])
        barrier = threading.Barrier(2)
        def finish(user):
            local = Reviews(path)
            try:
                barrier.wait(timeout=10)
                return self.submit(local, user, claims[user])
            finally:
                local.close()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(finish, u) for u in ('1', '2')]
            results = [f.result(timeout=20) for f in futures]
        self.assertEqual(sum(r['status'] == 'not_counted' for r in results), 1)
        self.assertEqual(store.db.execute("SELECT COUNT(*),COUNT(DISTINCT reviewer) FROM claims WHERE state='submitted'").fetchone(), (2,2))
        self.assertEqual(store.db.execute("SELECT COUNT(*) FROM claims WHERE state='released'").fetchone()[0], 0)

    def test_personal_cap_is_thirteen_accepted_reviews_even_under_concurrent_submissions(self):
        path, store = self.fixture()
        for i in range(12):
            self.submit(store, '0', store.claim('0', 'done-'+str(i), None, 1))
        claims = [store.claim('0', 'pending-'+str(i), None, 1) for i in range(2)]
        barrier = threading.Barrier(2)
        def finish(claim):
            local = Reviews(path)
            try:
                barrier.wait(timeout=10)
                return self.submit(local, '0', claim)
            finally:
                local.close()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = [f.result(timeout=20) for f in [pool.submit(finish,c) for c in claims]]
        late = [r for r in results if r['status']=='not_counted']
        self.assertEqual(len(late), 1)
        self.assertEqual(late[0]['reason'], 'PERSONAL_REVIEW_LIMIT')
        self.assertEqual(store.db.execute("SELECT COUNT(*) FROM claims WHERE reviewer='0' AND state='submitted'").fetchone()[0], 13)
        self.assertTrue(store.catalog('0', 3)['claim_limit_reached'])
        self.assertEqual(store.claim_view('0',late[0]['claim_id'],3)['draft'],self.payload())
        with self.assertRaisesRegex(ValueError, 'PERSONAL_REVIEW_LIMIT'):
            store.claim('0', 'eleven', None, 3)

    def test_existing_assignments_do_not_use_up_personal_submission_cap(self):
        _, store = self.fixture()
        claims = [store.claim('0',str(i),None,1) for i in range(12)]
        self.assertEqual(len({c['item_id'] for c in claims}),12)
        self.assertFalse(store.catalog('0',2)['claim_limit_reached'])
        self.assertEqual(store.claim('0','11',None,2)['claim_id'],claims[-1]['claim_id'])
        with self.assertRaises(PermissionError):
            store.claim_view('1',claims[0]['claim_id'],2)

    def test_seven_reviewers_complete_fifty_distinct_ratings(self):
        _, store = self.fixture()
        for round_number in range(10):
            for user in map(str,range(7)):
                if store.catalog(user,2)['claim_limit_reached']:
                    continue
                claim=store.claim(user,'round-'+str(round_number),None,2)
                if claim:
                    self.assertNotEqual(self.submit(store,user,claim)['status'],'not_counted')
        self.assertEqual(store.db.execute("SELECT COUNT(*) FROM claims WHERE state='submitted'").fetchone()[0],50)
        self.assertEqual(store.db.execute("SELECT COUNT(*),COUNT(DISTINCT reviewer) FROM claims WHERE state='submitted' GROUP BY item").fetchall(),[(2,2)]*25)

    def test_deadline_approval_and_literature_access_are_preserved(self):
        _, store = self.fixture()
        self.assertEqual(REVIEW_DEADLINE,1796419200)
        self.assertEqual(len(store.literature('0')),5)
        claim=store.claim('0','draft',None,1)
        store.change('0',claim['claim_id'],'draft',self.payload(),2)
        before=store.db.execute('SELECT * FROM claims ORDER BY id').fetchall()
        self.assertEqual(store.claim_view('0',claim['claim_id'],3)['draft'],self.payload())
        self.assertEqual(before,store.db.execute('SELECT * FROM claims ORDER BY id').fetchall())
        store.db.execute("UPDATE reviewers SET approved=0 WHERE id='1'")
        with self.assertRaises(PermissionError):store.claim('1','unapproved',None,2)
        self.assertTrue(store.catalog('0',REVIEW_DEADLINE)['assignment_deadline_passed'])
        with self.assertRaisesRegex(ValueError,'DEADLINE_PASSED'):
            store.claim('0','past-deadline',None,REVIEW_DEADLINE)

    def test_http_auth_csrf_and_not_counted_response(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from services.review_v53.api import make_api
        path,store=self.fixture()
        key=b'x'*32
        identity=dict(authenticated=True,issuer='fixture',subject='0',csrf='fixture-csrf')
        users={s:hmac.new(key,('review:fixture\0'+s).encode(),hashlib.sha256).hexdigest() for s in ('0','1','2')}
        for user in users.values():store.enroll(user,'naacl-demo-v1',[next(iter(PROBLEMS))],True,1)
        app=FastAPI();app.include_router(make_api(database=path,session_provider=lambda request:identity,pseudonym_key=key))
        client=TestClient(app)
        headers={'X-MERIT-CSRF':'fixture-csrf','Origin':'https://merit-api.lbl.gov'}
        problem=next(iter(PROBLEMS));groups={}
        for subject in users:
            identity['subject']=subject
            groups[subject]=[]
            for i in range(5):
                body=dict(request_id='http-'+str(i),problem_id=problem)
                if subject=='0' and i==0:
                    self.assertEqual(client.post('/api/review/v2/claim',json=body).status_code,403)
                response=client.post('/api/review/v2/claim',json=body,headers=headers)
                self.assertEqual(response.status_code,200,response.text)
                groups[subject].append(response.json())
        item=groups['0'][0]['item_id']
        for subject in users:
            identity['subject']=subject
            claim=next(c for c in groups[subject] if c['item_id']==item)
            body=dict(self.payload(),artifact_sha256=claim['artifact_sha256'],rubric_version=claim['rubric_version'])
            response=client.post('/api/review/v2/claims/'+claim['claim_id']+'/submit',json=body,headers=headers)
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(response.json()['status']=='not_counted',subject=='2')
        identity['authenticated']=False
        self.assertEqual(client.get('/api/review/v2/catalog').status_code,401)


if __name__ == '__main__':
    unittest.main(verbosity=2)
