"""Read a hash-bound legacy export, never a current-model review cache."""
import hashlib
import json
from pathlib import Path
from evidence_api import load_api

RID='14b6e974a0ceb5733280ff406b289ae3'
JOB='61224068'

def digest(raw):return hashlib.sha256(raw).hexdigest()

def read_import(root,expected,claim,runtime):
    from workspace_warm_exchange_v28 import _private_dir,_read_file
    root=Path(root)
    if root.is_symlink():raise ValueError('PRIVATE_LEGACY_EXPORT_REQUIRED')
    _private_dir(root)
    raw=_read_file(root/'resume-manifest.json',4*1024*1024)
    if len(expected)!=64 or digest(raw)!=expected:raise ValueError('LEGACY_DESCRIPTOR_HASH_CHANGED')
    meta=json.loads(raw)
    if (meta.get('schema')!='merit-legacy-evidence-import-v53' or meta.get('origin_job')!=JOB
            or meta.get('origin_run')!=RID or meta.get('question_sha256')!=digest(claim.encode())
            or meta.get('origin_model_revision')!='UNKNOWN' or meta.get('current_model_cache_hit') is not False
            or meta.get('qwen_executed_in_new_job') is not False or meta.get('ready_for_native') is not False
            or meta.get('current_coverage_required') is not True):
        raise ValueError('LEGACY_PROVENANCE_OR_QUESTION_CHANGED')
    payload={}
    for name,expected_file in meta['source_sha256'].items():
        rel=Path(name)
        if rel.is_absolute() or '..' in rel.parts:raise ValueError('UNSAFE_LEGACY_EXPORT_PATH')
        for directory in list((root/rel).parents):
            if directory==root:break
            if directory.is_symlink():raise ValueError('LEGACY_EXPORT_PARENT_SYMLINK')
        data=_read_file(root/rel,32*1024*1024)
        if digest(data)!=expected_file:raise ValueError('LEGACY_EXPORT_FILE_CHANGED')
        if name in {'frozen-reranked.json','normalized-reviews.json','source-checked-pack.json','selection.json'}:
            payload[name]=json.loads(data)
    papers=payload['frozen-reranked.json']['papers'];selection=payload['selection.json']
    by_id={int(p['work_id']):p for p in papers}
    if len(by_id)!=len(papers):raise ValueError('AMBIGUOUS_LEGACY_SOURCES')
    reviewed=[by_id[i] for i in selection['reviewed_work_ids']]
    if selection['selected_work_ids'][:len(reviewed)]!=selection['reviewed_work_ids']:
        raise ValueError('LEGACY_REVIEW_PREFIX_CHANGED')
    api=load_api(runtime)
    review=payload['normalized-reviews.json'];api.validate(dict(claim=claim,papers=reviewed),review)
    merged,pack=api.merge(claim,reviewed,[review],.55)
    if pack!=payload['source-checked-pack.json'] or len(reviewed)!=meta['reviewed_count']:
        raise ValueError('LEGACY_PACK_OR_REVIEW_COUNT_CHANGED')
    if pack['substantive_paper_count']!=meta['source_checked_core_count'] or meta['reviewed_count']!=68 or meta['source_checked_core_count']!=6:
        raise ValueError('EXACT_LEGACY_COMPLETENESS_REQUIRED')
    return meta,pack,merged


def active_view(runtime,claim,pack,review):
    """Substantive sources and all source-checked contradictions; archive intact."""
    papers=[p for p in pack['papers'] if p['evidence']['role'] in {'Significant','Inferential'} or p['evidence']['stance']=='contradicts']
    ids={int(p['work_id']) for p in papers}
    subset=dict(schema=review['schema'],claim=claim,reviews=[r for r in review['reviews'] if r['work_id'] in ids])
    return load_api(runtime).merge(claim,papers,[subset],.55)
