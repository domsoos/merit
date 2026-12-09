import concurrent.futures
import contextlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from fastapi import APIRouter,FastAPI,Depends,Header,HTTPException
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware

HERE=Path(__file__).parent
spec=importlib.util.spec_from_file_location('live_test_package',HERE/'__init__.py',submodule_search_locations=[str(HERE)])
package=importlib.util.module_from_spec(spec);sys.modules[spec.name]=package;spec.loader.exec_module(package)
from live_test_package import live_api_v113 as api,live_store_v113 as store


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)/'live'
        store.private(self.root);store.write(self.root/'runtime-config.json',{'model':'fixture'})
        self.env=patch.dict(os.environ,{'MERIT_LIVE_ROOT':str(self.root)});self.env.start()
        self.rid='a'*32
        self.record={'id':self.rid,'owner_id':'alice','state':'DRAFT_ONLY','request':{
            'profile':'open_science','human_enabled':True,'community_level':'C4',
            'execution_mode':'warm_session','question':'A newly submitted materials question'}}
        self.original=json.dumps(self.record,sort_keys=True)
    def tearDown(self):
        self.assertEqual(json.dumps(self.record,sort_keys=True),self.original)
        self.env.stop();self.tmp.cleanup()
    def start(self):return store.start(self.root,self.record,'alice','start-0001','fixture')
    def client(self):
        app=FastAPI()
        class Middleware(BaseHTTPMiddleware):
            async def dispatch(self,request,call_next):return await call_next(request)
        app.add_middleware(Middleware);router=APIRouter(prefix='/api/workspace/v1')
        def principal(x_user:str=Header(default='alice')):
            if x_user=='signed-out':raise HTTPException(401)
            return x_user
        @router.get('/auth/session')
        def session(user=Depends(principal)):return {'authenticated':True,'user':user,'csrf':'token-fixture'}
        def owner(rid,user):
            if rid!=self.rid or user!='alice':raise HTTPException(404)
            return self.record
        api.attach(router,principal=principal,locked=contextlib.nullcontext,read=owner)
        app.include_router(router);return TestClient(app)
    def test_auth_csrf_owner_and_fresh_research_gate(self):
        client=self.client();path='/api/workspace/v1/runs/'+self.rid+'/live-v113'
        headers={'origin':'https://merit-api.lbl.gov','x-merit-csrf':'token-fixture','cookie':'session=fake'}
        payload={'request_id':'start-0001'}
        for bad in ({},{**headers,'origin':'https://attacker.invalid'},{**headers,'x-merit-csrf':'wrong'}):
            self.assertEqual(client.post(path,json=payload,headers=bad).status_code,403)
        self.assertEqual(client.post(path,json=payload,headers={**headers,'x-user':'bob'}).status_code,404)
        self.assertEqual(client.post(path+'/turns',json={'content':'Too early','request_id':'turn-0000'},headers=headers).status_code,409)
        self.assertFalse((self.root/self.rid).exists())
        self.assertEqual(client.post(path,json=payload,headers=headers).status_code,200)
        self.assertEqual(client.get(path,headers={'x-user':'bob'}).status_code,404)
        self.assertEqual(client.post(path+'/turns',json={'content':'Explain','request_id':'turn-0001'},headers=headers).status_code,409)
        ex=store.Exchange(self.root/self.rid/'exchange')
        ex.write('science',{'all_four_native_outputs':True,'community_executed':True})
        posted=client.post(path+'/turns',json={'content':'Explain','request_id':'turn-0001'},headers=headers)
        self.assertEqual(posted.status_code,200,posted.text)
        again=client.post(path+'/turns',json={'content':'Explain','request_id':'turn-0001'},headers=headers)
        self.assertEqual(len(again.json()['turns']),1)
        feedback=client.post(path+'/feedback',json={'request_id':'feedback-1','comment':'Useful','helpful':'yes','consent':True},headers=headers)
        self.assertEqual(feedback.status_code,200,feedback.text)
        self.assertIn('receipt',feedback.json())
        self.assertEqual(client.get('/api/workspace/v1/live-v113/ui').status_code,200)
    def test_exchange_uses_real_worker_contract_and_retains_history(self):
        self.start();ex=store.Exchange(self.root/self.rid/'exchange')
        self.assertEqual(store.read(ex.path.parent/'workspace-request.json')['request']['question'],self.record['request']['question'])
        ex.claim_worker('1234');turn=ex.enqueue('alice','turn-0001','Explain the result')
        first=ex.next_turn();self.assertEqual(first['state'],'INFERENCE_STARTED')
        ex.finish_turn(first,state='ANSWERED',answer='Generated answer',response_id='model-1')
        self.assertEqual(ex.transcript('alice')[0]['answer'],'Generated answer')
        ex.claim_worker('5678');self.assertEqual(ex.transcript('alice')[0]['state'],'ANSWERED')
        with self.assertRaises(ValueError):ex.enqueue('bob','turn-0002','other')
    def test_start_is_atomic_idempotent_and_does_not_edit_workspace(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            rows=list(pool.map(lambda _:self.start(),range(4)))
        self.assertEqual(len({r['run_id'] for r in rows}),1)
        self.assertEqual(len(list(self.root.glob('a'*32))),1)
    def test_feedback_is_separate_and_receipt_is_immutable(self):
        self.start();ex=store.Exchange(self.root/self.rid/'exchange')
        ex.enqueue('alice','turn-0001','Question')
        key=store.feedback(self.root,self.rid,'alice','feedback-1','Useful','yes')
        original=store.read(self.root/self.rid/'feedback'/(key+'.json'))
        turn=ex.next_turn();ex.finish_turn(turn,state='ANSWERED',answer='Later response')
        self.assertEqual(store.feedback(self.root,self.rid,'alice','feedback-1','Useful','yes'),key)
        self.assertEqual(store.read(self.root/self.rid/'feedback'/(key+'.json')),original)
        with self.assertRaises(ValueError):store.feedback(self.root,self.rid,'alice','feedback-1','Changed','no')

    def test_streamed_model_answer_uses_completed_context_and_retains_partial(self):
        sys.path.insert(0,str(HERE))
        import live_dialogue_v113 as dialogue
        self.start();ex=store.Exchange(self.root/self.rid/'exchange')
        ex.enqueue('alice','turn-0001','Explain the completed result');turn=ex.next_turn()
        class Science:
            environment={'MERIT_OPENAI_BASE_URL':'http://127.0.0.1:9999/v1'}
            def messages(self,*args):return [{'role':'system','content':'Frozen papers and actual native and community results.'},{'role':'user','content':'Explain'}]
        class Response:
            def __enter__(self):return iter([
                b'data: {"choices":[{"delta":{"reasoning_content":"hidden"}}]}\n',
                b'data: {"choices":[{"delta":{"content":"Actual answer"},"finish_reason":"stop"}]}\n',
                b'data: {"choices":[],"usage":{"total_tokens":50}}\n',b'data: [DONE]\n'])
            def __exit__(self,*args):pass
        class Opener:
            def open(self,request,timeout):
                payload=json.loads(request.data)
                if 'actual native' not in payload['messages'][0]['content']:raise AssertionError('Scientific context lost')
                return Response()
        dialogue.answer(ex,Science(),turn,lambda x:100,32768,time.monotonic()+300,lambda:False,Opener())
        saved=ex.transcript('alice')[0]
        self.assertEqual(saved['state'],'ANSWERED');self.assertEqual(saved['answer'],'Actual answer')
        self.assertEqual(saved['metrics']['usage']['total_tokens'],50)
        self.assertIsNotNone(saved['metrics']['first_content_seconds'])

    @unittest.skipUnless(Path('/app/services/gateway/workspace_router_v1.py').is_file(),'Runs inside the matching gateway image')
    def test_actual_gateway_factory_preserves_old_routes_and_registers_chat(self):
        with patch.dict(os.environ,{'MERIT_RUN_ROOT':str(self.root),'MERIT_WORKSPACE_ROOT':str(self.root/'workspace')}):
            module=importlib.import_module('services.gateway.workspace_router_v1')
            router=module.make_workspace_router(lambda:'fixture')
            paths={(route.path,method) for route in router.routes for method in route.methods}
            self.assertIn(('/api/workspace/v1/live-v113/ui','GET'),paths)
            self.assertIn(('/api/workspace/v1/runs/{rid}/live-v113/turns','POST'),paths)
            self.assertIn(('/api/workspace/v1/runs/{rid}/messages','POST'),paths)

    def test_pool_keeps_two_users_and_their_conversations_separate(self):
        sys.path.insert(0,str(HERE))
        import live_dialogue_v113 as dialogue
        self.start();first=store.Exchange(self.root/self.rid/'exchange')
        first.enqueue('alice','turn-0001','Alice question')
        second_record={**self.record,'id':'b'*32,'owner_id':'bob','request':{**self.record['request'],'question':'Bob fresh question'}}
        store.start(self.root,second_record,'bob','start-0002','fixture')
        second=store.Exchange(self.root/('b'*32)/'exchange')
        second.enqueue('bob','turn-0002','Bob question')
        replies=[]
        class Science:
            def __init__(self,exchange,repo,scratch,environment,*,deadline,stopped):
                self.exchange=exchange;self.repo=repo;self.scratch=scratch;self.environment=environment
                self.state={'all_four_native_outputs':False,'community_executed':False}
            def run(self):
                if self.exchange.api_key()!=first.api_key():raise AssertionError('Wrong model-pool credential')
                self.state={'all_four_native_outputs':True,'community_executed':True}
                self.exchange.write('science',self.state)
            def handle_turn(self,turn):return False
        science=Science(first,self.root,self.root/'science',{},deadline=0,stopped=lambda:False)
        science.state={'all_four_native_outputs':True,'community_executed':True}
        def answer(ex,session,turn,*args):
            replies.append((ex.read('manifest')['owner_id'],turn['text']))
            ex.finish_turn(turn,state='ANSWERED',answer='Fixture answer for '+turn['text'])
        with patch.dict(os.environ,{'PSCRATCH':self.tmp.name,'SLURM_JOB_ID':'1234'}),patch.object(dialogue,'answer',side_effect=answer):
            dialogue.converse(first,None,science,token_count=lambda x:100,context_limit=32768,
                deadline=time.monotonic()+1000,stopped=lambda:len(replies)==2,idle_seconds=2)
        self.assertEqual(set(replies),{('alice','Alice question'),('bob','Bob question')})
        self.assertEqual(first.transcript('alice')[0]['answer'],'Fixture answer for Alice question')
        self.assertEqual(second.transcript('bob')[0]['answer'],'Fixture answer for Bob question')


if __name__=='__main__':unittest.main(verbosity=1)
