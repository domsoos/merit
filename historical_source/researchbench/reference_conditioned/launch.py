#!/usr/bin/env python3
"""Two bounded four-GPU workers for corrected ResearchBench experiments."""
import argparse
import contextlib
import concurrent.futures as futures
import csv
import fcntl
import importlib.util
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from common import *
from meter import OPENER, Router, json_request
from tasks import accepted, embedding_worker, execute, task_path

PLAN = Path('/pscratch/sd/d/domsoos/merit/experiments/mlsys2027/'
            'researchbench-full-20261016T142152Z/experiment-plan-20261016T145318Z')
GENERATION = Path('/pscratch/sd/d/domsoos/merit/hf-judge-cache/'
                 'datasets--ankilok--ResearchBench/snapshots/'
                 'fed60388d4e7b45dd383931724b74da9a8f14b35/generation/generation.jsonl')
SOURCE = Path(__file__).resolve().parent


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def csv_export(path,records):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    if not records:return
    fields=sorted(set().union(*(r.keys() for r in records)))
    tmp=path.with_name(path.name+'.tmp-'+secrets.token_hex(6))
    with tmp.open('w',newline='') as f:
        writer=csv.DictWriter(f,fields);writer.writeheader()
        writer.writerows({k:encoded(v).decode() if isinstance(v,(dict,list)) else v
                         for k,v in row.items()} for row in records)
    os.replace(tmp,path)


def copy_source(src, dst):
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '.git'))


def without_options(argv, flags):
    out, i = [], 0
    while i < len(argv):
        if argv[i] in flags:
            i += 2
        else:
            out.append(argv[i])
            i += 1
    return out


def prepare(root):
    os.umask(0o077)
    root = Path(root).resolve()
    require(not root.exists(), 'ROOT_EXISTS; use its start/status commands, or choose a new version')
    old = PLAN / 'analysis/rb-production-v138'
    oldcfg = load(old / 'config.json')
    repo = Path.home() / 'merit'
    worklist = list(csv.DictReader((PLAN/'worklist.csv').open()))
    generation = rows(GENERATION)
    require(len(generation) == len(worklist) == 1367, 'EXPECTED_1367_GENERATION_ROWS')
    reference = {r['sample_id']: r for r in generation}
    require(len(reference) == 1367 and set(reference) == {r['sample_id'] for r in worklist}, 'GENERATION_COHORT_DIFFERS')
    for w in worklist:
        require(sha(w['request_path']) == w['request_sha256'], 'OLD_REQUEST_HASH_DIFFERS')
        require(' '.join(load(w['request_path'])['goal'].split()) ==
                ' '.join(reference[w['sample_id']]['research_question'].split()), 'QUESTION_BINDING_DIFFERS')
        native_request(reference[w['sample_id']])
    root.mkdir(mode=0o700)
    (root/'tooling').mkdir()
    for name in ('common.py','meter.py','tasks.py','launch.py','test_contracts.py'):
        shutil.copy2(SOURCE/name, root/'tooling'/name)
    copy_source(old/'official', root/'official')
    copy_source(repo/'src/merit', root/'repository/src/merit')
    (root/'repository/scripts/runners').mkdir(parents=True)
    sys.path.insert(0, str(repo/'src'))
    from merit.adapters.config import resolve_runner
    from merit.adapters.registry import SPECS
    commands = {}
    limits = {'direct': ['--max-tokens','3072'],
              'cosci': ['--wall-clock','600','--concurrency','1','--max-ideas','4']}
    origin = {'production_config': str(old/'config.json'), 'production_config_sha': sha(old/'config.json'),
              'worklist_sha': sha(PLAN/'worklist.csv'), 'sources': {}}
    baseline=PLAN/'analysis/rb-full-subtasks-v137'
    if (baseline/'baseline-config.json').is_file():
        bc=load(baseline/'baseline-config.json')
        require(sha(bc['data'])==sha(oldcfg['data']['retrieve']),'HISTORICAL_BM25_COHORT_DIFFERS')
        (root/'historical-baseline').mkdir()
        for name in ('baseline-config.json','bm25-predictions.jsonl','bm25-official-scores.json','bm25-resources.csv'):
            src=baseline/name
            require(src.is_file(),'HISTORICAL_BM25_EXPORT_MISSING')
            shutil.copy2(src,root/'historical-baseline'/name)
            origin['sources'][str(src)]=sha(src)
    for system in ('direct', 'cosci'):
        argv = shlex.split(resolve_runner(system, SPECS[system].runner_env) or '')
        require(len(argv)>1 and Path(argv[1]).is_file(), 'NATIVE_RUNNER_UNRESOLVED_'+system)
        destination = root/'repository/scripts/runners'/Path(argv[1]).name
        shutil.copy2(argv[1], destination)
        origin['sources'][str(Path(argv[1]).resolve())] = sha(argv[1])
        argv[1] = str(destination)
        flags = {'--base-url','--model','--request','--output-dir'} | set(limits[system][::2])
        commands[system] = without_options(argv, flags) + limits[system]
    repair = repo/'staging/rb-sakana-v125'
    repair_cfg = load(repair/'config.json')
    repaired = root/'repair'
    repaired.mkdir()
    for name in ('native.py','saved_csv.py'):
        shutil.copy2(repair/name, repaired/name)
    repair_cfg['repository'] = str(root/'repository')
    for system in ('robin','sakana'):
        src = Path(repair_cfg['engines'][system])
        dest = repaired/(system+'-engine.py')
        shutil.copy2(src, dest)
        origin['sources'][str(src)] = sha(src)
        repair_cfg['engines'][system] = str(dest)
        binding = repair_cfg['bindings'][system]
        require(sha(binding['runner']) == binding['runner_sha256'], 'NATIVE_RUNNER_CHANGED_'+system)
        dest_runner = root/'repository/scripts/runners'/Path(binding['runner']).name
        shutil.copy2(binding['runner'], dest_runner)
        binding['runner'] = str(dest_runner)
        binding['runner_sha256'] = sha(dest_runner)
        flags = {'--base-url','--model','--request','--output-dir'}
        rest = without_options(binding['argv'][2:], flags)
        commands[system] = [binding['python'], '-B', str(repaired/'native.py'),
                            '--config', str(repaired/'config.json'), '--system',system,'--'] + rest
    repair_cfg['pins'] = {str(p):sha(p) for p in list(repaired.glob('*.py'))
                          +list((root/'repository').rglob('*.py'))}
    save(repaired/'config.json', repair_cfg)
    data = {}
    for task in ('retrieve','ranking','generation'):
        src = GENERATION if task=='generation' else Path(oldcfg['data'][task])
        dst = root/'data'/(task+'.jsonl')
        dst.parent.mkdir(exist_ok=True)
        shutil.copy2(src, dst)
        data[task] = str(dst)
        origin['sources'][str(src)] = sha(src)
    require(len(rows(data['retrieve'])) == 1367 and len(rows(data['ranking']))==1323, 'FULL_SUBTASK_COHORT_REQUIRED')
    for row in rows(data['retrieve']):
        retrieve_view(row)
    request_hashes = {}
    for row in generation:
        p = root/'requests'/(ident(row['sample_id'])+'.json')
        save(p, native_request(row))
        request_hashes[row['sample_id']] = sha(p)
    judge = load(PLAN/'analysis/eval-v127/config.json')
    cfg = {'protocol': PROTOCOL, 'data': data, 'commands': commands,
           'request_hashes': request_hashes, 'profile': oldcfg['profile'],
           'model_python': oldcfg['profile']['MERIT_VLLM_VENV']+'/bin/python',
           'core_python': '/pscratch/sd/d/domsoos/merit/envs/core/bin/python',
           'embedding_model': oldcfg['embedding_model'], 'encoder_extra': oldcfg.get('encoder_extra'),
           'encoder_python': oldcfg['encoder_python'], 'embedding_batch_size': 8,
           'embedding_max_length': 8192,
           'ranking_instruction': 'Given a scientific research question, retrieve hypotheses that directly address it.',
           'retrieval_instruction': 'Given a scientific research question, retrieve papers whose findings or mechanisms can inspire a solution.',
           'judge_model_path': judge['model_path'], 'judge_model_revision': judge['model_revision'],
           'judge_model_name': 'merit-qwen3-32b-judge', 'max_task_attempts': 3,
           'task_timeouts': {'direct':1000,'cosci':1100,'robin':1450,'sakana':5400},
           'input_policy': 'Question plus all supplied gold title/abstracts. No survey or reasons. Same canonical goal for every native system.',
           'retrieval_policy': 'Pinned official window15/keep3/two-round Glimmer; no background; preserve underfilling and report it.',
           'ranking_policy': 'Semantic relevance/BM25 comparators, official both-order scorer. No new ROBIN run.',
           'origin': origin}
    cfg['pins'] = {str(p):sha(p) for tree in ('tooling','repository','official','repair','data')
                   for p in (root/tree).rglob('*') if p.is_file()}
    for key in ('MERIT_MODEL_PATH',):
        for name in ('config.json','generation_config.json','chat_template.jinja','model.safetensors.index.json'):
            p = Path(cfg['profile'][key])/name
            if p.is_file():cfg['pins'][str(p)] = sha(p)
    p = Path(cfg['embedding_model'])/'config.json'
    cfg['pins'][str(p)] = sha(p)
    save(root/'config.json', cfg)
    save(root/'settings.json', {'task_workers':64, 'client_limit_per_node':128,
         'server_max_seqs':64, 'max_num_batched_tokens':16384, 'tensor_parallel':2,
         'allocation_minutes':120, 'admit_minutes':85, 'drain_until_minutes':112,
         'max_campaign_hours':24, 'max_allocations_per_slot':12,
         'note':'Service settings read at each allocation. At most two nodes/eight GPUs. Scientific parameters are frozen in config.json.'})
    cp = subprocess.run([cfg['core_python'],'-B',str(root/'tooling/test_contracts.py')],
                        cwd=str(root/'tooling'), capture_output=True, text=True)
    (root/'preflight-tests.log').write_text(cp.stdout+cp.stderr)
    require(cp.returncode==0, 'CPU_CONTRACT_TESTS_FAILED; see preflight-tests.log')
    prompt_contract(root, cfg)
    bm25_ranking(root, cfg)
    print('PREPARED',root,'MODEL_CALLS=0; GPU_ALLOCATIONS=0',flush=True)
    print('START:',shlex.join([cfg['core_python'],'-B',str(root/'tooling/launch.py'),'start','--root',str(root)]))


def prompt_contract(root, cfg):
    # Run actual prompt builders from the frozen source, on CPU, with no model.
    modules = {}
    for system in ('robin','sakana'):
        source = root/'repository/src/merit/backends'/system/'prompts.py'
        spec = importlib.util.spec_from_file_location('frozen_'+system+'147',source)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        modules[system] = module
    script = Path(cfg['commands']['direct'][1])
    spec = importlib.util.spec_from_file_location('frozen_direct147', script)
    direct = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(direct)
    proof = []
    for row in rows(cfg['data']['generation']):
        request = load(root/'requests'/(ident(row['sample_id'])+'.json'))
        view = generation_view(row)
        fragments = [view['research_question']] + [p[k] for p in view['inspirations'] for k in ('title','abstract')]
        prompts = [direct.build_user_prompt(request), modules['robin'].build_generation_prompt(request),
                   '\n'.join(m['content'] for m in modules['sakana'].draft_messages(request,2))]
        require(all(all(f in prompt for f in fragments) for prompt in prompts), 'PROMPT_DROPS_ALLOWED_INPUT')
        proof.append({'sample_id':row['sample_id'], 'request_sha':digest(request),
                      'scientific_input_sha':digest(view), 'prompt_sha':[digest(p) for p in prompts]})
    save(root/'input-contracts.json', {'n':len(proof), 'direct_robin_sakana_actual_builders':True,
         'cosci_binding':'goal passed as run argument, checked again on first actual outbound request',
         'records':proof})


def bm25_ranking(root, cfg):
    sys.path.insert(0, str(root/'official'))
    from researchbench.ranking import run_ranking_record, score_ranking
    from researchbench.prompts import ranking_prompt
    predictions = []
    started = time.monotonic()
    for row in rows(cfg['data']['ranking']):
        texts = sorted(set([row['gold_hypothesis']]+row['fake_negative_hypotheses']+row['model_negative_hypotheses']),key=digest)
        scores = bm25_scores(row['research_question'], texts)
        predictions.append(ranking_prediction(row,texts,scores,run_ranking_record,ranking_prompt))
    save(root/'bm25-ranking-predictions.json',predictions)
    save(root/'bm25-ranking-score.json',score_ranking(predictions))
    save(root/'bm25-ranking-resources.json',{'cpu_wall_seconds':time.monotonic()-started,
         'llm_calls':0,'gpu_hours':0,'questions':len(predictions)})


def verify(root, cfg):
    for p,h in cfg['pins'].items():
        require(sha(p)==h, 'FROZEN_SOURCE_OR_DATA_CHANGED: '+p)
    for sample_id,h in cfg['request_hashes'].items():
        require(sha(root/'requests'/(ident(sample_id)+'.json'))==h, 'FROZEN_REQUEST_CHANGED')


def cache_env(root):
    env = dict(os.environ, HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
               PYTHONDONTWRITEBYTECODE='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1',
               TOKENIZERS_PARALLELISM='false')
    names = {'TMPDIR':'tmp','TMP':'tmp','TEMP':'tmp','XDG_CACHE_HOME':'cache',
             'XDG_CONFIG_HOME':'config','VLLM_CACHE_ROOT':'cache/vllm',
             'VLLM_CONFIG_ROOT':'config/vllm','VLLM_RPC_BASE_PATH':'tmp',
             'TORCH_HOME':'cache/torch','TORCHINDUCTOR_CACHE_DIR':'cache/inductor',
             'TORCH_EXTENSIONS_DIR':'cache/extensions','TRITON_CACHE_DIR':'cache/triton',
             'CUDA_CACHE_PATH':'cache/cuda','HF_HOME':'cache/hf',
             'HF_HUB_CACHE':'cache/hf/hub','HUGGINGFACE_HUB_CACHE':'cache/hf/hub',
             'HF_MODULES_CACHE':'cache/hf/modules','HF_XET_CACHE':'cache/hf/xet',
             'TRANSFORMERS_CACHE':'cache/hf/transformers','FLASHINFER_WORKSPACE_BASE':'cache/flashinfer',
             'VLLM_FLASHINFER_AUTOTUNE_CACHE_DIR':'cache/flashinfer-tune','VLLM_ASSETS_CACHE':'cache/assets'}
    for name,rel in names.items():
        path=root/rel;path.mkdir(parents=True,exist_ok=True);env[name]=str(path)
    return env


def port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]


def stop_process(process):
    if process.poll() is None:
        os.killpg(process.pid,signal.SIGTERM)
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid,signal.SIGKILL)
            process.wait()


def start_servers(root,cfg,settings,folder,local,judge=False):
    visible=os.environ.get('CUDA_VISIBLE_DEVICES','').split(',')
    require(len(visible)==4 and all(visible),'EXPECTED_FOUR_ALLOCATED_GPUS')
    tp=2 if judge else settings['tensor_parallel']
    require(tp in (1,2),'TP_MUST_BE_ONE_OR_TWO')
    model=cfg['judge_model_path'] if judge else cfg['profile']['MERIT_MODEL_PATH']
    name=cfg['judge_model_name'] if judge else cfg['profile']['MERIT_SERVED_MODEL']
    context=16384 if judge else int(cfg['profile']['MERIT_MAX_MODEL_LEN'])
    servers,logs=[],[]
    try:
        for i in range(4//tp):
            p=port();endpoint={'base':f'http://127.0.0.1:{p}/v1','key':secrets.token_urlsafe(24)}
            env=cache_env(local/f'server-{i}')
            env.update(CUDA_VISIBLE_DEVICES=','.join(visible[i*tp:(i+1)*tp]),PYTHONPATH='')
            argv=[cfg['model_python'],'-m','vllm.entrypoints.openai.api_server','--model',model,
                  '--served-model-name',name,'--host','127.0.0.1','--port',str(p),'--api-key',endpoint['key'],
                  '--tensor-parallel-size',str(tp),'--dtype','bfloat16','--max-model-len',str(context),
                  '--max-num-seqs',str(settings['server_max_seqs']),
                  '--max-num-batched-tokens',str(settings['max_num_batched_tokens']),
                  '--gpu-memory-utilization',cfg['profile']['MERIT_GPU_MEMORY_UTILIZATION'],
                  '--enforce-eager','--generation-config','vllm' if judge else 'auto']
            if not judge:
                argv+=['--model-impl','vllm','--language-model-only','--skip-mm-profiling',
                       '--enable-auto-tool-choice','--tool-call-parser','muse_glimmer',
                       '--reasoning-parser','muse_glimmer','--chat-template',model+'/chat_template.jinja']
            log=(folder/f'vllm-{i}.log').open('a');logs.append(log)
            process=subprocess.Popen(argv,env=env,cwd=str(local/f'server-{i}'),stdout=log,
                                     stderr=subprocess.STDOUT,start_new_session=True)
            servers.append((process,endpoint))
            save(folder/f'server-{i}.json',{'replica':i,'tp':tp,'model':model,'context':context,
                 'visible_devices':env['CUDA_VISIBLE_DEVICES'],'settings':settings,
                 'started_utc':time.time(),'job_id':os.environ['SLURM_JOB_ID']})
        startup=time.monotonic()
        while time.monotonic()-startup<1200:
            require(all(p.poll() is None for p,_ in servers),'MODEL_SERVER_DIED; see vllm logs')
            ready=0
            for _,e in servers:
                try:
                    ready+=any(m.get('id')==name for m in json_request(e['base']+'/models',key=e['key'],timeout=2).get('data',[]))
                except Exception:
                    pass
            if ready==len(servers):
                save(folder/'ready.json',{'startup_seconds':time.monotonic()-startup,'utc':time.time()})
                return servers,logs,name,context
            print('SERVERS_READY',ready,'/',len(servers),flush=True)
            time.sleep(5)
        raise RuntimeError('SERVER_STARTUP_TIMEOUT')
    except BaseException:
        for p,_ in servers:stop_process(p)
        for log in logs:log.close()
        raise


def pending(root,cfg,configuration,slot,judge=False):
    generation=rows(cfg['data']['generation'])
    # Stable content hash distributes disciplines without using answers.
    generation.sort(key=lambda r:ident(r['sample_id']))
    assigned=[r for i,r in enumerate(generation) if i%2==slot]
    todo=[]
    if judge:
        sys.path.insert(0,str(root/'official'))
        from researchbench.prompts import generation_score_prompt
        for row in assigned:
            for system in SYSTEMS:
                source=accepted(root,'gen-'+system,row,configuration)
                require(source is not None,'CANNOT_JUDGE_MISSING_NATIVE_OUTPUT')
                item={'sample_id':row['sample_id']+'::'+system,'original_sample_id':row['sample_id'],
                      'system':system,'source_result_sha256':source['result_sha256'],
                      'prompt':generation_score_prompt(source['final_hypothesis'],row['gold_hypothesis'],
                                                     row.get('gold_key_points') or row['gold_hypothesis'])}
                if not accepted(root,'judge',item,configuration):todo.append(('judge',item))
    else:
        for row in assigned:
            for system in ('sakana','robin','cosci','direct'):
                if not accepted(root,'gen-'+system,row,configuration):todo.append(('gen-'+system,row))
        retrieval=rows(cfg['data']['retrieve']);retrieval.sort(key=lambda r:ident(r['sample_id']))
        retrieve=[('official-retrieve',r) for i,r in enumerate(retrieval)
                  if i%2==slot and not accepted(root,'official-retrieve',r,configuration)]
        # Interleave one retrieval task per four generation tasks.
        merged=[]
        for i in range(max(len(todo),len(retrieve)*4)):
            if i<len(todo):merged.append(todo[i])
            if i%4==0 and i//4<len(retrieve):merged.append(retrieve[i//4])
        todo=merged
    return todo


def run_tasks(root,cfg,configuration,slot,router,settings,end,judge=False):
    todo=pending(root,cfg,configuration,slot,judge)
    require(todo,'NO_PENDING_TASKS')
    runnable=[]
    for kind,row in todo:
        attempts=list(task_path(root,kind,row['sample_id']).glob('attempt-*'))
        if len(attempts)<cfg['max_task_attempts']:runnable.append((kind,row))
    require(runnable,'RETRIES_EXHAUSTED; inspect task attempts instead of allocating again')
    canary=[]
    for kind,row in runnable:
        if kind not in {k for k,_ in canary}:canary.append((kind,row))
        if len(canary)==(1 if judge else 5):break
    # First wave verifies actual native execution; accepted canaries are retained.
    proof=root/('judge-canary' if judge else 'native-canary')/f'slot-{slot}.json'
    if not proof.exists():
        with futures.ThreadPoolExecutor(max_workers=5) as pool:
            jobs=[pool.submit(execute,root,cfg,configuration,k,r,router,end) for k,r in canary]
            require(all(f.result() for f in jobs),'CANARY_FAILED; bulk not started, inspect attempts')
        save(proof,{'configuration':configuration,'utc':time.time(),'job_id':os.environ['SLURM_JOB_ID']})
        print('CANARY_PASSED',slot,flush=True)
    pilot_receipt=root/'pilot'/f'slot-{slot}.json'
    if not judge and not pilot_receipt.exists():
        streaming_pilot(root,router,slot)
    admit_until=min(end-120, time.time()+settings['admit_minutes']*60)
    # Measured startup/canary time counts against the absolute allocation boundary.
    allocation_start=float(os.environ['RB147_ALLOCATION_START'])
    admit_until=min(admit_until,allocation_start+settings['admit_minutes']*60)
    counters={'completed':0,'failed':0,'deferred':0}
    lock=threading.Lock()

    def one(task):
        kind,row=task
        if time.time()>=admit_until or router.failed:
            with lock:counters['deferred']+=1
            return
        ok=execute(root,cfg,configuration,kind,row,router,end)
        with lock:counters['completed' if ok else 'failed']+=1

    with futures.ThreadPoolExecutor(max_workers=settings['task_workers']) as pool:
        jobs=[pool.submit(one,t) for t in runnable]
        while any(not f.done() for f in jobs):
            save(root/f'live-slot-{slot}.json',{'utc':time.time(),'job_id':os.environ['SLURM_JOB_ID'],
                 'phase':'judge' if judge else 'generation-retrieval', 'counters':counters,
                 'provider_responses':router.new_calls,'cache_replays':router.replays,
                 'inflight_per_replica':router.inflight})
            print('PROGRESS',slot,counters,'CALLS',router.new_calls,'REPLAYS',router.replays,flush=True)
            time.sleep(15)
        for f in jobs:f.result()
    require(not router.failed,'MODEL_SERVER_FAILED; workers stopped, inspect vllm logs')


def streaming_pilot(root,router,slot):
    # Fixed representative native requests; every cell runs the same 128 calls.
    # This is replay load, separately charged and never used as scientific output.
    available={}
    for p in (root/'http').glob('gen-*/*/attempt-*/request.json'):
        event=load(p.parent/'usage.json')
        if not event.get('usage_complete'):continue
        system=event['tag'].split('-')[1]
        available.setdefault(system,[]).append((str(p),load(p)))
    require(set(available)==set(SYSTEMS),'PILOT_REQUIRES_REQUESTS_FROM_EVERY_NATIVE_SYSTEM')
    corpus=[]
    for system in SYSTEMS:
        choices=sorted(available[system],key=lambda x:digest(x[1]))[:8]
        for i in range(32):corpus.append(choices[i%len(choices)])
    folder=root/'pilot'/f'slot-{slot}-job-{os.environ["SLURM_JOB_ID"]}'
    folder.mkdir(parents=True,exist_ok=True)
    save(folder/'corpus.json',{'requests':[{'source':p,'payload_sha':digest(b)} for p,b in corpus],
         'same_128_calls_each_cell':True,'cell_order':[16,32,64,128],
         'per_node_concurrency':True,'global_budget_if_both_nodes_match':[32,64,128,256],
         'cache_state':'warm service; prefix caches not reset; cell order fixed',
         'limitations':'One pilot repetition, independently timed nodes. No claimed synchronized global scaling curve.'})
    reports=[]
    for concurrency in (16,32,64,128):
        require(time.time()<router.end-1200,'PILOT_TOO_LATE_IN_ALLOCATION')
        require(concurrency<=load(root/'settings.json')['client_limit_per_node'],'PILOT_EXCEEDS_ROUTER_LIMIT')
        started=time.time()
        def call(item):
            i,(source,payload)=item
            body=dict(payload,stream=True)
            body['stream_options']={'include_usage':True}
            tag=f'pilot-j{os.environ["SLURM_JOB_ID"]}-s{slot}-c{concurrency}-{i}'
            req=urllib.request.Request(router.base+'/'+tag+'/v1/chat/completions',data=encoded(body),
                headers={'Content-Type':'application/json','Authorization':'Bearer merit-local'})
            try:
                with OPENER.open(req,timeout=1800) as response:
                    while response.read(65536):pass
                return True
            except Exception:
                return False
        import urllib.request
        with futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
            list(pool.map(call,enumerate(corpus)))
        elapsed=time.time()-started
        events=[load(p) for p in (root/'http').glob(f'pilot-j{os.environ["SLURM_JOB_ID"]}-s{slot}-c{concurrency}-*/*/attempt-*/usage.json')]
        valid=[e for e in events if e.get('usage_complete') and e.get('finish_reason')=='stop']
        quantile=lambda values,q: sorted(values)[min(len(values)-1,int((len(values)-1)*q))] if values else None
        ttft=[e['ttft_seconds'] for e in valid if e.get('ttft_seconds') is not None]
        latency=[e['seconds']+e['queue_seconds'] for e in valid]
        result={'concurrency_per_node':concurrency,'attempts':len(events),'stop_responses':len(valid),
            'unknown_usage_attempts':sum(not e.get('usage_complete') for e in events),
            'cell_seconds':elapsed,'all_known_output_tokens_per_second':sum(e.get('completion_tokens') or 0 for e in events)/elapsed,
            'stop_response_output_tokens_per_second':sum(e['completion_tokens'] for e in valid)/elapsed,
            'request_rate':len(valid)/elapsed,'ttft_p50':quantile(ttft,.5),'ttft_p95':quantile(ttft,.95),
            'latency_p50':quantile(latency,.5),'latency_p95':quantile(latency,.95)}
        reports.append(result);save(folder/'results.json',reports)
        print('STREAM_PILOT',json.dumps(result),flush=True)
    save(root/'pilot'/f'slot-{slot}.json',{'job_id':os.environ['SLURM_JOB_ID'],'results':reports})


def telemetry(folder,servers,stop,router):
    while not stop.is_set():
        if any(p.poll() is not None for p,_ in servers):
            router.failed=True;router.end=time.time()
            with router.lock:processes=list(router.native_processes)
            for process in processes:
                try:os.killpg(process.pid,signal.SIGTERM)
                except ProcessLookupError:pass
            time.sleep(3)
            for process in processes:
                if process.returncode is None:
                    try:os.killpg(process.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
            save(folder/'server-failure.json',{'utc':time.time(),'exit_codes':[p.poll() for p,_ in servers]})
            return
        stamp=str(time.time_ns())
        for i,(_,e) in enumerate(servers):
            try:
                req=urllib.request.Request(e['base'].removesuffix('/v1')+'/metrics',
                    headers={'Authorization':'Bearer '+e['key']})
                with OPENER.open(req,timeout=3) as response:
                    path=folder/'metrics'/f'{stamp}-{i}.prom';path.parent.mkdir(exist_ok=True)
                    path.write_bytes(response.read())
            except Exception as error:
                with (folder/'metrics-errors.jsonl').open('ab') as f:
                    f.write(encoded({'utc':time.time(),'replica':i,'error':type(error).__name__})+b'\n')
        result=subprocess.run(['nvidia-smi','--query-gpu=timestamp,index,utilization.gpu,memory.used,power.draw',
                               '--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=10)
        with (folder/'gpu.csv').open('a') as f:f.write(result.stdout)
        if result.returncode:
            save(folder/'gpu-telemetry-error.json',{'utc':time.time(),'stderr':result.stderr[-1000:]})
        stop.wait(15)


def node(root,slot):
    root=Path(root).resolve();cfg=load(root/'config.json');configuration=sha(root/'config.json')
    verify(root,cfg)
    require(os.environ.get('SLURM_JOB_ID'),'RUN_INSIDE_SRUN')
    settings=load(root/'settings.json')
    require(1<=settings['client_limit_per_node']<=512 and 1<=settings['task_workers']<=128,'INVALID_CONCURRENCY_LIMIT')
    start=time.time()
    wall_minutes=int(os.environ.get('RB147_WALL_MINUTES',settings['allocation_minutes']))
    end=min(start+min(settings['drain_until_minutes'],wall_minutes-8)*60,
            float(os.environ.get('RB147_CAMPAIGN_DEADLINE','inf'))-60)
    require(end-start>1200,'INSUFFICIENT_TIME_LEFT_IN_CAMPAIGN; release allocation')
    os.environ['RB147_ALLOCATION_START']=str(start)
    folder=root/'allocations'/os.environ['SLURM_JOB_ID'];folder.mkdir(parents=True,exist_ok=True)
    save(folder/'allocation.json',{'job_id':os.environ['SLURM_JOB_ID'],'slot':slot,'node':os.uname().nodename,
         'gpus':4,'start_utc':start,'settings':settings})
    inventory=subprocess.run(['nvidia-smi','--query-gpu=name,uuid,driver_version,memory.total',
        '--format=csv'],capture_output=True,text=True,timeout=20)
    (folder/'hardware-inventory.txt').write_text(inventory.stdout+inventory.stderr)
    software=subprocess.run([cfg['model_python'],'-c',
        'import importlib.metadata,json,sys; print(json.dumps({"python":sys.version,"packages":{p:importlib.metadata.version(p) for p in ["vllm","torch","transformers"]}}))'],
        capture_output=True,text=True,timeout=60,env=dict(os.environ,PYTHONPATH=''))
    (folder/'software-inventory.txt').write_text(software.stdout+software.stderr)
    local=Path(tempfile.mkdtemp(prefix='rb147-'+os.environ['SLURM_JOB_ID']+'-',dir='/tmp'))
    visible=os.environ.get('CUDA_VISIBLE_DEVICES','').split(',')
    require(len(visible)==4,'FOUR_GPUS_REQUIRED')
    # Finish the inexpensive ranking/retrieval encoder baselines before Glimmer.
    embedding=[];logs=[]
    for i in range(4):
        shard=slot*4+i
        needed=any(n%8==shard and not accepted(root,'semantic-'+task,r,configuration)
                   for task in ('ranking','retrieve') for n,r in enumerate(rows(cfg['data'][task])))
        if not needed:continue
        env=cache_env(local/f'encoder-{i}');env.update(CUDA_VISIBLE_DEVICES=visible[i],PYTHONPATH='')
        log=(folder/f'encoder-{i}.log').open('a');logs.append(log)
        embedding.append(subprocess.Popen([cfg['encoder_python'],'-u','-B',str(root/'tooling/launch.py'),
            'embedding','--root',str(root),'--slot',str(shard)],env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True))
    try:
        while any(p.poll() is None for p in embedding):
            require(time.time()<end-1200,'ENCODER_PHASE_EXCEEDED_WAVE_BUDGET')
            print('ENCODERS_RUNNING',slot,flush=True);time.sleep(15)
        require(all(p.returncode==0 for p in embedding),'ENCODER_FAILED; inspect encoder logs')
    finally:
        for p in embedding:stop_process(p)
        for log in logs:log.close()
    gen_todo=pending(root,cfg,configuration,slot)
    judge=not gen_todo
    todo=pending(root,cfg,configuration,slot,judge)
    if not todo:return 0
    require(any(len(list(task_path(root,k,r['sample_id']).glob('attempt-*')))<cfg['max_task_attempts']
                for k,r in todo),'RETRY_LIMIT_REACHED; NO_SERVER_LAUNCH')
    servers,logs,name,context=start_servers(root,cfg,settings,folder,local,judge)
    router=Router(root,[e for _,e in servers],configuration,
                  settings['client_limit_per_node'],end,name,context)
    stop=threading.Event();thread=threading.Thread(target=telemetry,args=(folder,servers,stop,router),daemon=True);thread.start()
    try:
        run_tasks(root,cfg,configuration,slot,router,settings,end,judge)
    finally:
        stop.set();thread.join(timeout=25);router.close()
        for p,_ in servers:stop_process(p)
        for log in logs:log.close()
        save(folder/'ended.json',{'utc':time.time(),'provider_responses':router.new_calls,'replays':router.replays})
    return 75 if pending(root,cfg,configuration,slot,judge) or not judge else 0


def start(root):
    root=Path(root).resolve();cfg=load(root/'config.json');verify(root,cfg)
    session='merit-rb147-'+digest(str(root))[:6]
    if subprocess.run(['tmux','has-session','-t',session],capture_output=True).returncode==0:
        print('ALREADY_RUNNING; tmux attach -t',session);return
    save(root/'campaign-start.json',{'utc':time.time(),'session':session,'max_nodes':2,'max_gpus':8})
    command=[cfg['core_python'],'-u','-B',str(root/'tooling/launch.py'),'controller','--root',str(root)]
    subprocess.run(['tmux','new-session','-d','-s',session,'-n','slot0']+command+['--slot','0'],check=True)
    subprocess.run(['tmux','new-window','-d','-t',session,'-n','slot1']+command+['--slot','1'],check=True)
    print('STARTED_CONTROLLER_SESSIONS',session,'; allocations require returned Slurm logs to verify')
    print('tmux attach -t',session)


def controller(root,slot):
    root=Path(root).resolve();cfg=load(root/'config.json');configuration=sha(root/'config.json')
    require(os.isatty(0),'CONTROLLER_REQUIRES_REAL_TMUX_PTY')
    with (root/f'controller-{slot}.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        name='rb147-'+digest(str(root))[:6]+'-'+str(slot)
        campaign_start=load(root/'campaign-start.json')['utc']
        for wave in range(load(root/'settings.json')['max_allocations_per_slot']):
            settings=load(root/'settings.json')
            if time.time()-campaign_start>=settings['max_campaign_hours']*3600:break
            campaign_deadline=campaign_start+settings['max_campaign_hours']*3600
            remaining_minutes=int((campaign_deadline-time.time())/60)
            if remaining_minutes<30:break
            wall_minutes=min(settings['allocation_minutes'],remaining_minutes)
            todo=pending(root,cfg,configuration,slot)
            if not todo:todo=pending(root,cfg,configuration,slot,True)
            if not todo:
                print('SLOT_COMPLETE',slot,flush=True);return
            require(any(len(list(task_path(root,k,r['sample_id']).glob('attempt-*')))<cfg['max_task_attempts']
                        for k,r in todo),'TASK_RETRIES_EXHAUSTED; INSPECT_FAILURES')
            queue=subprocess.run(['squeue','-h','-u',os.environ['USER'],'-n',name,'-o','%i %T'],capture_output=True,text=True,check=True)
            for _ in range(24):
                lines=queue.stdout.strip().splitlines()
                if not lines or any(line.split()[-1] not in ('COMPLETING','CG') for line in lines):break
                time.sleep(5)
                queue=subprocess.run(['squeue','-h','-u',os.environ['USER'],'-n',name,'-o','%i %T'],capture_output=True,text=True,check=True)
            require(not queue.stdout.strip(),'EXISTING_ALLOCATION_OR_UNKNOWN_PREVIOUS_OUTCOME; do not duplicate')
            argv=['salloc','--account=m5216_g','--constraint=gpu&hbm80g','--qos=interactive',
                  '--nodes=1','--ntasks=1','--cpus-per-task=128','--gpus=4',
                  '--time='+str(wall_minutes),'--job-name='+name,
                  'srun','--exact','--nodes=1','--ntasks=1','--cpus-per-task=128','--gpus-per-task=4',
                  cfg['core_python'],'-u','-B',str(root/'tooling/launch.py'),'node','--root',str(root),'--slot',str(slot)]
            logpath=root/f'slot-{slot}-wave-{time.time_ns()}.log'
            save(root/f'submission-slot-{slot}.json',{'utc':time.time(),'wave':wave,'argv':argv,'log':str(logpath)})
            print('ALLOCATION_REQUEST',slot,wave,'LOG',logpath,flush=True)
            with logpath.open('a') as log:
                env=dict(os.environ,RB147_WALL_MINUTES=str(wall_minutes),
                         RB147_CAMPAIGN_DEADLINE=str(campaign_deadline))
                rc=subprocess.run(argv,env=env,stdout=log,stderr=subprocess.STDOUT).returncode
            print('WAVE_ENDED',slot,wave,'RC',rc,flush=True)
            try:
                report_path=root/f'wave-report-slot-{slot}.txt'
                with report_path.open('w') as stream,contextlib.redirect_stdout(stream):status(root)
            except Exception as error:
                print('REPORT_REFRESH_FAILED',type(error).__name__,str(error)[:300],flush=True)
            if rc not in (0,75):
                print('STOPPED_ON_ERROR; inspect',logpath,flush=True);return
        print('CONTROLLER_BUDGET_ENDED',slot,flush=True)


def status(root):
    root=Path(root).resolve();cfg=load(root/'config.json');configuration=sha(root/'config.json')
    report={'protocol':cfg['protocol'],'generation':{},'retrieval':{},'ranking':{},'judge':{}}
    generation=rows(cfg['data']['generation'])
    for system in SYSTEMS:
        report['generation'][system]=sum(accepted(root,'gen-'+system,r,configuration) is not None for r in generation)
    for kind,task in [('official-retrieve','retrieve'),('semantic-retrieve','retrieve'),('semantic-ranking','ranking')]:
        n=sum(accepted(root,kind,r,configuration) is not None for r in rows(cfg['data'][task]))
        report['retrieval' if task=='retrieve' else 'ranking'][kind]=n
    for slot in (0,1):
        path=root/f'live-slot-{slot}.json'
        if path.exists():report[f'slot{slot}']=load(path)
    events=[load(p) for p in (root/'http').glob('*/*/attempt-*/usage.json')]
    provider=[e for e in events if e.get('provider_started')]
    known=[e for e in provider if e.get('usage_complete')]
    elapsed=max([e.get('end_utc',e.get('start_utc',0)) for e in provider],default=0)-min([e.get('start_utc',time.time()) for e in provider],default=0)
    report['usage']={'provider_attempts':len(provider),'unknown_usage_attempts':len(provider)-len(known),
         'known_prompt_tokens':sum(e['prompt_tokens'] for e in known),
         'known_completion_tokens':sum(e['completion_tokens'] for e in known),
         'campaign_output_tokens_per_second_including_idle':sum(e['completion_tokens'] for e in known)/elapsed if elapsed>0 else None,
         'nonstream_ttft':'unavailable; use stream pilot for TTFT',
         'totals_are_lower_bounds':len(provider)!=len(known)}
    csv_export(root/'reports/request-attempts.csv',events)
    service_groups={}
    for event in provider:
        service_groups.setdefault((event['job_id'],event['replica']),[]).append(event)
    service=[]
    for (job,replica),values in service_groups.items():
        known_group=[e for e in values if e.get('usage_complete')]
        begin=min(e['start_utc'] for e in values)
        finish=max(e.get('end_utc',e['start_utc']) for e in values)
        elapsed=finish-begin
        quantile=lambda numbers,q:sorted(numbers)[min(len(numbers)-1,int((len(numbers)-1)*q))] if numbers else None
        latency=[e['seconds']+e['queue_seconds'] for e in values if e.get('end_utc')]
        ttft=[e['ttft_seconds'] for e in values if e.get('ttft_seconds') is not None]
        service.append({'job_id':job,'replica':replica,'attempts':len(values),
            'unknown_usage_attempts':len(values)-len(known_group),
            'known_completion_tokens':sum(e['completion_tokens'] for e in known_group),
            'known_prompt_tokens':sum(e['prompt_tokens'] for e in known_group),
            'observed_window_seconds':elapsed,
            'known_output_tokens_per_second':sum(e['completion_tokens'] for e in known_group)/elapsed if elapsed>0 else None,
            'latency_p50':quantile(latency,.5),'latency_p95':quantile(latency,.95),
            'stream_ttft_p50':quantile(ttft,.5),'stream_ttft_p95':quantile(ttft,.95)})
    csv_export(root/'reports/serving-by-job-replica.csv',service)
    embedding_events=[load(p) for p in (root/'tasks').glob('semantic-*/*/attempt-*/usage.json')]
    csv_export(root/'reports/embedding-attempts.csv',embedding_events)
    sys.path.insert(0,str(root/'official'))
    from researchbench.retrieve import score_retrieve
    from researchbench.ranking import score_ranking
    for kind,task in [('official-retrieve','retrieve'),('semantic-retrieve','retrieve'),('semantic-ranking','ranking')]:
        data=rows(cfg['data'][task]);groups={}
        for row in data:
            item=accepted(root,kind,row,configuration)
            if item:
                predictions=item.get('predictions') or {'official-glimmer':item['prediction']}
                for method,pred in predictions.items():groups.setdefault(method,[]).append(pred)
        for method,predictions in groups.items():
            score=score_retrieve(predictions,data) if task=='retrieve' else score_ranking(predictions)
            save(root/'reports'/(kind+'-'+method+'.json'),{'n':len(predictions),'expected':len(data),
                 'coverage_complete':len(predictions)==len(data),'score':score})
    scores={s:[] for s in SYSTEMS};score_lookup={}
    for p in (root/'tasks/judge').glob('*/accepted.json'):
        item=load(p)
        require(item['configuration']==configuration,'JUDGE_BINDING_CHANGED')
        scores[item['system']].append(item['score'])
        score_lookup[(item['sample_id'],item['system'])]=item
    report['judge']={s:{'n':len(v),'mean':sum(v)/len(v) if v else None} for s,v in scores.items()}
    manifest=[];matrix=[]
    by_tag={}
    for event in provider:by_tag.setdefault(event['tag'],[]).append(event)
    for row in generation:
        for system in SYSTEMS:
            item=accepted(root,'gen-'+system,row,configuration)
            calls=by_tag.get('gen-'+system+'-'+ident(row['sample_id']),[])
            known_calls=[e for e in calls if e.get('usage_complete')]
            entry={'sample_id':row['sample_id'],'discipline':row.get('discipline'), 'system':system,
                'protocol':cfg['protocol'],'complete':item is not None,'provider_attempts':len(calls),
                'unknown_usage_attempts':len(calls)-len(known_calls),
                'known_all_attempt_prompt_tokens':sum(e['prompt_tokens'] for e in known_calls) if calls else None,
                'known_all_attempt_completion_tokens':sum(e['completion_tokens'] for e in known_calls) if calls else None}
            if item:
                native=load(item['result_path'])
                entry.update(result_sha256=item['result_sha256'], task_wall_seconds=item['task_wall_seconds'],
                    native_logical_usage=native.get('usage'),
                    selected_process_resources=load(Path(item['attempt_path'])/'attempt.json').get('process_resources'))
                score=score_lookup.get((row['sample_id'],system))
                if score:
                    require(score['source_result_sha256']==item['result_sha256'],'JUDGE_OUTPUT_BINDING_DIFFERS')
                    entry['matched_score']=score['score']
            matrix.append(entry)
            if item:manifest.append({'sample_id':row['sample_id'],'system':system,'protocol':cfg['protocol'],
                'request_sha256':cfg['request_hashes'][row['sample_id']],
                'scientific_input_sha':item['scientific_input_sha'], 'result_path':item['result_path'],
                'result_sha256':item['result_sha256'],'task_wall_seconds':item['task_wall_seconds']})
    save(root/'reports/evaluation-inputs.json',manifest)
    csv_export(root/'reports/generation-per-question.csv',matrix)
    ids={p.parent.name for p in (root/'allocations').glob('*/allocation.json')}
    for log in root.glob('slot-*-wave-*.log'):
        ids.update(re.findall(r'salloc: Granted job allocation (\d+)',log.read_text(errors='replace')))
    ids=sorted(ids)
    if ids:
        sacct=subprocess.run(['sacct','-X','-j',','.join(ids),'--noheader','--parsable2',
            '--format=JobIDRaw,State,ElapsedRaw,AllocTRES,NodeList'],capture_output=True,text=True,timeout=60)
        (root/'reports/allocation-accounting.txt').write_text(sacct.stdout+sacct.stderr)
        records=[]
        for line in sacct.stdout.splitlines():
            parts=line.split('|')
            if len(parts)<5 or parts[0] not in ids:continue
            m=re.search(r'(?:^|,)gres/gpu=(\d+)(?:,|$)',parts[3])
            records.append({'job_id':parts[0],'state':parts[1],'elapsed_seconds':int(parts[2]),
                'alloc_tres':parts[3],'gpu_hours':int(m[1])*int(parts[2])/3600 if m else None})
        report['allocation_accounting']={'records':records,
            'missing_job_ids':sorted(set(ids)-{r['job_id'] for r in records}),
            'known_gpu_hours':sum(r['gpu_hours'] for r in records if r['gpu_hours'] is not None)}
    save(root/'reports/status.json',report)
    print(json.dumps(report,indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('prepare','start','controller','node','embedding','status'))
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--slot',type=int,default=0)
    args=parser.parse_args()
    if args.mode=='prepare':prepare(args.root)
    elif args.mode=='start':start(args.root)
    elif args.mode=='controller':controller(args.root,args.slot)
    elif args.mode=='node':return node(args.root,args.slot)
    elif args.mode=='embedding':embedding_worker(args.root,args.slot)
    elif args.mode=='status':status(args.root)
    return 0


if __name__=='__main__':
    sys.exit(main())
