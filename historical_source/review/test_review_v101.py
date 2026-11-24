"""All test data lives in disposable temporary databases."""
import concurrent.futures
import hashlib
import hmac
import random
import tempfile
import threading
import unittest
from pathlib import Path

from services.review_v53 import rubrics
from services.review_v53.balance_v101 import REVIEW_DEADLINE
from services.review_v53.queueing import Reviews
from services.review_v53.storage import PROBLEMS, encoded

class ReviewPolicyTests(unittest.TestCase):
    def fixture(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / 'study.sqlite'
        store = Reviews(path)
        self.addCleanup(store.close)
        store.db.executescript('''
          CREATE TABLE literature_packets(
            problem TEXT PRIMARY KEY,packet TEXT NOT NULL,sha TEXT NOT NULL);
          CREATE TABLE literature_reviews(
            reviewer TEXT NOT NULL REFERENCES reviewers(id),
            problem TEXT NOT NULL REFERENCES literature_packets(problem),
            packet_sha TEXT NOT NULL,payload TEXT NOT NULL,
            payload_sha TEXT NOT NULL,at REAL NOT NULL,
            PRIMARY KEY(reviewer,problem));
        ''')
        for problem in PROBLEMS:
            store.db.execute('INSERT INTO cases VALUES (?,?)', (problem, 'fixture'))
            output = {
                'research_question': problem,
                'hypothesis': 'Fixture hypothesis',
                'sources': [{'title': 'Fixture paper', 'excerpt': 'Fixture evidence'}]
            }
            packet = encoded({'question': problem, 'sources': output['sources']})
            pin = hashlib.sha256(packet.encode()).hexdigest()
            store.db.execute(
                'INSERT INTO literature_packets VALUES (?,?,?)',
                (problem, packet, pin)
            )
            for condition in range(5):
                store.db.execute('INSERT INTO items VALUES (?,?,?,?,?,?,?)', (
                    problem + str(condition), problem, 'C' + str(condition),
                    'a'*64, 'b'*64, encoded(output), rubrics.VERSION
                ))
        for user in range(8):
            store.enroll(
                str(user), 'naacl-demo-v1',
                [list(PROBLEMS)[user % 5]], True, 1
            )
        return path, store

    def payload(self, score=3):
        return {
            'ratings': dict.fromkeys(rubrics.METRICS, score),
            'cannot_assess': {}, 'comment': 'Fixture draft and final'
        }

    def submit(self, store, user, claim):
        return store.change(
            user, claim['claim_id'], 'submit', self.payload(), 2,
            artifact=claim['artifact_sha256'], rubric=claim['rubric_version']
        )

    def test_all_five_available_with_one_expertise_and_no_new_prerequisite(self):
        _, store = self.fixture()
        data = store.catalog('0', 1)
        self.assertEqual(len(store.reviewer('0')['expertise']), 1)
        self.assertEqual({p['id'] for p in data['problems']}, set(PROBLEMS))
        self.assertEqual([p['available'] for p in data['problems']], [5]*5)
        self.assertEqual(data['study_completed'], 0)
        self.assertFalse(data['claim_limit_reached'])
        claim = store.claim('0', 'outside-expertise', list(PROBLEMS)[1], 1)
        self.assertEqual(claim['problem'], list(PROBLEMS)[1])
        self.assertFalse(any(p['submitted'] for p in store.literature('0')))

    def test_auto_queue_balances_all_five_and_preserves_personal_cap(self):
        _, store = self.fixture()
        claims = [store.claim('0', str(i), None, 1) for i in range(10)]
        self.assertEqual(
            {p: sum(c['problem'] == p for c in claims) for p in PROBLEMS},
            dict.fromkeys(PROBLEMS, 2)
        )
        self.assertEqual(len({c['item_id'] for c in claims}), 10)
        self.assertEqual(
            store.claim('0', '9', None, 1)['claim_id'], claims[-1]['claim_id']
        )
        with self.assertRaisesRegex(ValueError, 'PERSONAL_REVIEW_LIMIT'):
            store.claim('0', 'eleven', None, 1)
        self.assertTrue(store.catalog('0', 1)['claim_limit_reached'])

    def test_global_load_is_prioritized_for_next_reviewer(self):
        _, store = self.fixture()
        problem = next(iter(PROBLEMS))
        for i in range(5):
            store.claim('0', 'manual-' + str(i), problem, 1)
        self.assertNotEqual(
            store.claim('1', 'auto', None, 1)['problem'], problem
        )

    def test_small_roster_can_still_make_progress(self):
        _, store = self.fixture()
        store.db.execute("UPDATE reviewers SET approved=0 WHERE id!='0'")
        data = store.catalog('0', 1)
        self.assertEqual(sum(p['available'] for p in data['problems']), 25)
        self.assertIsNotNone(store.claim('0', 'small-roster', None, 1))

    def test_unapproved_reviewer_and_invalid_problem_stay_rejected(self):
        _, store = self.fixture()
        store.db.execute("UPDATE reviewers SET approved=0 WHERE id='0'")
        for operation in (
            lambda: store.catalog('0', 1),
            lambda: store.claim('0', 'not-approved', None, 1),
            lambda: store.literature('0')
        ):
            with self.assertRaises(PermissionError):
                operation()
        with self.assertRaisesRegex(ValueError, 'UNKNOWN_PROBLEM'):
            store.claim('1', 'unknown', 'unknown-problem', 1)

    def test_two_distinct_reviewers_per_item_and_fifty_total(self):
        _, store = self.fixture()
        for user in range(5):
            for i in range(10):
                claim = store.claim(str(user), str(i), None, 1)
                if claim is None:
                    break
                self.submit(store, str(user), claim)
        self.assertEqual(store.db.execute(
            "SELECT COUNT(*) FROM claims WHERE state='submitted'"
        ).fetchone()[0], 50)
        counts = store.db.execute("""
            SELECT COUNT(*),COUNT(DISTINCT reviewer)
            FROM claims WHERE state='submitted' GROUP BY item
        """).fetchall()
        self.assertEqual(counts, [(2, 2)]*25)
        self.assertIsNone(store.claim('7', 'no-third-reviewer', None, 1))
        self.assertEqual(
            sum(p['available'] for p in store.catalog('7', 1)['problems']), 0
        )

    def test_interleaved_five_reviewer_schedules(self):
        for seed in range(12):
            _, store = self.fixture()
            store.db.execute(
                "UPDATE reviewers SET approved=0 WHERE id IN ('5','6','7')"
            )
            randomizer = random.Random(seed)
            done = dict.fromkeys(map(str, range(5)), 0)
            available = list(done)
            while available:
                user = randomizer.choice(available)
                claim = store.claim(user, str(done[user]), None, 1)
                if claim is None:
                    available.remove(user)
                    continue
                self.submit(store, user, claim)
                done[user] += 1
                if done[user] == 10:
                    available.remove(user)
            self.assertEqual(sum(done.values()), 50, (seed, done))

    def test_completed_and_reserved_slots_both_exclude_third_reviewer(self):
        _, store = self.fixture()
        problem = next(iter(PROBLEMS))
        first = [store.claim('0', str(i), problem, 1) for i in range(5)]
        second = [store.claim('1', str(i), problem, 1) for i in range(5)]
        self.assertIsNone(store.claim('2', 'reserved', problem, 1))
        for claim in first:
            self.submit(store, '0', claim)
        for claim in second:
            self.submit(store, '1', claim)
        self.assertIsNone(store.claim('2', 'completed', problem, 1))
        self.assertEqual(next(
            p['available'] for p in store.catalog('2', 1)['problems']
            if p['id'] == problem
        ), 0)

    def test_existing_active_released_and_submitted_drafts_are_unchanged(self):
        _, store = self.fixture()
        active = store.claim('0', 'active', None, 1)
        released = store.claim('0', 'released', None, 1)
        final = store.claim('1', 'final', None, 1)
        for user, claim in [('0', active), ('0', released), ('1', final)]:
            store.change(user, claim['claim_id'], 'draft', self.payload(), 1)
        store.change('0', released['claim_id'], 'release', {}, 1)
        self.submit(store, '1', final)
        before = store.db.execute('SELECT * FROM claims ORDER BY id').fetchall()
        schema = store.db.execute(
            "SELECT name,sql FROM sqlite_master ORDER BY name"
        ).fetchall()
        store.catalog('0', 2)
        store.literature('0')
        self.assertEqual(
            before, store.db.execute('SELECT * FROM claims ORDER BY id').fetchall()
        )
        self.assertEqual(schema, store.db.execute(
            "SELECT name,sql FROM sqlite_master ORDER BY name"
        ).fetchall())
        self.assertEqual(
            store.claim_view('0', active['claim_id'], 2)['draft'], self.payload()
        )
        self.assertEqual(
            store.claim_view('0', released['claim_id'], 2)['draft'], self.payload()
        )
        self.assertEqual(
            store.claim_view('0', released['claim_id'], 2)['state'], 'released'
        )
        with self.assertRaises(PermissionError):
            store.claim_view('2', active['claim_id'], 2)
        store.change('0', active['claim_id'], 'draft', self.payload(4), 3)
        self.submit(store, '0', active)

    def test_final_submission_idempotency_and_immutability(self):
        _, store = self.fixture()
        claim = store.claim('0', 'final', None, 1)
        receipt = self.submit(store, '0', claim)
        self.assertEqual(receipt, self.submit(store, '0', claim))
        with self.assertRaisesRegex(ValueError, 'SUBMISSION_CONFLICT'):
            store.change(
                '0', claim['claim_id'], 'submit', self.payload(4), 3,
                artifact=claim['artifact_sha256'], rubric=claim['rubric_version']
            )

    def test_all_five_literature_packets_once_regardless_of_expertise(self):
        _, store = self.fixture()
        packets = store.literature('0')
        self.assertEqual({p['problem'] for p in packets}, set(PROBLEMS))
        for packet in packets:
            value = {
                'packet_sha256': packet['packet_sha256'],
                'score': 4, 'reason': '', 'comment': ''
            }
            receipt = store.submit_literature('0', packet['problem'], value, 1)
            self.assertEqual(receipt, store.submit_literature(
                '0', packet['problem'], value, 2
            ))
            with self.assertRaisesRegex(ValueError, 'CONFLICT'):
                store.submit_literature(
                    '0', packet['problem'], dict(value, score=2), 3
                )
        self.assertEqual(sum(bool(p['submitted']) for p in store.literature('0')), 5)
        self.assertEqual(store.catalog('0', 3)['completed'], 0)
        self.assertEqual(store.db.execute(
            'SELECT COUNT(*) FROM literature_reviews'
        ).fetchone()[0], 5)

    def test_concurrent_claims_cannot_take_same_final_slot(self):
        path, store = self.fixture()
        problem = next(iter(PROBLEMS))
        for i in range(5):
            store.claim('0', str(i), problem, 1)
        second = [store.claim('1', str(i), problem, 1) for i in range(5)]
        store.change('1', second[-1]['claim_id'], 'release', {}, 1)
        barrier = threading.Barrier(2)

        def take(user):
            local = Reviews(path)
            try:
                barrier.wait(timeout=10)
                return local.claim(user, 'race', problem, 1)
            finally:
                local.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(take, '2'), pool.submit(take, '3')]
            results = [future.result(timeout=20) for future in futures]
        self.assertEqual(sum(c is not None for c in results), 1)
        self.assertEqual(store.db.execute("""
            SELECT MAX(n) FROM (
                SELECT COUNT(*) n FROM claims
                WHERE state IN ('active','submitted') GROUP BY item
            )
        """).fetchone()[0], 2)

    def test_http_auth_csrf_and_cross_expertise_assignment(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from services.review_v53.api import make_api

        path, store = self.fixture()
        key = b'x'*32
        identity = {
            'authenticated': True, 'issuer': 'fixture',
            'subject': 'fixture', 'csrf': 'fixture-csrf'
        }
        user = hmac.new(
            key, b'review:fixture\0fixture', hashlib.sha256
        ).hexdigest()
        store.enroll(
            user, 'naacl-demo-v1', [next(iter(PROBLEMS))], True, 1
        )
        app = FastAPI()
        app.include_router(make_api(
            database=path, session_provider=lambda request: identity,
            pseudonym_key=key
        ))
        client = TestClient(app)
        headers = {
            'X-MERIT-CSRF': 'fixture-csrf',
            'Origin': 'https://merit-api.lbl.gov'
        }
        body = {'request_id': 'http', 'problem_id': list(PROBLEMS)[1]}
        self.assertEqual(
            client.post('/api/review/v2/claim', json=body).status_code, 403
        )
        self.assertEqual(client.post(
            '/api/review/v2/claim', json=body,
            headers=dict(headers, Origin='https://evil.invalid')
        ).status_code, 403)
        response = client.post(
            '/api/review/v2/claim', json=body, headers=headers
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['problem'], list(PROBLEMS)[1])
        self.assertEqual(response.json()['rubric_version'], rubrics.VERSION)
        packets = client.get('/api/review/v2/literature').json()
        self.assertEqual(len(packets), 5)
        packet = next(
            p for p in packets if p['problem'] == list(PROBLEMS)[1]
        )
        url = '/api/review/v2/literature/' + packet['problem']
        value = {
            'packet_sha256': packet['packet_sha256'],
            'score': 4, 'reason': '', 'comment': ''
        }
        self.assertEqual(client.post(url, json=value).status_code, 403)
        self.assertEqual(
            client.post(url, json=value, headers=headers).status_code, 200
        )
        identity['authenticated'] = False
        self.assertEqual(
            client.get('/api/review/v2/literature').status_code, 401
        )

    def test_seven_and_eight_reviewers_collectively_complete_fifty(self):
        for people in (7, 8):
            _, store = self.fixture()
            store.db.execute(
                'UPDATE reviewers SET approved=0 WHERE CAST(id AS INTEGER)>=?',
                (people,)
            )
            done = dict.fromkeys(map(str, range(people)), 0)
            for round_number in range(10):
                for user in done:
                    if done[user] >= 10:
                        continue
                    claim = store.claim(user, str(round_number), None, 1)
                    if claim is not None:
                        self.submit(store, user, claim)
                        done[user] += 1
            self.assertEqual(sum(done.values()), 50, done)
            self.assertTrue(all(count > 0 for count in done.values()), done)
            self.assertTrue(all(count < 10 for count in done.values()), done)
            self.assertTrue(store.catalog('0', 2)['claim_limit_reached'])
            self.assertEqual(store.catalog('0', 2)['study_completed'], 50)
            counts = store.db.execute("""
                SELECT COUNT(*),COUNT(DISTINCT reviewer)
                FROM claims WHERE state='submitted' GROUP BY item
            """).fetchall()
            self.assertEqual(counts, [(2, 2)]*25)

    def test_new_assignments_have_december_first_eastern_deadline(self):
        _, store = self.fixture()
        now = REVIEW_DEADLINE - 7*86400
        claim = store.claim('0', 'deadline', None, now)
        self.assertEqual(claim['lease_until'], REVIEW_DEADLINE)
        self.assertEqual(claim['state'], 'active')
        self.assertEqual(store.claim_view(
            '0', claim['claim_id'], REVIEW_DEADLINE-1
        )['state'], 'active')
        self.assertEqual(store.claim_view(
            '0', claim['claim_id'], REVIEW_DEADLINE
        )['state'], 'expired')
        data = store.catalog('1', REVIEW_DEADLINE)
        self.assertTrue(data['assignment_deadline_passed'])
        self.assertTrue(data['claim_limit_reached'])
        self.assertEqual(sum(p['available'] for p in data['problems']), 0)
        with self.assertRaisesRegex(ValueError, 'DEADLINE_PASSED'):
            store.claim('1', 'after-deadline', None, REVIEW_DEADLINE)

    def test_existing_short_lease_draft_survives_without_row_rewrite(self):
        _, store = self.fixture()
        claim = store.claim('0', 'old-short-lease', None, 1)
        store.change('0', claim['claim_id'], 'draft', self.payload(), 2)
        store.db.execute(
            'UPDATE claims SET until=? WHERE id=?', (86401, claim['claim_id'])
        )
        before = store.db.execute(
            'SELECT * FROM claims WHERE id=?', (claim['claim_id'],)
        ).fetchone()
        data = store.catalog('0', REVIEW_DEADLINE-1)
        self.assertEqual(len(data['active']), 1)
        self.assertEqual(data['active'][0]['draft'], self.payload())
        self.assertEqual(data['active'][0]['lease_until'], REVIEW_DEADLINE)
        self.assertEqual(before, store.db.execute(
            'SELECT * FROM claims WHERE id=?', (claim['claim_id'],)
        ).fetchone())
        store.change(
            '0', claim['claim_id'], 'submit', self.payload(), REVIEW_DEADLINE-1,
            artifact=claim['artifact_sha256'], rubric=claim['rubric_version']
        )
        self.assertEqual(store.claim_view(
            '0', claim['claim_id'], REVIEW_DEADLINE+1
        )['state'], 'submitted')

if __name__ == '__main__':
    unittest.main(verbosity=2)
