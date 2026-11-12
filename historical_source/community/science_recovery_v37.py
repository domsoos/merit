"""Browser clarifications reuse one warm allocation and preserve question revisions."""
import json
from pathlib import Path
import time
from science_session_legacy_v29 import (
    ScienceSession as LegacySession, ScienceFailure, read_json, run_command, stop_process,
)


class ScienceSession(LegacySession):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.base = self.scratch
        self.attempt = 0
        self.waiting = False
        self.clarifications = []
        self.question_override = None
        self.original_question = None

    def run(self):
        if self.original_question is None:
            record = read_json(self.exchange.path.parent/'workspace-request.json',1024*1024)
            self.original_question = record['request']['question']
        self.base.mkdir(mode=0o700,exist_ok=True)
        self.attempt += 1
        if self.attempt > 3:
            raise ScienceFailure('CLARIFICATION_ATTEMPT_LIMIT')
        self.scratch = self.base/('attempt-%02d'%self.attempt)
        self.waiting = False
        self.state = {'schema':'merit-warm-science-v29','state':'NOT_STARTED',
            'grounding_executed':False,'native_executed':False,'community_executed':False,
            'claim_support_verified':False,'papers':[],'hypotheses':[],
            'question_revision':self.attempt,'clarification_count':len(self.clarifications)}
        self.environment = dict(self.environment,MERIT_SCIENCE_DEADLINE=str(self.deadline-600),
                                MERIT_TOPIC_VECTOR_CACHE=str(self.base/'topic-vector-cache'))
        if self.deadline-time.monotonic() < 900:
            self.pause('BUDGET_EXHAUSTED','There is not enough time left in this allocation to run another search. '
                       'Your research question and search history are saved.')
            return
        try:
            super().run()
        except ScienceFailure as exc:
            if self.stopped():
                self.publish('STOPPED',user_message='Stopped at your request.')
                return
            if str(exc) not in {'SCIENCE_DEADLINE_EXCEEDED','SCIENCE_DEADLINE_EXCEEDED_OR_STOPPED'}:
                raise
            self.pause('BUDGET_EXHAUSTED','This search reached its time limit. Your question and search history are saved.')

    def pause(self,state,message,**fields):
        self.waiting = True
        self.notice = message
        self.recovery_kind = state
        self.state.pop('failure_code',None)
        self.state.pop('native_failure_code',None)
        self.publish(state,user_message=message,next_action='RETRY_SEARCH' if state == 'NEEDS_RETRY' else 'CLARIFY_IN_CHAT',**fields)

    def pause_result(self,result,question):
        if result.get('claim') != question or result.get('status') != 'complete':
            raise ScienceFailure('GROUNDING_RESULT_MISMATCH')
        reranked = self.scratch/'grounding/qwen_reranked.json'
        if reranked.exists():
            proof = read_json(reranked).get('cuda_execution',{})
            if (proof.get('qwen_cuda_verified') is not True
                    or type(proof.get('model_cuda_memory_bytes')) is not int
                    or proof['model_cuda_memory_bytes'] < 256*1024*1024):
                raise ScienceFailure('QWEN_GPU_EXECUTION_NOT_VERIFIED')
        path = self.scratch/'grounding/recovery.json'
        recovery = read_json(path) if path.is_file() else {}
        message = recovery.get('message') or (
            'The literature found so far does not meet the evidence requirement. '
            'Please clarify the intended system, scope or phenomenon here in the chat. '
            'Your original question is saved; no grounded hypotheses have been generated.')
        status = {'budget_exhausted':'BUDGET_EXHAUSTED','needs_retry':'NEEDS_RETRY'}.get(
            result.get('scientific_status'),'NEEDS_CLARIFICATION')
        self.pause(status,message,accepted_paper_count=result.get('accepted_paper_count',0),
                   route_rounds=recovery.get('route_rounds',0),target_reached=False)

    def handle_turn(self,turn):
        if not self.waiting:
            return False
        message = self.notice
        if turn['sequence'] != 1:
            if self.attempt >= 3 or self.deadline-time.monotonic() < 900:
                message = ('This warm session has reached its search-attempt or time limit. '
                           'Your question, clarifications and search history are saved.')
            else:
                retry = self.recovery_kind == 'NEEDS_RETRY' and turn['text'].strip().casefold() == 'retry'
                additions = self.clarifications if retry else self.clarifications+[turn['text']]
                question = self.original_question+''.join(
                    '\n\nScientist clarification %d: %s'%(i,text) for i,text in enumerate(additions,1))
                if len(question) > 6000 or len(question.encode()) > 24000:
                    message = 'Please shorten the clarification so the complete research request fits within 6,000 characters.'
                else:
                    self.clarifications = additions
                    self.question_override = question
                    self.run()
                    if not self.waiting:
                        return False
                    message = self.notice
        self.exchange.finish_turn(turn,state='ANSWERED',answer=message)
        self.exchange.update_status(state='READY',active_sequence=None)
        return True

    def progress(self):
        path = self.scratch/'grounding/status.json'
        if not path.is_file():
            return
        try:
            doc = read_json(path,1024*1024)
            phase = {'semantic_topic_search':'SEMANTIC_TOPIC_SEARCH',
                     'refining_search':'REFINING_SEARCH','reviewing_topic_route':'REVIEWING_TOPIC_ROUTE'}.get(doc.get('stage'))
            if phase:
                values = {k:v for k,v in doc.get('progress',{}).items()
                          if k in {'retrieved','reranked','reviewed','accepted','review_target'}
                          and type(v) is int and 0 <= v <= 1000000}
                self.publish(phase,progress=values)
            else:
                super().progress()
        except (OSError,ValueError,AttributeError):
            pass


def report_service_failure(exchange):
    """Finish the existing turn with a safe browser notice; never enqueue a retry."""
    queue = exchange.read('queue')
    for item in queue['turns']:
        if item['state'] in {'PENDING','INFERENCE_STARTED'}:
            turn = exchange.read('request-%06d'%item['sequence'])
            message = ('A research service problem stopped this attempt. Your request is saved. '
                       'Please contact the MERIT operator with run reference '+exchange.read('manifest')['run_id']+'.')
            exchange.finish_turn(turn,state='FAILED',answer=message,error='RESEARCH_SERVICE_UNAVAILABLE')
            return
