"""CPU regressions for data leakage, benchmark budgets, replay and metering."""
import concurrent.futures
import http.server
import json
import tempfile
import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from common import *
from meter import Router, json_request
from tasks import wait_native


def fixture():
    return {'sample_id':'test/id','research_question':'QUESTION',
            'gold_inspirations':[{'title':'PAPER','abstract':'FIRST\nSECOND','reason':'FORBIDDEN_REASON'}],
            'gold_hypothesis':'FORBIDDEN_TARGET','experiments_details':'FORBIDDEN_OUTCOME',
            'background_survey':'FORBIDDEN_SURVEY','doi':'FORBIDDEN_DOI'}


class InputContracts(unittest.TestCase):
    def test_no_answer_metadata_is_serialized(self):
        row=fixture();text=encoded(native_request(row)).decode()
        for k in ('gold_hypothesis','experiments_details','background_survey','doi'):
            self.assertNotIn(row[k],text)
        self.assertNotIn('FORBIDDEN_REASON',text)
        self.assertIn('FIRST',text)
        self.assertFalse(native_request(row)['metadata'])

    def test_missing_inspiration_cannot_be_relabelled_as_corrected(self):
        row=fixture();row['gold_inspirations']=[]
        with self.assertRaises(ValueError):native_request(row)

    def test_retrieval_labels_and_gold_titles_cannot_enter_prompt(self):
        row={'sample_id':'id','research_question':'Q','background_survey':'SECRET',
             'gold_titles':['SECRET'], 'candidates':[{'title':str(i),'abstract':'A','label':'SECRET'} for i in range(75)]}
        view=retrieve_view(row)
        self.assertNotIn('SECRET',encoded(view).decode())
        pred=window_selection(view,list(range(75)),'test')
        self.assertEqual(len(pred['selected_round1_titles']),15)
        self.assertEqual(len(set(pred['selected_round1_titles'])),15)
        for start in range(0,75,15):
            self.assertEqual(sum(start<=int(t)<start+15 for t in pred['selected_round1_titles']),3)
        self.assertEqual(set(pred['selected_round2_titles']),{'72','73','74'})

    def test_ranking_adapter_can_lose_and_is_invariant_to_order(self):
        def prompt(q,a,b):return json.dumps([q,a,b])
        def official_adapter(row,client,order):
            result=[]
            for negative in row['fake_negative_hypotheses']+row['model_negative_hypotheses']:
                forward=client.generate(prompt(row['research_question'],row['gold_hypothesis'],negative))
                reverse=client.generate(prompt(row['research_question'],negative,row['gold_hypothesis']))
                result.append((forward[-1],reverse[-1]))
            return result
        row={'research_question':'Q','gold_hypothesis':'G','fake_negative_hypotheses':['N'],
             'model_negative_hypotheses':[]}
        self.assertEqual(ranking_prediction(row,['G','N'],[0,1],official_adapter,prompt),[('2','1')])
        self.assertEqual(ranking_prediction(row,['G','N'],[1,0],official_adapter,prompt),[('1','2')])
        tied=ranking_prediction(row,['G','N'],[1,1],official_adapter,prompt)[0]
        self.assertNotEqual(tied[0],tied[1])


class MeterContracts(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.calls=0;self.active=0;self.maximum=0;self.lock=threading.Lock()
        parent=self
        class Provider(http.server.BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                with parent.lock:
                    parent.calls+=1;parent.active+=1;parent.maximum=max(parent.maximum,parent.active)
                try:
                    time.sleep(.02)
                    text=body['messages'][0]['content']
                    usage={'prompt_tokens':7,'completion_tokens':4,'total_tokens':11}
                    if body.get('stream'):
                        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
                        chunks=[{'choices':[{'delta':{'reasoning_content':'reason'}}]},
                                {'choices':[{'delta':{'content':'ANSWER'}}]},
                                {'choices':[{'delta':{},'finish_reason':'stop'}],'usage':usage}]
                        for chunk in chunks:
                            self.wfile.write(b'data: '+encoded(chunk)+b'\n\n');self.wfile.flush()
                        self.wfile.write(b'data: [DONE]\n\n')
                    else:
                        payload={'choices':[{'message':{'content':'ANSWER'},'finish_reason':'length' if text=='truncate' else 'stop'}]}
                        if text!='missing':payload['usage']=usage
                        raw=encoded(payload);self.send_response(200);self.send_header('Content-Length',str(len(raw)))
                        self.end_headers();self.wfile.write(raw)
                finally:
                    with parent.lock:parent.active-=1
        self.provider=http.server.ThreadingHTTPServer(('127.0.0.1',0),Provider)
        threading.Thread(target=self.provider.serve_forever,daemon=True).start()
        endpoint={'base':'http://127.0.0.1:'+str(self.provider.server_address[1])+'/v1','key':'test'}
        self.router=Router(self.root,[endpoint],'config-test',2,time.time()+60,'test',32768)

    def tearDown(self):
        self.router.close();self.provider.shutdown();self.provider.server_close();self.tmp.cleanup()

    def call(self,text='ok',tag='test',stream=False):
        body={'model':'test','messages':[{'role':'user','content':text}], 'stream':stream}
        if stream:
            req=urllib.request.Request(self.router.base+'/'+tag+'/v1/chat/completions',data=encoded(body),
                headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(req,timeout=10) as response:return response.read()
        return json_request(self.router.base+'/'+tag+'/v1/chat/completions',body)

    def events(self):return [load(p) for p in self.root.glob('http/*/*/attempt-*/usage.json')]

    def test_replay_does_not_double_count_provider_tokens(self):
        self.call();self.call()
        self.assertEqual(self.calls,1)
        self.assertEqual(sum(e['total_tokens'] for e in self.events()),11)
        self.assertEqual(self.router.replays,1)

    def test_truncated_and_unknown_attempts_remain_durable(self):
        self.call('truncate');self.call('truncate');self.call('missing')
        self.assertEqual(self.calls,3)
        events=self.events()
        self.assertEqual(sum(e.get('total_tokens') or 0 for e in events),22)
        unknown=[e for e in events if not e['usage_complete']]
        self.assertEqual(len(unknown),1)
        self.assertIsNone(unknown[0]['completion_tokens'])

    def test_stream_preserves_raw_usage_and_first_token_timing(self):
        raw=self.call(stream=True)
        self.assertIn(b'[DONE]',raw)
        event=self.events()[0]
        self.assertTrue(event['usage_complete'])
        self.assertIsNotNone(event['ttft_seconds'])
        self.assertGreaterEqual(event['first_content_seconds'],event['ttft_seconds'])

    def test_shared_gate_caps_actual_provider_inflight(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(lambda i:self.call(tag='unique-'+str(i)),range(12)))
        self.assertEqual(self.calls,12)
        self.assertLessEqual(self.maximum,2)

    def test_real_prompt_guard_accepts_multiline_evidence_and_rejects_omission(self):
        self.router.expected_first_inputs['good']=['FIRST\nSECOND']
        self.call('FIRST\nSECOND',tag='good')
        self.router.expected_first_inputs['bad']=['FIRST\nSECOND']
        with self.assertRaises(urllib.error.HTTPError) as error:self.call('FIRST',tag='bad')
        self.assertEqual(error.exception.code,422)
        self.assertEqual(self.calls,1)


class NativeProcessContracts(unittest.TestCase):
    def test_success_retains_cpu_and_rss(self):
        process=subprocess.Popen([sys.executable,'-c','sum(range(1000000))'],start_new_session=True)
        code,usage=wait_native(process,5)
        self.assertEqual(code,0)
        self.assertGreater(usage['max_rss_kib'],0)
        self.assertGreaterEqual(usage['user_cpu_seconds'],0)
        self.assertEqual(process.returncode,0)

    def test_timeout_reaps_child_and_records_usage(self):
        process=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'],start_new_session=True)
        code,usage=wait_native(process,.1)
        self.assertEqual(code,124)
        self.assertIsNotNone(process.returncode)
        self.assertGreater(usage['max_rss_kib'],0)


if __name__=='__main__':unittest.main(verbosity=2)
