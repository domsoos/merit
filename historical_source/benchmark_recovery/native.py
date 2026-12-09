"""Isolated native repair: preserve native inputs and durably meter returned usage."""
import argparse, contextlib, copy, hashlib, importlib, importlib.util, json, math
import os, runpy, socket, sys, threading, time, types, urllib.error, urllib.request
from pathlib import Path

METER = None

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def save(path, value):
    path = Path(path)
    temporary = path.with_name(path.name+'.tmp-'+str(os.getpid()))
    with temporary.open('w') as f:
        json.dump(value, f, indent=2, default=str, allow_nan=False)
        f.write('\n'); f.flush(); os.fsync(f.fileno())
    os.replace(temporary, path)

def count(value):
    return int(value) if type(value) in (int, float) and math.isfinite(value) and value >= 0 and int(value) == value else None

def clean(value):
    if isinstance(value,float) and not math.isfinite(value): return None
    if isinstance(value,dict): return {k:clean(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)): return [clean(v) for v in value]
    return value

def escape_invalid(text):
    """Escape only invalid JSON backslash escapes inside quoted strings."""
    output, quoted, index = [], False, 0
    while index < len(text):
        char = text[index]
        if char == '"':
            quoted = not quoted
        if quoted and char == '\\' and index+1 < len(text):
            following = text[index+1]
            if following in '"\\/bfnrtu':
                output.extend((char, following)); index += 2; continue
            output.append('\\\\'); index += 1; continue
        output.append(char); index += 1
    return ''.join(output)

class Meter:
    def __init__(self, output, system):
        self.output, self.system = Path(output), system
        self.output.mkdir(parents=True, exist_ok=True)
        self.rows, self.lock, self.started = [], threading.RLock(), time.monotonic()
        self.clean_exit = False

    def totals(self):
        p = [count(r.get('prompt_tokens')) for r in self.rows]
        c = [count(r.get('completion_tokens')) for r in self.rows]
        unknown = sum(a is None or b is None for a, b in zip(p, c))
        return dict(llm_calls=len(self.rows), prompt_tokens=sum(v or 0 for v in p),
                    completion_tokens=sum(v or 0 for v in c), total_tokens=sum(v or 0 for v in p+c),
                    token_counts_complete=bool(self.rows) and unknown == 0,
                    unknown_usage_attempts=unknown, stage_counts=dict(__import__('collections').Counter(r.get('stage','unknown') for r in self.rows)))

    def flush(self, **extra):
        value = self.totals()
        value.update(system=self.system, process_wall_seconds=time.monotonic()-self.started,
                     all_attempt_usage_confirmed=self.clean_exit and value['token_counts_complete'], **extra)
        save(self.output/'usage-summary.json', value)
        return value

    def add(self, row, request=None, response=None):
        with self.lock:
            ordinal = len(self.rows)+1
            row = clean(dict(row, recorded_unix=time.time(), recording_index=ordinal))
            if request is not None:
                save(self.output/f'call-{ordinal:03d}-request.json', request)
            if response is not None:
                raw = response if isinstance(response, bytes) else json.dumps(response).encode()
                path = self.output/f'call-{ordinal:03d}-response.json'
                with path.open('wb') as f:
                    f.write(raw); f.flush(); os.fsync(f.fileno())
                row.update(response_path=str(path), response_sha256=hashlib.sha256(raw).hexdigest())
            self.rows.append(row)
            with (self.output/'usage-events.jsonl').open('a') as f:
                f.write(json.dumps(row, default=str, allow_nan=False)+'\n'); f.flush(); os.fsync(f.fileno())
            self.flush()

    def repair(self, original, repaired, parser):
        event = dict(parser=parser, original_sha256=hashlib.sha256(original.encode()).hexdigest(),
                     repaired_sha256=hashlib.sha256(repaired.encode()).hexdigest(),
                     repair='escape_invalid_json_backslashes_only')
        with self.lock, (self.output/'json-repairs.jsonl').open('a') as f:
            f.write(json.dumps(event)+'\n'); f.flush(); os.fsync(f.fileno())

    def parse_failure(self,text,parser,error):
        with self.lock:
            index=len(list(self.output.glob('parse-failure-*.txt')))+1
            path=self.output/f'parse-failure-{index:03d}.txt'
            with path.open('w') as f:
                f.write(text); f.flush(); os.fsync(f.fileno())
            with (self.output/'parse-failures.jsonl').open('a') as f:
                f.write(json.dumps(dict(parser=parser,error=type(error).__name__,raw_text=str(path),sha256=sha(path)))+'\n')
                f.flush(); os.fsync(f.fileno())

def resilient(parser, name):
    def wrapped(text, *args, **kwargs):
        try:
            return parser(text, *args, **kwargs)
        except ValueError as error:
            METER.parse_failure(text,name,error)
            if not isinstance(error,json.JSONDecodeError) or 'Invalid \\escape' not in error.msg:
                raise
            repaired = escape_invalid(text)
            if repaired == text:
                raise
            result = parser(repaired, *args, **kwargs)
            METER.repair(text, repaired, name)
            return result
    return wrapped

def patch_robin(module):
    module.parse_json_object = resilient(module.parse_json_object, 'robin.parse_json_object')
    original = module.Telemetry.callback
    def callback(self, result):
        with METER.lock:
            before = len(self.rows)
            try:
                return original(self, result)
            finally:
                for row in self.rows[before:]:
                    response=None
                    for attr in ('text','completion','content','output'):
                        value=getattr(result,attr,None)
                        if isinstance(value,str):
                            response=dict(text=value,field=attr); break
                    METER.add(row,response=response)
    module.Telemetry.callback = callback

def expansion_budget(client, prompt_tokens, native_cap):
    if count(prompt_tokens) is None or prompt_tokens <= 0:
        raise ValueError('LENGTH_RECOVERY_PROMPT_USAGE_UNKNOWN')
    request = urllib.request.Request(client.base_url+'/models',
        headers={'Authorization':'Bearer merit-local'})
    with urllib.request.urlopen(request, timeout=min(client.timeout,30)) as response:
        cards = json.loads(response.read().decode('utf-8')).get('data') or []
    cards = [card for card in cards if card.get('id') == client.model]
    if len(cards) != 1 or type(cards[0].get('max_model_len')) is not int:
        raise ValueError('LENGTH_RECOVERY_CONTEXT_LIMIT_UNVERIFIED')
    context = cards[0]['max_model_len']
    cap = min(2*native_cap, context-int(prompt_tokens)-128)
    if cap <= native_cap:
        raise ValueError('LENGTH_RECOVERY_NO_CONTEXT_HEADROOM')
    return cap, context

def patch_sakana(module):
    module.extract_json = resilient(module.extract_json, 'sakana.extract_json')
    original_summary = module.usage_summary
    def usage_summary(rows):
        usage = original_summary(rows)
        usage['successful_calls'] = sum(row.get('response_accepted') is True for row in rows)
        usage['retry_calls'] = len(rows)-usage['successful_calls']
        return usage
    module.usage_summary = usage_summary
    def chat(self, *, stage, messages, temperature, max_tokens, node_id=None, _json_retry=0):
        request_cap, context_limit = max_tokens, None
        for retry in range(_json_retry, 3):
            self.call_index += 1
            payload = dict(model=self.model, messages=messages, temperature=temperature,
                           max_tokens=request_cap, seed=module.SEED+self.call_index)
            req = urllib.request.Request(self.base_url+'/chat/completions', data=json.dumps(payload).encode(),
                  headers={'Content-Type':'application/json','Authorization':'Bearer merit-local'}, method='POST')
            started = time.perf_counter()
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as response:
                    raw = response.read()
            except Exception as error:
                METER.add(dict(stage=stage, node_id=node_id, call_index=self.call_index,
                               prompt_tokens=None, completion_tokens=None,
                               elapsed_seconds=time.perf_counter()-started, transport_error=type(error).__name__), request=payload)
                raise
            elapsed = time.perf_counter()-started
            try:
                obj = json.loads(raw.decode('utf-8'))
            except (ValueError, UnicodeError):
                METER.add(dict(stage=stage, node_id=node_id, call_index=self.call_index,
                               prompt_tokens=None, completion_tokens=None, elapsed_seconds=elapsed,
                               response_error='invalid_provider_json'), request=payload, response=raw)
                raise
            choices = obj.get('choices') or []
            usage = obj.get('usage') or {}
            row = dict(call_index=self.call_index, stage=stage, node_id=node_id, model=self.model,
                       prompt_tokens=usage.get('prompt_tokens'), completion_tokens=usage.get('completion_tokens'),
                       total_tokens=usage.get('total_tokens'), elapsed_seconds=elapsed,
                       finish_reason=choices[0].get('finish_reason') if choices else None,
                       reasoning_tokens=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens'),
                       recovery_retry_index=retry, native_max_tokens=max_tokens,
                       requested_max_tokens=request_cap, verified_context_limit=context_limit,
                       length_budget_recovery=request_cap != max_tokens)
            # Persist provider usage before checking choices, content, or generated JSON.
            accepted_row = dict(row, response_accepted=False)
            self.telemetry.append(accepted_row)
            METER.add(row, request=payload, response=raw)
            content = str(((choices[0].get('message') or {}).get('content') if choices else '') or '').strip()
            try:
                if not choices:
                    raise ValueError('SAKANA_LLM_NO_CHOICES')
                if not content:
                    raise ValueError('SAKANA_LLM_EMPTY_CONTENT')
                result = module.extract_json(content)
                accepted_row['response_accepted'] = True
                return result
            except ValueError:
                if retry == 1 and stage == 'expand' and not content and choices and choices[0].get('finish_reason') == 'length':
                    request_cap, context_limit = expansion_budget(self, usage.get('prompt_tokens'), max_tokens)
                    continue
                if retry >= 1:
                    raise
        raise RuntimeError('SAKANA_RESPONSE_RETRY_EXHAUSTED')
    module.LocalOpenAIClient.chat = chat

def load_engine(config, system):
    for path, expected in config['pins'].items():
        if sha(path) != expected:
            raise ValueError('FROZEN_REPAIR_SOURCE_CHANGED: '+path)
    sys.path.insert(0, config['repository']+'/src')
    parent = importlib.import_module('merit.backends.'+system)
    name = 'merit.backends.'+system+'.engine'
    spec = importlib.util.spec_from_file_location(name, config['engines'][system])
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    setattr(parent, 'engine', module)
    (patch_robin if system == 'robin' else patch_sakana)(module)
    return module

def preflight(config, system, output):
    global METER
    def denied(*args, **kwargs):
        raise RuntimeError('NETWORK_FORBIDDEN_IN_CPU_PREFLIGHT')
    socket.socket.connect = denied
    socket.create_connection = denied
    METER = Meter(output, system)
    module = load_engine(config, system)
    if system == 'robin':
        parsed = module.parse_json_object('{"latex":"\\alpha"}')
        if parsed['latex'] != '\\alpha':
            raise ValueError('INVALID_ESCAPE_REPAIR_CHANGED_TEXT')
        fake = types.SimpleNamespace(model='test', prompt_count=7, completion_count=4,
              cache_read_tokens=0, cache_creation_tokens=0, cost=0,
              seconds_to_first_token=0.1, seconds_to_last_token=0.2, finish_reason='stop', date='test')
        telemetry = module.Telemetry()
        telemetry.callback(fake)
        if METER.totals()['total_tokens'] != 11:
            raise ValueError('ROBIN_CALLBACK_METER_FAILED')
        sys.path.insert(0,str(Path(__file__).parent))
        import saved_csv
        case=config['saved_robin_case']
        candidates=json.loads(Path(case['candidates_path']).read_text())
        csv_text=Path(case['csv_path']).read_text()
        saved_csv.validated_games(candidates,csv_text)
        scoring=Path(output)/'scoring'; scoring.mkdir(exist_ok=True)
        (scoring/'candidates.json').write_bytes(Path(case['candidates_path']).read_bytes())
        (scoring/'ranking.csv').write_bytes(Path(case['csv_path']).read_bytes())
        saved_csv.block_network_and_writes(output)
        result,calls=saved_csv.replay(module,Path(config['engines']['robin']).read_text(),
            json.loads(Path(case['request_path']).read_text()),scoring,'preflight-model',
            'http://127.0.0.1:9/v1',candidates,csv_text)
        if not calls or len(calls[0]['games'])!=10:
            raise ValueError('TEN_REAL_COMPARISONS_NOT_SCORED')
    else:
        client = module.LocalOpenAIClient.__new__(module.LocalOpenAIClient)
        client.call_index, client.model, client.base_url, client.timeout, client.telemetry = 0, 'test', 'http://127.0.0.1:9/v1', 1, []
        responses = [dict(choices=[dict(message=dict(content=''),finish_reason='length')],usage=dict(prompt_tokens=7,completion_tokens=4)),
                     dict(choices=[dict(message=dict(content='{"ok":true}'),finish_reason='stop')],usage=dict(prompt_tokens=11,completion_tokens=6))]
        requests = []
        class Response:
            def __init__(self, value): self.value=value
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self): return json.dumps(self.value).encode()
        original = urllib.request.urlopen
        def mocked(request, **kwargs):
            requests.append(json.loads(request.data))
            return Response(responses.pop(0))
        urllib.request.urlopen = mocked
        try:
            result = client.chat(stage='score_root', messages=[dict(role='user',content='test')], temperature=0.2,max_tokens=4096)
        finally:
            urllib.request.urlopen = original
        if result != {'ok':True} or METER.totals()['total_tokens'] != 28 or len(client.telemetry) != 2:
            raise ValueError('EMPTY_RESPONSE_USAGE_NOT_RETAINED')
        if [r['max_tokens'] for r in requests] != [4096,4096] or [r['seed'] for r in requests] != [module.SEED+1,module.SEED+2]:
            raise ValueError('RETRY_CHANGED_NATIVE_PARAMETERS')
    METER.flush(preflight=True,model_calls=0,simulated_provider_responses=True)
    print('NATIVE_REPAIR_PREFLIGHT=PASS', system, 'MODEL_CALLS=0')

def main():
    global METER
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--system', choices=('robin','sakana'), required=True)
    parser.add_argument('--preflight', type=Path)
    args, rest = parser.parse_known_args()
    config = json.loads(args.config.read_text())
    if args.preflight:
        preflight(config, args.system, args.preflight)
        return 0
    if rest and rest[0] == '--': rest=rest[1:]
    if rest.count('--output-dir') != 1: raise ValueError('OUTPUT_ARGUMENT_AMBIGUOUS')
    output = Path(rest[rest.index('--output-dir')+1])
    METER = Meter(output, args.system)
    module = load_engine(config, args.system)
    binding = config['bindings'][args.system]
    if sha(binding['runner']) != binding['runner_sha256']: raise ValueError('NATIVE_RUNNER_CHANGED')
    sys.argv = [binding['runner']]+rest
    rc, error = 0, None
    try:
        runpy.run_path(binding['runner'], run_name='__main__')
    except SystemExit as exc:
        rc = exc.code if isinstance(exc.code,int) else (0 if exc.code is None else 2)
    except BaseException as exc:
        error, rc = type(exc).__name__+': '+str(exc)[:1000], 2
        import traceback
        traceback.print_exc()
    finally:
        METER.clean_exit = rc == 0
        receipt = METER.flush(exit_code=rc, error=error)
    if rc:
        path=output/'result.json'
        payload=json.loads(path.read_text()) if path.is_file() else dict(system=args.system,status='failed',error=error)
        if path.is_file(): save(output/'result.native.json',payload)
        elapsed = payload.get('elapsed_seconds')
        if not isinstance(elapsed, (int, float)) or not math.isfinite(elapsed) or elapsed < 0:
            payload['elapsed_seconds'] = receipt['process_wall_seconds']
            payload['elapsed_semantics'] = 'metered_wrapper_process_wall'
        payload['usage']={k:receipt[k] for k in ('prompt_tokens','completion_tokens','total_tokens','llm_calls','token_counts_complete','unknown_usage_attempts')}
        if args.system=='robin':
            payload['usage']['token_counts_complete']=False
            payload['usage']['coverage_note']='returned callbacks retained; failed attempt may include an unreturned request'
        payload['metering_receipt']=str(output/'usage-summary.json')
        save(path,payload)
        return rc
    result = output/'result.json'
    payload = json.loads(result.read_text())
    if (not receipt['token_counts_complete'] or not receipt['llm_calls']
        or str(payload.get('status')).lower() != 'completed' or not (output/'SUCCESS').is_file()):
        save(output/'metering-rejected.json', dict(reason='native_or_usage_incomplete', receipt=receipt))
        return 75
    usage = payload.get('usage') or {}
    for key in ('prompt_tokens','completion_tokens','total_tokens','llm_calls'):
        if key in usage and count(usage[key]) != receipt[key]:
            save(output/'metering-rejected.json', dict(reason='native_usage_mismatch', field=key))
            return 75
    if args.system == 'robin':
        sys.path.insert(0, str(Path(__file__).parent))
        from saved_csv import validated_games
        candidates = json.loads((output/'candidates.json').read_text())
        validated_games(candidates, (output/'ranking.csv').read_text())
        if payload.get('final_hypothesis') not in {c['hypothesis'] for c in candidates}:
            raise ValueError('ROBIN_WINNER_NOT_A_SAVED_CANDIDATE')
    save(output/'result.native.json', payload)
    payload['usage'] = dict(usage, **{k:receipt[k] for k in ('prompt_tokens','completion_tokens','total_tokens','llm_calls','token_counts_complete','unknown_usage_attempts')})
    payload['metered_recovery'] = dict(policy=dict(revision='v125',response_retries=2 if args.system=='sakana' else 0,
                                     native_search_retained=True,normal_token_caps_retained=True,
                                     length_recovery='expand only: one additional retry, at most twice native cap, verified context minus prompt minus 128',
                                     length_recovery_calls=sum(bool(r.get('length_budget_recovery')) for r in METER.rows),
                                     scoring_only_repair=args.system=='robin'),
                                     receipt=str(output/'usage-summary.json'), receipt_sha256=sha(output/'usage-summary.json'))
    save(result, payload)
    print('METERED_NATIVE_COMPLETE', args.system, 'CALLS', receipt['llm_calls'], 'TOKENS', receipt['total_tokens'])
    return 0

if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:
        if METER is not None:
            METER.clean_exit=False
            METER.flush(exit_code=2, error=type(error).__name__+': '+str(error)[:1000])
        raise
