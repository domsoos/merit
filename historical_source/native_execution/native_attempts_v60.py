"""Save private response bytes and safe transport metadata before native parsing."""
import hashlib
import io
import json
from pathlib import Path
import secrets
import time


def install(engine,active,atomic):
    original=engine.urllib.request.urlopen
    def open_response(request,timeout):
        started=time.monotonic();folder=Path(active['root'])/'http-attempts'
        folder.mkdir(mode=0o700,parents=True,exist_ok=True)
        request_bytes=request.data or b'';request_sha=hashlib.sha256(request_bytes).hexdigest()
        name='attempt-'+secrets.token_hex(8)
        meta=dict(schema='merit-native-http-attempt-v60',request_sha256=request_sha,
            stage=active.get('stage'),timeout_seconds=timeout,finish_reason=None,usage=None)
        primary=None
        try:
            with original(request,timeout=timeout) as response:
                raw=response.read(8*1024*1024+1)
                meta['http_status']=getattr(response,'status',200)
            if len(raw)>8*1024*1024:raise ValueError('NATIVE_HTTP_RESPONSE_TOO_LARGE')
            target=folder/(name+'-response.json')
            import os
            fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
            meta.update(response_file=target.name,response_sha256=hashlib.sha256(raw).hexdigest(),response_bytes=len(raw),state='HTTP_RESPONSE_SAVED')
            try:
                value=json.loads(raw);choice=value['choices'][0];reason=choice.get('finish_reason')
                if reason in {'stop','length','content_filter','tool_calls'}:meta['finish_reason']=reason
                message=choice.get('message') or {}
                meta['visible_characters']=len(message.get('content') or '')
                meta['reasoning_characters']=len(message.get('reasoning_content') or message.get('reasoning') or '')
                usage=value.get('usage') or {}
                meta['usage']={k:v for k,v in usage.items() if k in {'prompt_tokens','completion_tokens','total_tokens'} and type(v) is int and v>=0}
                detail=usage.get('completion_tokens_details') or {}
                if type(detail.get('reasoning_tokens')) is int:meta['reasoning_tokens']=detail['reasoning_tokens']
            except (ValueError,TypeError,KeyError,IndexError):meta['envelope_valid']=False
            return io.BytesIO(raw)
        except BaseException as error:
            primary=error
            meta.update(state='TRANSPORT_OR_CAPTURE_FAILED',error_class=type(error).__name__)
            if hasattr(error,'code'):meta['http_status']=error.code
            raise
        finally:
            meta['elapsed_seconds']=time.monotonic()-started
            try:atomic(folder/(name+'-metadata.json'),meta)
            except OSError:
                if primary is None:raise
                primary.add_note('NATIVE_ATTEMPT_METADATA_WRITE_FAILED')
    engine.urllib.request.urlopen=open_response


def context_preview(runtime,repo,prefix,descriptor):
    import os,sys
    from transformers import AutoTokenizer
    sys.path.insert(0,str(runtime))
    from community_prompts import prompt
    from contracts import fingerprint
    from checkpoint_prefix_v60 import read
    info=json.loads(read(prefix));source=Path(info['source'])
    identity=json.loads(read(source/'identity.json'));pack=json.loads(identity['request']['metadata']['evidence_pack'])
    bundle=json.loads(read(descriptor));native=Path(bundle['source'])/'native'
    initial={}
    for alias,system in zip('ABC',('direct','cosci','robin')):
        value=json.loads(read(native/system/'result.json'))
        initial[alias]=dict(hypothesis=value.get('final_hypothesis') or value['hypothesis'])
    tokenizer=AutoTokenizer.from_pretrained(os.environ['MERIT_MODEL_PATH'],local_files_only=True)
    template=Path(os.environ['MERIT_MODEL_PATH'])/'chat_template.jinja'
    if template.is_file():tokenizer.chat_template=template.read_text()
    counts=[]
    for hypothesis in json.loads(read(source/'001.json'))['payload']['drafts']:
        initial['D']=dict(hypothesis=str(hypothesis['hypothesis']).strip())
        system,user=prompt('synthesis','coordinator',pack['claim'],initial,initial,[],fingerprint(pack),{p['work_id']:p for p in pack['papers']},())
        context=json.loads(user)['context']
        if context.get('initial_proposals')!=initial or context.get('current_proposals_reference')!='initial_proposals':raise ValueError('C0_PROPOSAL_CONTEXT_CHANGED')
        messages=[dict(role='system',content=system),dict(role='user',content=user)]
        counts.append(len(tokenizer.apply_chat_template(messages,tokenize=True,add_generation_prompt=True)))
    if max(counts)+4608>int(os.environ['MERIT_MAX_MODEL_LEN']):raise ValueError('C0_CONTEXT_PREVIEW_EXCEEDS_MODEL')
    print('C0_CONTEXT_PREVIEW=PASS; EXISTING_PROPOSALS_AND_BOTH_ROOTS_CHECKED; MODEL_CALLS=0')


def check_context(runtime,repo,prefix,descriptor):
    import os,subprocess
    env=dict(os.environ,CUDA_VISIBLE_DEVICES='',PYTHONPATH=str(runtime)+os.pathsep+os.environ.get('PYTHONPATH',''))
    code='import sys;from native_attempts_v60 import context_preview;context_preview(*sys.argv[1:5])'
    subprocess.run([str(Path(os.environ['MERIT_VLLM_VENV'])/'bin/python'),'-B','-c',code,str(runtime),str(repo),str(prefix),str(descriptor)],env=env,check=True,timeout=120)


def record_history(result):
    import os
    if os.environ.get('MERIT_SAKANA_PREFIX_V60'):
        result['checkpoint_accounting'].update(historical_failed_calls=1,historical_failed_usage='UNKNOWN',all_attempt_usage_complete=False)
