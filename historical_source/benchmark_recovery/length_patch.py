"""Patch only the metered retry adapter, keeping native engines unchanged."""
import ast

BUDGET = '''def expansion_budget(client, prompt_tokens, native_cap):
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

'''

def once(source, old, new):
    if source.count(old)!=1:raise ValueError('ADAPTER_ANCHOR_DIFFERS: '+old[:100])
    return source.replace(old,new,1)

def patch(source):
    source=once(source,'def patch_sakana(module):',BUDGET+'def patch_sakana(module):')
    source=once(source,'        for retry in range(_json_retry, 2):',
        '        request_cap, context_limit = max_tokens, None\n        for retry in range(_json_retry, 3):')
    source=once(source,'                           max_tokens=max_tokens, seed=module.SEED+self.call_index)',
        '                           max_tokens=request_cap, seed=module.SEED+self.call_index)')
    source=once(source,'                       recovery_retry_index=retry)',
        '                       recovery_retry_index=retry, native_max_tokens=max_tokens,\n'
        '                       requested_max_tokens=request_cap, verified_context_limit=context_limit,\n'
        '                       length_budget_recovery=request_cap != max_tokens)')
    source=once(source,'                if retry >= 1:\n                    raise',
        "                if retry == 1 and stage == 'expand' and not content and choices and choices[0].get('finish_reason') == 'length':\n"
        "                    request_cap, context_limit = expansion_budget(self, usage.get('prompt_tokens'), max_tokens)\n"
        "                    continue\n"
        "                if retry >= 1:\n                    raise")
    source=once(source,"policy=dict(revision='v120',response_retries=1 if args.system=='sakana' else 0,\n                                     native_search_and_token_caps_retained=True,scoring_only_repair=args.system=='robin')",
        "policy=dict(revision='v125',response_retries=2 if args.system=='sakana' else 0,\n"
        "                                     native_search_retained=True,normal_token_caps_retained=True,\n"
        "                                     length_recovery='expand only: one additional retry, at most twice native cap, verified context minus prompt minus 128',\n"
        "                                     length_recovery_calls=sum(bool(r.get('length_budget_recovery')) for r in METER.rows),\n"
        "                                     scoring_only_repair=args.system=='robin')")
    compile(source,'metered-native-v125','exec')
    return source

def selftest(native, directory):
    import json, types
    from pathlib import Path
    from unittest.mock import patch as mock
    real_urlopen=native.urllib.request.urlopen
    class Response:
        def __init__(self, value):self.value=value
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self):return json.dumps(self.value).encode()
    def case(name,stage,context,expect,valid=True):
        module=types.SimpleNamespace(SEED=677,extract_json=json.loads,
            usage_summary=lambda rows:{},LocalOpenAIClient=type('Client',(),{}))
        native.METER=native.Meter(Path(directory)/name,'sakana')
        native.patch_sakana(module)
        client=module.LocalOpenAIClient()
        client.call_index=0;client.model='test';client.base_url='http://127.0.0.1:9/v1'
        client.timeout=30;client.telemetry=[]
        requests=[]
        def provider(req,**kwargs):
            if req.full_url.endswith('/models'):
                return Response(dict(data=[dict(id='test',max_model_len=context)]))
            payload=json.loads(req.data);requests.append(payload)
            content='{"ok":true}' if len(requests)==3 and valid else ''
            return Response(dict(choices=[dict(message=dict(content=content,reasoning_content='Not a final answer'),
                finish_reason='stop' if content else 'length')],usage=dict(prompt_tokens=2458,completion_tokens=payload['max_tokens'])))
        with mock.object(native.urllib.request,'urlopen',side_effect=provider):
            try:
                value=client.chat(stage=stage,messages=[dict(role='user',content='unchanged')],temperature=.7,max_tokens=6144)
                if name!='success':raise AssertionError('EXPECTED_FAILURE')
                assert value=={'ok':True}
            except ValueError:
                if name=='success':raise
        assert [r['max_tokens'] for r in requests]==expect,(name,requests)
        assert all(r['messages']==[dict(role='user',content='unchanged')] and r['temperature']==.7 for r in requests)
        assert [r['seed'] for r in requests]==list(range(678,678+len(requests)))
        assert native.METER.totals()['total_tokens']==sum(2458+r['max_tokens'] for r in requests)
        assert native.METER.totals()['unknown_usage_attempts']==0
        assert len(list((Path(directory)/name).glob('call-*-response.json')))==len(requests)
    case('success','expand',16384,[6144,6144,12288])
    case('non_expand','score_child',32768,[6144,6144])
    case('no_headroom','expand',8192,[6144,6144])
    case('no_context','expand',None,[6144,6144])
    case('bounded_failure','expand',16384,[6144,6144,12288],False)
    print('LENGTH_RECOVERY_AND_DURABLE_USAGE_TESTS=PASS; MODEL_CALLS=0',flush=True)
