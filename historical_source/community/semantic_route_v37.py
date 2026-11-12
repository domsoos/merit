"""Connect existing Glimmer review to Qwen GPU topic search and normal outcomes."""
from functools import wraps
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.error
from .route_loop_v37 import resolve_route, save


class ModelOutputRepairExhausted(RuntimeError):
    pass


def reliable_chat(chat):
    @wraps(chat)
    def call(**kwargs):
        current = dict(kwargs)
        for attempt in range(3):
            try:
                result = chat(**current)
                if not isinstance(json.loads(result),dict):
                    raise json.JSONDecodeError('Expected a JSON object',result,0)
                return result
            except json.JSONDecodeError:
                if attempt == 2:
                    raise ModelOutputRepairExhausted('MODEL_OUTPUT_REPAIR_EXHAUSTED') from None
                current['system_prompt'] = (kwargs['system_prompt']+
                    '\nReturn only a valid JSON object matching the requested schema; no Markdown or commentary.')
            except urllib.error.HTTPError as exc:
                if exc.code not in {408,429,500,502,503,504} or attempt == 2:
                    raise
                exc.close()
                time.sleep(attempt+1)
            except (TimeoutError,urllib.error.URLError):
                if attempt == 2:
                    raise
                time.sleep(attempt+1)
    return call


def outcome(run_dir,claim,plan,state='NEEDS_CLARIFICATION',reason='SEARCH_REFINEMENT_EXHAUSTED',rounds=0,review=None):
    message = ('I could not establish a suitable literature-search route after refining the search. '
               'Please clarify the intended material or system and the phenomenon to investigate in this chat. '
               'Your original request is saved; I have not generated grounded hypotheses.')
    if state == 'BUDGET_EXHAUSTED':
        message = ('This session has reached its search-time budget. Your request and search history are saved. '
                   'I have not established a validated evidence pack.')
    elif state == 'NEEDS_RETRY':
        message = ('The search service could not produce a usable response after retrying. '
                   'Type retry here to try the saved question again within this session, or add a clarification. '
                   'Your question and search history are saved.')
    document = {'schema':'merit-grounding-recovery-v37','state':state,'reason':reason,
                'route_rounds':rounds,'message':message,'native_execution_allowed':False}
    path = Path(run_dir)/'recovery.json'
    if not path.exists():
        save(path,document)
    return {'status':state.lower(),'claim':claim,'query_plan':plan,'route_review':review or {},
            'selected_topic_ids':[],'retrieved_paper_count':0,'semantic_candidate_count':0,
            'reviewed_paper_count':0,'accepted_paper_count':0,'papers':[],'evidence_pack':{},
            'target_reached':False,'recovery':document}


def guarded_grounding(function,*args,**kwargs):
    run_dir = Path(kwargs['run_dir'])
    claim = args[0] if args else kwargs['claim']
    try:
        return function(*args,**kwargs)
    except ModelOutputRepairExhausted:
        return outcome(run_dir,claim,{},state='NEEDS_RETRY',reason='MODEL_OUTPUT_REPAIR_EXHAUSTED')
    except RuntimeError as exc:
        if str(exc) not in {'LIVE_GROUNDING_NO_TOPIC_CANDIDATES','LIVE_GROUNDING_NO_CATALOG_PAPERS',
                            'LIVE_GROUNDING_NO_RERANKED_PAPERS','LIVE_GROUNDING_NO_REVIEW_CANDIDATES',
                            'LIVE_GROUNDING_NO_ACCEPTED_PAPERS'}:
            raise
        return outcome(run_dir,claim,{},reason=str(exc))


def search_route(*,goal,plan,run_dir,reviewer,gate,chat_fn,lit_python,qwen_python,
                 derived,router,qwen_model,mesh_source):
    from merit.telemetry import update_status
    directory = Path(run_dir)
    root = Path(__file__).resolve().parents[2]
    deadline = min(time.monotonic()+900,float(os.environ.get('MERIT_SCIENCE_DEADLINE', 'inf')))
    catalog = directory/'topic-catalog-v37.json'

    def command(args,log):
        remaining = deadline-time.monotonic()
        if remaining <= 0:
            raise TimeoutError('ROUTE_BUDGET_REACHED')
        with log.open('xb') as stream:
            try:
                environment = dict(os.environ)
                if Path(args[0]) == Path(qwen_python):
                    extra = Path(os.environ['PSCRATCH'])/'mesh/qwen-python-packages'
                    environment['PYTHONPATH'] = str(extra)+os.pathsep+str(mesh_source)+os.pathsep+environment.get('PYTHONPATH','')
                    environment.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
                result = subprocess.run(list(map(str,args)),stdout=stream,stderr=subprocess.STDOUT,
                                        timeout=remaining,env=environment)
            except subprocess.TimeoutExpired:
                raise TimeoutError('ROUTE_BUDGET_REACHED') from None
        if result.returncode:
            raise RuntimeError('SEMANTIC_SEARCH_PROCESS_FAILED')

    def progress(**data):
        labels = {'SEMANTIC_TOPIC_SEARCH':'Searching scientific topics',
                  'REFINING_SEARCH':'Refining the literature search',
                  'REVIEWING_TOPIC_ROUTE':'Reviewing scientific relevance'}
        phase = data['phase']
        update_status(directory,run_id=os.environ.get('MERIT_RUN_ID',directory.name),
            state='running',stage=phase.lower(),message=labels[phase],
            progress={'retrieved':0,'reranked':0,'reviewed':0,'accepted':0},
            extra={'route_round':data['round']})

    def retrieve(**data):
        if not catalog.exists():
            command([lit_python,root/'worker/export_topics_v37.py',
                '--service',Path(mesh_source)/'scripts/61_mesh_literature_service.py',
                '--derived',derived,'--router',router,'--output',catalog],directory/'topic-catalog.log')
        folder = data['run_dir']
        save(folder/'semantic-request.json',{'goal':goal,'queries':data['queries']})
        command([qwen_python,root/'worker/semantic_topics_v37.py','--catalog',catalog,
            '--request',folder/'semantic-request.json','--output',folder/'semantic-result.json',
            '--cache',os.environ.get('MERIT_TOPIC_VECTOR_CACHE',str(directory/'topic-vector-cache')),
            '--model',qwen_model],folder/'qwen-topics.log')
        result = json.loads((folder/'semantic-result.json').read_text())
        provenance = result['provenance']
        proof = provenance['cuda_execution']
        if (result.get('schema') != 'merit-semantic-topics-v37'
                or provenance.get('complete_catalog_searched') is not True
                or proof.get('qwen_cuda_verified') is not True
                or proof.get('model_cuda_memory_bytes',0) < 256*1024*1024):
            raise RuntimeError('QWEN_TOPIC_GPU_EXECUTION_NOT_VERIFIED')
        return result['candidates']

    def review(**data):
        def route_chat(**request):
            request['system_prompt'] += (
                '\nChoose only IDs from the supplied catalog candidates. Topics are broad catalog routes; '
                'judge their relevance to the complete scientific objective, not isolated shared words. '
                'If insufficient, provide up to six revised topic queries in refined_topic_queries. '
                'Keep the scientist\'s entities and constraints unchanged; broaden taxonomy wording only.')
            return chat_fn(**request)
        return reviewer(**data,chat_fn=route_chat)

    return resolve_route(goal=goal,plan=plan,run_dir=directory,retrieve=retrieve,review=review,
                         require_accepted=gate,deadline=deadline,progress=progress)
