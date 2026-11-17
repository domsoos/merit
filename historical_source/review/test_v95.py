import hashlib,json,os,secrets,tempfile,time,unittest
from pathlib import Path
from services.review_v53 import rubrics
from services.review_v53.queueing import Reviews
from services.review_v53.storage import encoded,answers
from services.review_v53.migrate_rubric_v95 import migrate
from services.review_v53.agreement_v95 import ordinal_alpha,report

class RubricMigrationTests(unittest.TestCase):
    def payload(self,version='naacl-demo-v3',score=3):
        metrics=(
            rubrics.METRICS if version==rubrics.VERSION
            else rubrics.old.METRICS
        )
        return dict(
            ratings=dict.fromkeys(metrics,score),
            cannot_assess={},comment='fixture review'
        )

    def fixture(self):
        temporary=tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        database=Path(temporary.name)/'study.sqlite'
        store=Reviews(database)
        self.addCleanup(store.close)
        for user in ('a'*64,'b'*64):
            store.db.execute(
                'INSERT INTO reviewers VALUES (?,?,?,?,?)',
                (user,'naacl-demo-v1',json.dumps(['q1_nte']),1,time.time())
            )
        store.db.execute(
            'INSERT INTO cases VALUES (?,?)',('q1_nte','fixture')
        )
        store.db.execute(
            'INSERT INTO items VALUES (?,?,?,?,?,?,?)',
            (
                'c'*32,'q1_nte','C0','d'*64,'e'*64,
                json.dumps(dict(
                    research_question='fixture question',
                    hypothesis='fixture hypothesis',sources=[]
                )),
                'naacl-demo-v2'
            )
        )
        claim=store.claim(
            'a'*64,secrets.token_hex(16),'q1_nte',time.time()
        )
        return database,store,claim

    def test_new_and_historical_payloads(self):
        rubrics.validate(
            'naacl-demo-v2',self.payload('naacl-demo-v2'),
            answers,final=True
        )
        rubrics.validate(
            'naacl-demo-v3',self.payload(),answers,final=True
        )
        with self.assertRaises(ValueError):
            rubrics.validate(
                'naacl-demo-v3',self.payload('naacl-demo-v2'),
                answers,final=True
            )
        value=self.payload()
        value['ratings']['novelty']=None
        with self.assertRaises(ValueError):
            rubrics.validate('naacl-demo-v3',value,answers,final=True)
        value['cannot_assess']['novelty']='Outside my expertise'
        rubrics.validate('naacl-demo-v3',value,answers,final=True)

    def test_migrate_preserves_draft_and_scientific_artifact(self):
        database,store,claim=self.fixture()
        old=self.payload('naacl-demo-v2')
        store.change(
            'a'*64,claim['claim_id'],'draft',old,time.time()
        )
        before=store.db.execute(
            'SELECT artifact,display_sha,output FROM items'
        ).fetchall()
        result=migrate(database,expected_items=1)
        self.assertEqual(result['released_claims'],1)
        self.assertTrue(Path(result['backup']).is_file())
        historical=store.claim_view(
            'a'*64,claim['claim_id'],time.time()
        )
        self.assertEqual(historical['state'],'released')
        self.assertEqual(historical['rubric_version'],'naacl-demo-v2')
        self.assertEqual(historical['draft'],old)
        self.assertEqual(before,store.db.execute(
            'SELECT artifact,display_sha,output FROM items'
        ).fetchall())
        new=store.claim(
            'a'*64,secrets.token_hex(16),'q1_nte',time.time()
        )
        self.assertEqual(new['rubric_version'],'naacl-demo-v3')
        self.assertIsNone(new['draft'])
        self.assertEqual(store.db.execute(
            'SELECT rubric_snapshot FROM claims WHERE id=?',
            (new['claim_id'],)
        ).fetchone()[0],'naacl-demo-v3')
        value=self.payload()
        first=store.change(
            'a'*64,new['claim_id'],'submit',value,time.time(),
            artifact=new['artifact_sha256'],rubric=new['rubric_version']
        )
        again=store.change(
            'a'*64,new['claim_id'],'submit',value,time.time(),
            artifact=new['artifact_sha256'],rubric=new['rubric_version']
        )
        self.assertEqual(first,again)
        self.assertEqual(
            migrate(database,expected_items=1)['state'],'ALREADY_V3'
        )
        stats=report(database)
        self.assertEqual(stats['submitted_reviews'],1)
        self.assertIsNone(stats['criteria']['novelty']['alpha'])

    def test_submitted_v2_is_never_rewritten(self):
        database,store,claim=self.fixture()
        store.change(
            'a'*64,claim['claim_id'],'submit',
            self.payload('naacl-demo-v2'),time.time(),
            artifact=claim['artifact_sha256'],
            rubric=claim['rubric_version']
        )
        before=database.read_bytes()
        with self.assertRaisesRegex(
            ValueError,'SUBMITTED_REVIEWS_PRESENT'
        ):
            migrate(database,expected_items=1)
        self.assertEqual(before,database.read_bytes())

    def test_actual_api_accepts_novelty_submission(self):
        if os.environ.get('MERIT_V95_LOCAL_FIXTURE')=='1':
            self.skipTest('Full API exercised during container build')
        from services.review_v53.api import make_api
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        import hmac
        database,store,old=self.fixture()
        migrate(database,expected_items=1)
        key=b'x'*32
        issuer='https://auth.globus.org'
        subject='00000000-0000-0000-0000-000000000001'
        csrf='fixture-csrf'
        user=hmac.new(
            key,('review:'+issuer+'\0'+subject).encode(),
            hashlib.sha256
        ).hexdigest()
        store.db.execute(
            'INSERT INTO reviewers VALUES (?,?,?,?,?)',
            (user,'naacl-demo-v1',json.dumps(['q1_nte']),1,time.time())
        )
        app=FastAPI()
        app.include_router(make_api(
            database=database,
            session_provider=lambda request:dict(
                authenticated=True,issuer=issuer,subject=subject,csrf=csrf
            ),
            pseudonym_key=key
        ))
        client=TestClient(app)
        headers={
            'Origin':'https://merit-api.lbl.gov',
            'X-MERIT-CSRF':csrf
        }
        response=client.post(
            '/api/review/v2/claim',
            json=dict(
                request_id=secrets.token_hex(16),problem_id='q1_nte'
            ),
            headers=headers
        )
        self.assertEqual(response.status_code,200,response.text)
        claim=response.json()
        self.assertEqual(claim['rubric_version'],'naacl-demo-v3')
        body=self.payload()
        response=client.put(
            '/api/review/v2/claims/'+claim['claim_id']+'/draft',
            json=body,headers=headers
        )
        self.assertEqual(response.status_code,200,response.text)
        body.update(
            artifact_sha256=claim['artifact_sha256'],
            rubric_version=claim['rubric_version']
        )
        response=client.post(
            '/api/review/v2/claims/'+claim['claim_id']+'/submit',
            json=body,headers=headers
        )
        self.assertEqual(response.status_code,200,response.text)

    def test_alpha_reference_and_missingness(self):
        units=[[1,1]]*5+[[5,5]]+[[1,5]]*4
        self.assertAlmostEqual(
            ordinal_alpha(units)['alpha'],0.09523809523809523
        )
        self.assertEqual(ordinal_alpha([[1,1],[5,5]])['alpha'],1)
        self.assertEqual(ordinal_alpha([[1,1],[5,5],[3]])['alpha'],1)
        self.assertIsNone(ordinal_alpha([[1],[2]])['alpha'])
        self.assertIsNone(ordinal_alpha([[3,3],[3,3]])['alpha'])

    def test_report_rejects_changed_submitted_payload(self):
        database,store,claim=self.fixture()
        migrate(database,expected_items=1)
        new=store.claim(
            'a'*64,secrets.token_hex(16),'q1_nte',time.time()
        )
        store.change(
            'a'*64,new['claim_id'],'submit',self.payload(),time.time(),
            artifact=new['artifact_sha256'],rubric=new['rubric_version']
        )
        store.db.execute(
            'UPDATE claims SET payload=? WHERE id=?',
            (encoded(self.payload(score=4)),new['claim_id'])
        )
        with self.assertRaisesRegex(
            ValueError,'SUBMITTED_PAYLOAD_CHANGED'
        ):
            report(database)
