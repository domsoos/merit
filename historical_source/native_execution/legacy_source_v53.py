"""Validate the frozen inputs/reviews from terminated job61224068, without LLMs."""
import ast
import hashlib
import importlib.util
import json
from pathlib import Path
from evidence_api import load_api

RID='14b6e974a0ceb5733280ff406b289ae3'
JOB='61224068'
PARENT_SHA='4d4b9d5a4b7e1c2f8d26e9d69773e09b246f1037502630e47e5a039430320b90'
LIVE_SHA='2655e83c9578a63870b79034ed7475dcada7b78ba92a2a1fd49195bcba3e684d'


def sha(raw):return hashlib.sha256(raw).hexdigest()


def read_legacy(runtime,exchange_path,source):
    runtime,source=Path(runtime),Path(source)
    manifest_path=runtime/'source-manifest.json'
    if manifest_path.is_symlink() or sha(manifest_path.read_bytes())!=PARENT_SHA:
        raise ValueError('PINNED_V45_MANIFEST_REQUIRED')
    manifest=json.loads(manifest_path.read_bytes());name='worker/workspace_warm_exchange_v28.py'
    path=runtime/name
    if path.is_symlink() or sha(path.read_bytes())!=manifest['source_sha256'][name]:
        raise ValueError('PINNED_EXCHANGE_SOURCE_CHANGED')
    spec=importlib.util.spec_from_file_location('legacy_import_exchange',path)
    io=importlib.util.module_from_spec(spec);spec.loader.exec_module(io)
    exchange=io.Exchange(exchange_path)
    owner=exchange.owned('domsoos')
    records={name:exchange.read(name) for name in ('manifest','worker-claim','status','request-000001','science')}
    status,science,question=records['status'],records['science'],records['request-000001']
    if owner.get('run_id')!=RID or records['worker-claim'].get('slurm_job_id')!=JOB or status.get('slurm_job_id')!=JOB or status.get('state')!='EXPIRED':
        raise ValueError('EXACT_TERMINATED_LEGACY_JOB_REQUIRED')
    if science.get('state')!='BUDGET_EXHAUSTED' or science.get('native_executed') is not False or science.get('community_executed') is not False:
        raise ValueError('LEGACY_SCIENTIFIC_STATE_CHANGED')
    if status.get('instance')!=records['worker-claim'].get('instance'):
        raise ValueError('LEGACY_WORKER_INSTANCE_CHANGED')
    claim=question['text']
    if sha(claim.encode())!=question.get('input_sha256'):
        raise ValueError('LEGACY_QUESTION_HASH_CHANGED')
    if source.is_symlink() or not source.is_dir():raise ValueError('PRIVATE_SOURCE_DIRECTORY_REQUIRED')
    io._private_dir(source)
    originals={}
    def read(name):
        path=source/name
        raw=io._read_file(path,32*1024*1024);originals[name]=raw
        return json.loads(raw)
    request=read('request.normalized.json');reranked=read('qwen_reranked.json');review=read('merged_review.json')
    if request.get('schema')!='merit-live-request-v1' or request.get('run_id')!=RID or request.get('claim')!=claim:
        raise ValueError('NORMALIZED_REQUEST_NOT_BOUND_TO_SIGNED_QUESTION')
    proof=reranked.get('cuda_execution') or {}
    if proof.get('qwen_cuda_verified') is not True or type(proof.get('model_cuda_memory_bytes')) is not int or proof['model_cuda_memory_bytes']<256*1024*1024:
        raise ValueError('ORIGINAL_QWEN_EXECUTION_PROOF_REQUIRED')
    papers=reranked.get('papers')
    if not isinstance(papers,list) or not papers:raise ValueError('FROZEN_RERANKED_SOURCES_REQUIRED')
    ids=[int(p['work_id']) for p in papers]
    if len(set(ids))!=len(ids):raise ValueError('AMBIGUOUS_FROZEN_SOURCE_IDS')
    path=runtime/'merit/tools/live_grounding.py'
    if path.is_symlink() or sha(path.read_bytes())!=LIVE_SHA:raise ValueError('ORIGINAL_SELECTION_IMPLEMENTATION_CHANGED')
    tree=ast.parse(path.read_bytes());names={'_paper_identity','_year_bound','_publication_year','_select_review_candidates'}
    scope={'Any':object};nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(path),'exec'),scope)
    selected,selection=scope['_select_review_candidates'](papers,
        limit=int(request.get('max_reviewed') or request['review_top_k']),
        recent_fraction=request.get('recent_fraction'),recent_since=request.get('recent_since'),recent_until=request.get('recent_until'))
    progress=science.get('progress') or {};count=progress.get('reviewed')
    if type(count) is not int or not 0<count<=len(selected):raise ValueError('LEGACY_REVIEWED_COUNT_INVALID')
    reviewed=selected[:count]
    api=load_api(runtime);api.validate(dict(claim=claim,papers=reviewed),review)
    merged,pack=api.merge(claim,reviewed,[review],float(request['min_confidence']))
    if pack['substantive_paper_count']!=progress.get('accepted'):
        raise ValueError('SOURCE_CHECKED_ACCEPTED_COUNT_CHANGED')
    provenance=source/'glimmer_calls'
    if provenance.is_symlink():raise ValueError('LEGACY_AUDIT_SYMLINK_REFUSED')
    if provenance.is_dir():
        for path in sorted(provenance.glob('evidence_reviewer_*')):
            if path.suffix not in {'.txt','.json'}:continue
            originals[str(path.relative_to(source))]=io._read_file(path,32*1024*1024)
    for name,raw in originals.items():
        if io._read_file(source/name,32*1024*1024)!=raw:raise ValueError('LEGACY_SOURCE_CHANGED_DURING_IMPORT')
    if any(exchange.read(name)!=value for name,value in records.items()):
        raise ValueError('LEGACY_EXCHANGE_CHANGED_DURING_IMPORT')
    return dict(claim=claim,records=records,request=request,reranked=reranked,review=merged,
        pack=pack,selected=selected,reviewed=reviewed,selection=selection,originals=originals,
        source=str(source),runtime_manifest_sha256=PARENT_SHA)
