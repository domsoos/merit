import hashlib,hmac,json,tempfile,unittest
from pathlib import Path
from services.review_v53 import rubrics
from services.review_v53.queueing import Reviews
from services.review_v53.review_v96 import migrate
from services.review_v53.storage import encoded,PROBLEMS
from services.review_v53.agreement_v95 import report

class Tests(unittest.TestCase):
 def fixture(self):
  t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);path=Path(t.name)/'study.sqlite'
  s=Reviews(path);self.addCleanup(s.close)
  for p in PROBLEMS:
   s.db.execute('INSERT INTO cases VALUES (?,?)',(p,'fixture'))
   for i in range(5):
    output={'research_question':p,'hypothesis':'fixture '+str(i),'sources':[{'title':'fixture paper','excerpt':'fixture evidence'}]}
    s.db.execute('INSERT INTO items VALUES (?,?,?,?,?,?,?)',(p+str(i),p,'C'+str(i),'a'*64,'b'*64,encoded(output),'naacl-demo-v3'))
  for u in range(7):s.enroll(str(u),'naacl-demo-v1',list(PROBLEMS),True,1)
  return path,s
 def payload(self,version=None):
  metrics=rubrics.old.METRICS if version=='naacl-demo-v3' else rubrics.METRICS
  return {'ratings':dict.fromkeys(metrics,3),'cannot_assess':{},'comment':'fixture'}
 def submit(self,s,u,c,version=None):
  return s.change(u,c['claim_id'],'submit',self.payload(version),2,artifact=c['artifact_sha256'],rubric=c['rubric_version'])
 def test_migration_and_historical_finals(self):
  path,s=self.fixture();c=s.claim('0','old',None,1);self.submit(s,'0',c,'naacl-demo-v3')
  draft=s.claim('1','draft',None,1);s.change('1',draft['claim_id'],'draft',self.payload('naacl-demo-v3'),2)
  before=s.db.execute('SELECT artifact,display_sha,output FROM items').fetchall();final=s.db.execute("SELECT payload,payload_sha FROM claims WHERE state='submitted'").fetchall()
  r=migrate(path);self.assertTrue(Path(r['backup']).is_file());self.assertEqual(r['literature_packets'],5)
  self.assertEqual(before,s.db.execute('SELECT artifact,display_sha,output FROM items').fetchall());self.assertEqual(final,s.db.execute("SELECT payload,payload_sha FROM claims WHERE state='submitted'").fetchall())
  old=s.claim_view('1',draft['claim_id'],3);self.assertEqual(old['state'],'released');self.assertEqual(old['draft'],self.payload('naacl-demo-v3'))
  self.assertEqual(report(path)['submitted_reviews'],1);self.assertNotIn('paper_relevance',report(path)['criteria']);self.assertEqual(migrate(path)['released_claims'],0)
 def test_ten_active_allowed_and_cap(self):
  path,s=self.fixture();migrate(path)
  claims=[s.claim('0',str(i),None,1) for i in range(10)];self.assertEqual(len(claims),10)
  self.assertEqual(s.claim('0','9',None,1)['claim_id'],claims[-1]['claim_id'])
  with self.assertRaisesRegex(ValueError,'PERSONAL_REVIEW_LIMIT'):s.claim('0','11',None,1)
  for c in claims:self.submit(s,'0',c)
  data=s.catalog('0',3);self.assertEqual(data['completed'],10);self.assertEqual(data['study_completed'],10);self.assertTrue(data['claim_limit_reached'])
 def test_fifty_and_two_distinct_reviewers(self):
  path,s=self.fixture();migrate(path)
  for u in range(7):
   for i in range(10):
    c=s.claim(str(u),str(i),None,1)
    if c is None:break
    self.submit(s,str(u),c)
  self.assertEqual(s.db.execute("SELECT COUNT(*) FROM claims WHERE state='submitted'").fetchone()[0],50)
  for total,people in s.db.execute("SELECT COUNT(*),COUNT(DISTINCT reviewer) FROM claims WHERE state='submitted' GROUP BY item"):self.assertEqual((total,people),(2,2))
 def test_literature_once_and_immutable(self):
  path,s=self.fixture();migrate(path);p=s.literature('0')[0]
  v={'packet_sha256':p['packet_sha256'],'score':4,'reason':'','comment':''}
  a=s.submit_literature('0',p['problem'],v,1);self.assertEqual(a,s.submit_literature('0',p['problem'],v,2))
  with self.assertRaisesRegex(ValueError,'CONFLICT'):s.submit_literature('0',p['problem'],dict(v,score=2),3)
  self.assertEqual(s.catalog('0',3)['completed'],0)
  self.assertEqual(sum(bool(x['submitted']) for x in s.literature('0')),1)
  with self.assertRaisesRegex(ValueError,'INVALID_SCORE'):s.submit_literature('1',p['problem'],dict(v,score=True),1)
  with self.assertRaisesRegex(ValueError,'EXPLAIN'):s.submit_literature('1',p['problem'],dict(v,score=None),1)
 def test_http_auth_csrf_and_new_rubric(self):
  from fastapi import FastAPI
  from fastapi.testclient import TestClient
  from services.review_v53.api import make_api
  path,s=self.fixture();migrate(path);key=b'x'*32;identity={'authenticated':True,'issuer':'fixture','subject':'fixture','csrf':'fixture-csrf'}
  user=hmac.new(key,b'review:fixture\0fixture',hashlib.sha256).hexdigest();s.enroll(user,'naacl-demo-v1',list(PROBLEMS),True,1)
  app=FastAPI();app.include_router(make_api(database=path,session_provider=lambda request:identity,pseudonym_key=key));client=TestClient(app)
  headers={'X-MERIT-CSRF':'fixture-csrf','Origin':'https://merit-api.lbl.gov'}
  p=client.get('/api/review/v2/literature').json()[0];v={'packet_sha256':p['packet_sha256'],'score':3,'reason':'','comment':''};url='/api/review/v2/literature/'+p['problem']
  self.assertEqual(client.post(url,json=v).status_code,403);self.assertEqual(client.post(url,json=v,headers=headers).status_code,200)
  self.assertEqual(client.post(url,json=v,headers=dict(headers,Origin='https://evil.invalid')).status_code,403)
  c=client.post('/api/review/v2/claim',json={'request_id':'http','problem_id':None},headers=headers).json();self.assertEqual(c['rubric_version'],'naacl-demo-v4')
  body=dict(self.payload(),artifact_sha256=c['artifact_sha256'],rubric_version=c['rubric_version'])
  r=client.post('/api/review/v2/claims/'+c['claim_id']+'/submit',json=body,headers=headers);self.assertEqual(r.status_code,200,r.text)
  identity['authenticated']=False;self.assertEqual(client.get('/api/review/v2/literature').status_code,401)
 def test_evidence_mismatch_stops_before_changes(self):
  path,s=self.fixture();s.db.execute('UPDATE items SET output=? WHERE id=?',(encoded({'research_question':'changed','sources':[{'title':'changed'}]}),'q1_nte0'))
  with self.assertRaisesRegex(ValueError,'EVIDENCE_DIFFERS'):migrate(path)
  self.assertEqual(s.db.execute('SELECT DISTINCT rubric FROM items').fetchall(),[('naacl-demo-v3',)])
if __name__=='__main__':unittest.main(verbosity=2)
