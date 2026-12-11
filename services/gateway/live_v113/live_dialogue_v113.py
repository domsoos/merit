"""Stream genuine coordinator answers using the completed scientific session."""
import json
import time
import os
from pathlib import Path
import threading
import urllib.request
from live_store_v113 import Exchange,digest,encoded,read


def answer(exchange,science,turn,token_count,context_limit,deadline,stopped,opener=None):
    started=time.monotonic();first=None;text='';last=0;usage=None;finished=None;done=False
    metrics={}
    try:
        messages=science.messages(turn,lambda values:token_count(values)+2048,context_limit)
        messages[0]=dict(messages[0],content=messages[0]['content']+'\nRespond as the coordinator in at most 300 words. Explain recorded results and uncertainty. Do not claim to run new tools or investigations in this conversational turn.')
        if token_count(messages)+4096+512>context_limit:raise ValueError('Completed scientific context exceeds the model window')
        manifest=exchange.read('manifest')
        payload=dict(model=manifest['model'],messages=messages,stream=True,stream_options={'include_usage':True},max_tokens=4096,temperature=0.3)
        metrics=dict(model=manifest['model'],prompt_sha256=digest(payload),usage=None,first_content_seconds=None)
        request=urllib.request.Request(science.environment['MERIT_OPENAI_BASE_URL']+'/chat/completions',data=encoded(payload),
            headers={'Content-Type':'application/json','Authorization':'Bearer '+exchange.api_key()})
        opener=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request,timeout=60) as response:
            for raw in response:
                if stopped() or time.monotonic()>=min(deadline,started+240):raise TimeoutError('Reply interrupted by the allocation or turn deadline')
                if len(raw)>2_000_000:raise ValueError('Model event too large')
                if not raw.startswith(b'data:'):continue
                data=raw[5:].strip()
                if data==b'[DONE]':done=True;break
                event=json.loads(data)
                if event.get('usage') is not None:usage=event['usage']
                choices=event.get('choices') or []
                if choices:
                    content=(choices[0].get('delta') or {}).get('content')
                    if isinstance(content,str) and content:
                        if first is None:first=time.monotonic()-started
                        text+=content
                        if len(text)>64000:raise ValueError('Reply too large')
                    finished=choices[0].get('finish_reason') or finished
                if time.monotonic()-last>.5:
                    metrics.update(first_content_seconds=first,usage=usage)
                    exchange.partial_turn(turn,text,metrics);last=time.monotonic()
        if not done or not text.strip() or finished not in ('stop','length'):raise ValueError('Model stream did not finish with an answer')
        metrics.update(first_content_seconds=first,completion_seconds=time.monotonic()-started,usage=usage,finish_reason=finished)
        exchange.finish_turn(turn,state='ANSWERED',answer=text,metrics=metrics,truncated=finished=='length')
    except Exception as error:
        metrics.update(first_content_seconds=first,completion_seconds=time.monotonic()-started,usage=usage)
        exchange.finish_turn(turn,state='FAILED',answer=text,metrics=metrics,error=type(error).__name__+': reply interrupted; partial answer retained')


def _resume_first_grounding_turn(self, turn):
    """Apply the first scientist clarification or retry using the pinned grounding policy."""
    if not self.waiting:
        return False
    message = self.notice
    if self.attempt >= 3 or self.deadline - time.monotonic() < 900:
        message = 'This warm session has reached its search-attempt or time limit. Your question, clarifications and search history are saved.'
    else:
        retry = self.recovery_kind in {'NEEDS_RETRY', 'BUDGET_EXHAUSTED'} and turn['text'].strip().casefold() == 'retry'
        additions = self.clarifications if retry else self.clarifications + [turn['text']]
        question = self.original_question + ''.join(('\n\nScientist clarification %d: %s' % (i, text) for i, text in enumerate(additions, 1)))
        if len(question) > 6000 or len(question.encode()) > 24000:
            message = 'Please shorten the clarification so the complete research request fits within 6,000 characters.'
        else:
            self.clarifications = additions
            self.question_override = question
            self.run()
            if not self.waiting:
                return False
            message = self.notice
    self.exchange.finish_turn(turn, state='ANSWERED', answer=message)
    self.exchange.update_status(state='READY', active_sequence=None)
    return True


def converse(exchange,client,science,*,token_count,context_limit,deadline,stopped,idle_seconds,model_process=None):
    activity=time.monotonic();halt=threading.Event();guard=threading.Lock()
    sessions={exchange.read('manifest')['run_id']:science}
    active_research=None
    reconciled=set()
    root=exchange.folder.parent
    def all_sessions():
        with guard:return list(sessions.items())
    def heartbeat():
        while not halt.wait(2):
            for rid,session in all_sessions():
                if session.exchange is exchange:continue
                try:session.exchange.update_status(heartbeat_at=time.time(),slurm_job_id=os.environ.get('SLURM_JOB_ID'))
                except (OSError,ValueError):pass
    heart=threading.Thread(target=heartbeat,daemon=True);heart.start()
    def research(session):
        try:
            session.exchange.claim_worker(os.environ['SLURM_JOB_ID'])
            session.exchange.update_status(state='GROUNDING',heartbeat_at=time.time())
            session.run()
            complete=session.state.get('all_four_native_outputs') is True and session.state.get('community_executed') is True
            session.exchange.update_status(state='READY' if (
                complete
                or getattr(session,'waiting',False)
                or getattr(session,'community_waiting',False)
            ) else 'STOPPED',heartbeat_at=time.time())
        except Exception as error:
            session.exchange.update_status(state='FAILED',reason='Research stopped: '+type(error).__name__)
    try:
        while True:
            if stopped():return 'STOPPED'
            if time.monotonic()>=deadline:return 'EXPIRED'
            if model_process is not None and model_process.poll() is not None:raise ValueError('Model process exited')
            if active_research is not None and not active_research.is_alive():active_research=None
            # Reuse one live model for saved conversations; allow one fresh investigation at a time.
            for folder in sorted(root.iterdir(),key=lambda p:p.name):
                rid=folder.name
                if len(rid)!=32 or folder.is_symlink() or not folder.is_dir():continue
                with guard:known=rid in sessions
                if known:continue
                try:
                    status=read(folder/'status.json')
                    if status.get('state')!='QUEUED':continue
                    saved=(folder/'saved-context.json').is_file()
                    if not saved and (active_research is not None or deadline-time.monotonic()<900):continue
                    ex=Exchange(folder/'exchange')
                    if ex.read('manifest')['model']!=exchange.read('manifest')['model']:continue
                    ex._pool_api_key=exchange.api_key()
                    scratch=Path(os.environ['PSCRATCH'])/'merit/runs'/('live-v113-'+rid+'-'+os.environ['SLURM_JOB_ID'])
                    env=dict(science.environment,MERIT_RUN_ID=rid)
                    other=type(science)(ex,science.repo,scratch,env,deadline=deadline,stopped=lambda:stopped() or halt.is_set())
                    other.token_count=token_count;other.context_limit=context_limit
                    with guard:sessions[rid]=other
                    if saved:
                        other.run();ex.claim_worker(os.environ['SLURM_JOB_ID']);ex.update_status(state='READY',heartbeat_at=time.time())
                    else:
                        active_research=threading.Thread(target=research,args=(other,),daemon=True)
                        active_research.start()
                    activity=time.monotonic()
                except (OSError,ValueError,KeyError) as error:
                    try:
                        Exchange(folder/'exchange').update_status(state='FAILED',reason='Saved session unavailable: '+type(error).__name__)
                    except (OSError,ValueError):pass
                    with guard:sessions.pop(rid,None)
                    continue
            worked=False
            for rid,session in all_sessions():
                if active_research is not None and active_research.is_alive():
                    continue
                if (session.state.get('all_four_native_outputs') is not True or session.state.get('community_executed') is not True) and not (session.state.get('state') in {'NEEDS_CLARIFICATION', 'NEEDS_RETRY', 'BUDGET_EXHAUSTED'} and (getattr(session, 'waiting', False) or getattr(session, 'community_waiting', False))):continue
                ex=session.exchange

                complete = (
                    session.state.get('all_four_native_outputs') is True
                    and session.state.get('community_executed') is True
                )

                if complete and rid not in reconciled:
                    repair=getattr(session,'reconcile_investigations',None)
                    if repair is not None:
                        repair()
                    reconciled.add(rid)

                turn=ex.next_turn()
                if turn is None:continue
                worked=True
                if (turn["sequence"] == 1 and getattr(session, "waiting", False)
                        and not getattr(session, "community_waiting", False)):
                    handled = _resume_first_grounding_turn(session, turn)
                else:
                    handled = session.handle_turn(turn)

                complete = (
                    session.state.get('all_four_native_outputs') is True
                    and session.state.get('community_executed') is True
                )

                if complete:
                    persist=getattr(session,'persist_initial_context',None)
                    if persist is not None:
                        persist()

                if handled:
                    continue

                investigate=getattr(session,'handle_investigation',None)

                if complete and investigate is not None:
                    if investigate(turn):
                        ex.update_status(
                            state='READY',
                            active_sequence=None,
                        )
                        continue
                if session.state.get('all_four_native_outputs') is not True or session.state.get('community_executed') is not True:
                    ex.finish_turn(
                        turn, state='FAILED',
                        answer=session.state.get('user_message')
                        or 'Scientific execution is incomplete.',
                        error='SCIENCE_NOT_READY',
                    )
                    ex.update_status(state='READY', active_sequence=None)
                    continue
                ex.update_status(state='ACTIVE',active_sequence=turn['sequence'])
                answer(ex,session,turn,token_count,context_limit,deadline,lambda:stopped() or halt.is_set())
                ex.update_status(state='READY',active_sequence=None)
            if worked or active_research is not None:activity=time.monotonic()
            elif time.monotonic()-activity>=idle_seconds:return 'IDLE_EXPIRED'
            time.sleep(.5)
    finally:
        halt.set();heart.join(timeout=4)
        if active_research is not None:active_research.join(timeout=25)
        for rid,session in all_sessions():
            if session.exchange is exchange:continue
            try:session.exchange.update_status(state='EXPIRED' if time.monotonic()>=deadline else 'STOPPED',heartbeat_at=time.time())
            except (OSError,ValueError):pass
