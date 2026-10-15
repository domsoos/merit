import hashlib, hmac, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from services.review_portal.routes import make_review_router

SECRET='only-a-synthetic-test-secret-32-characters'


class PortalTests(unittest.TestCase):
    def test_full_flow(self):
        with tempfile.TemporaryDirectory() as dir:
            root=Path(dir)
            (root/'assignments').mkdir()
            reviewer=hmac.new(SECRET.encode(),b'reviewer-1',hashlib.sha256).hexdigest()
            assignments={'trials':[
                {'trial_id':'pairA','kind':'pair','task_id':'T1','research_question':'Synthetic task, not scientific data','left':{'id':'X','text':'Synthetic left'},'right':{'id':'Y','text':'Synthetic right'},'true_system':'SECRET-should-not-serve'},
                {'trial_id':'singleB','kind':'single','task_id':'T1','hypothesis':{'id':'X','text':'Synthetic candidate'}},
                {'trial_id':'attributionC','kind':'attribution','task_id':'T1','synthesis':{'id':'Z','text':'Synthetic synthesis'},'sources':[{'id':'X','text':'Source X'}, {'id':'Y','text':'Source Y'}]}
            ]}
            (root/'assignments'/f'{reviewer}.json').write_text(json.dumps(assignments))
            app=FastAPI()
            app.include_router(make_review_router())
            tokens=root/'reviewer_tokens.json'
            tokens.write_text(json.dumps({'reviewers':{'reviewer-1':hashlib.sha256(b'example-reviewer-token').hexdigest()}}))
            salt=root/'hmac.key';salt.write_text(SECRET)
            with patch.dict(os.environ,{'MERIT_REVIEW_HMAC_SECRET_FILE':str(salt),'MERIT_REVIEW_ROOT':str(root),'MERIT_REVIEW_TOKENS_FILE':str(tokens)}):
                c=TestClient(app)
                self.assertEqual(c.get('/api/review/v1/trials').status_code,401)
                headers={'Authorization':'Bearer example-reviewer-token'}
                got=c.get('/api/review/v1/trials',headers=headers)
                self.assertEqual(got.status_code,200)
                self.assertEqual(got.json()['assigned'],3)
                self.assertNotIn('SECRET-should-not-serve',got.text)
                self.assertIn('Blind Hypothesis Review',c.get('/review').text)
                self.assertEqual(c.get('/review/app.js').status_code,200)
                pair={'trial_id':'pairA','answers':{'preferred':'left','similarity':3,'reason':'Synthetic preference'}}
                self.assertEqual(c.post('/api/review/v1/submissions',headers=headers,json=pair).status_code,201)
                self.assertEqual(c.post('/api/review/v1/submissions',headers=headers,json=pair).status_code,409)
                self.assertEqual(c.post('/api/review/v1/submissions',headers=headers,json={'trial_id':'notassigned','answers':pair['answers']}).status_code,404)
                invalid={'trial_id':'singleB','answers':{**{k:6 for k in ('novelty','soundness','mechanism_support','specificity','falsifiability','feasibility','evidence_support')},'computationally_tractable':'yes','reason':''}}
                self.assertEqual(c.post('/api/review/v1/submissions',headers=headers,json=invalid).status_code,422)
                valid=invalid
                valid['answers']['novelty']=3
                for k in valid['answers']:
                    if k in ('soundness','mechanism_support','specificity','falsifiability','feasibility','evidence_support'):valid['answers'][k]=4
                self.assertEqual(c.post('/api/review/v1/submissions',headers=headers,json=valid).status_code,201)
                self.assertEqual(c.post('/api/review/v1/submissions',headers=headers,json={'trial_id':'attributionC','answers':{'contributing_sources':['X'],'reason':'Synthetic attribution'}}).status_code,201)
                finished=c.get('/api/review/v1/trials',headers=headers).json()
                self.assertEqual(finished['completed'],3)
                self.assertEqual(finished['pending'],[])
                self.assertEqual(len(list((root/'responses'/reviewer).glob('*.json'))),3)
                self.tmp_path=str(root)

if __name__=='__main__':unittest.main()
