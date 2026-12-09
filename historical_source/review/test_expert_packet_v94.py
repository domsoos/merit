import hashlib,hmac,json,sqlite3,tempfile,unittest
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from expert_packet_v94 import make_expert_router,approval_check

class ProtectedPacket(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        files={}
        assets={
            'hypotheses.html':'<h1>Frozen hypotheses</h1>',
            'hypotheses.json':'[]',
            'simulation-triage.csv':'output_id\nH-1\n'
        }
        for name,text in assets.items():
            (self.root/name).write_text(text)
            files[name]=hashlib.sha256(text.encode()).hexdigest()
        raw=json.dumps({'files':files}).encode()
        (self.root/'manifest.json').write_bytes(raw)
        key=b'test-only-key'*3
        self.database=self.root/'study.sqlite'
        self.identity=dict(
            authenticated=True,issuer='https://auth.globus.org',
            subject='fixture-approved',csrf='fixture-csrf'
        )
        with sqlite3.connect(self.database) as db:
            db.execute(
                'CREATE TABLE reviewers(id TEXT PRIMARY KEY,approved INTEGER)'
            )
            for sub,approved in [
                ('fixture-approved',1),('fixture-pending',0)
            ]:
                rid=hmac.new(
                    key,('review:https://auth.globus.org\0'+sub).encode(),
                    hashlib.sha256
                ).hexdigest()
                db.execute(
                    'INSERT INTO reviewers VALUES (?,?)',(rid,approved)
                )
        self.app=FastAPI()
        self.app.include_router(make_expert_router(
            self.root,hashlib.sha256(raw).hexdigest(),
            approval_check(
                self.database,key,lambda request:self.identity
            )
        ))
        self.client=TestClient(self.app)

    def test_approved_identity_and_download(self):
        response=self.client.get('/review/triage')
        self.assertEqual(response.status_code,200)
        self.assertIn('no-store',response.headers['cache-control'])
        response=self.client.get(
            '/api/review/v2/expert-packet/hypotheses.json'
        )
        self.assertEqual(response.status_code,200)
        self.assertIn('attachment',response.headers['content-disposition'])

    def test_pending_and_unknown_denied(self):
        for sub in ('fixture-pending','fixture-unknown'):
            self.identity['subject']=sub
            self.assertEqual(
                self.client.get('/review/triage').status_code,403
            )

    def test_unauthenticated_html_redirect_and_json_denial(self):
        self.identity=None
        response=self.client.get(
            '/review/triage',follow_redirects=False
        )
        self.assertEqual(response.status_code,303)
        self.assertEqual(response.headers['location'],'/review')
        response=self.client.get(
            '/api/review/v2/expert-packet/hypotheses.json'
        )
        self.assertEqual(response.status_code,401)
        self.assertIn('no-store',response.headers['cache-control'])

    def test_malformed_identity_denied(self):
        self.identity['csrf']=''
        self.assertEqual(self.client.get(
            '/api/review/v2/expert-packet/hypotheses.json'
        ).status_code,401)

    def test_private_file_denied(self):
        (self.root/'PRIVATE-crosswalk.json').write_text('private')
        self.assertEqual(self.client.get(
            '/api/review/v2/expert-packet/PRIVATE-crosswalk.json'
        ).status_code,404)

    def test_changed_asset_denied(self):
        (self.root/'hypotheses.html').write_text('changed')
        self.assertEqual(
            self.client.get('/review/triage').status_code,503
        )

    def test_changed_manifest_denied(self):
        (self.root/'manifest.json').write_text('{}')
        self.assertEqual(
            self.client.get('/review/triage').status_code,503
        )

    def test_approved_check_is_read_only(self):
        before=self.database.read_bytes()
        self.client.get('/review/triage')
        self.assertEqual(before,self.database.read_bytes())
