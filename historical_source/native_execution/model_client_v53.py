"""Authenticated localhost token accounting for exact review prompts."""
import hashlib
import json
import os
from pathlib import Path
import time
import urllib.request


def client_factory(deadline,audit=None):
    from merit.tools.paper_grounding import _make_glimmer_chat_fn
    from merit.tools.workspace_model_auth_v29 import model_headers
    from merit.tools.semantic_route_v37 import reliable_chat
    base=os.environ['MERIT_OPENAI_BASE_URL'].rstrip('/')
    model=os.environ['MERIT_OPENAI_MODEL']
    tokenize_url=(base[:-3] if base.endswith('/v1') else base)+'/tokenize'
    context=int(os.environ['MERIT_MAX_MODEL_LEN'])
    if context<8192:raise ValueError('MODEL_CONTEXT_BELOW_COMMUNITY_MINIMUM')
    def count(messages):
        remaining=deadline-time.monotonic()
        if remaining<=0:raise TimeoutError('TOKENIZER_DEADLINE_EXCEEDED')
        payload=dict(model=model,messages=messages,add_generation_prompt=True)
        request=urllib.request.Request(tokenize_url,data=json.dumps(payload).encode(),
            headers={'Content-Type':'application/json',**model_headers(base)},method='POST')
        with urllib.request.urlopen(request,timeout=min(30,remaining)) as response:
            proof=json.loads(response.read())
        if type(proof.get('count')) is not int or proof['count']<0 or proof.get('max_model_len')!=context:
            raise ValueError('SERVER_TOKENIZER_OR_CONTEXT_PROOF_INVALID')
        return proof['count']
    def factory(audit,call_deadline):
        return reliable_chat(_make_glimmer_chat_fn(run_dir=audit,deadline=min(deadline,call_deadline),
            token_count=count,context_limit=context))
    # Require the endpoint capability before any paper-review generation.
    canary_count=count([dict(role='user',content='Protocol token-count check.')])
    if audit is not None:
        from parallel_review import checkpoint
        checkpoint(Path(audit)/'tokenizer-canary.json',dict(tokenizer_endpoint_verified=True,
            model_alias=model,context_limit=context,input_tokens=canary_count,model_calls=0))
    return factory


def identities(api):
    revision=os.environ.get('MERIT_MODEL_REVISION','').strip()
    if not revision:raise ValueError('ACTUAL_MODEL_REVISION_REQUIRED')
    model=Path(os.environ['MERIT_MODEL_PATH'])
    digest=hashlib.sha256()
    for name in ('tokenizer.json','tokenizer_config.json','chat_template.jinja'):
        path=model/name
        if not path.is_file():raise ValueError('PINNED_TOKENIZER_FILES_REQUIRED')
        digest.update(name.encode());digest.update(path.read_bytes())
    return dict(model=revision,tokenizer=digest.hexdigest(),prompt=api.prompt_identity,
                schema=api.schema,normalizer=api.normalizer_identity)
