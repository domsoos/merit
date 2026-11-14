"""Use the actual pinned MESH reviewer and unchanged source-quality guards."""
import ast
import hashlib
import importlib.util
import math
from pathlib import Path
from types import SimpleNamespace

PINS={
'evidence_review_original_v38.py':'c8112cefa6b302ef3db9e059aebe2cec52e37a8624bf5ad091256e2d69439b6f',
'evidence_pack_original_v38.py':'c5d1d38d591373ea621d3e80a6fc47bb4b739204d7feb6b023a3fadfa3b9ca9c',
'evidence_quality_v38.py':'ec72df539f4f9117eafdafb0829fb15acb977e431849a0cd9ace38e10d6f6b3f'}


def load_api(root):
    modules={}
    for name,expected in PINS.items():
        path=Path(root)/name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError('PINNED_EVIDENCE_SOURCE_CHANGED:'+name)
        spec=importlib.util.spec_from_file_location('parallel_'+name[:-3],path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        modules[name]=module
    r,p,q=[modules[n] for n in PINS]
    coverage_path=Path(root)/'coverage_assessment_original_v39.py'
    coverage_sha='cab0563426233e332f5a04289bfe68bfe93bf0e5e4b3bdee8b244039e02d73a9'
    if coverage_path.is_symlink() or hashlib.sha256(coverage_path.read_bytes()).hexdigest()!=coverage_sha:
        raise ValueError('PINNED_COVERAGE_SOURCE_CHANGED')
    tree=ast.parse(coverage_path.read_text())
    check=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='check')
    scope=dict(re=__import__('re'),ModelOutputIssue=ValueError)
    exec(compile(ast.Module(body=[check],type_ignores=[]),str(coverage_path),'exec'),scope)
    from context_policy import checker
    coverage_check=checker(root)
    def validate(job,value):
        papers={int(p['work_id']):p for p in job['papers']}
        if value.get('schema')!=r.SCHEMA_VERSION or q.compact(value.get('claim'))!=q.compact(job['claim']):
            raise ValueError('REVIEW_QUESTION_OR_SCHEMA_CHANGED')
        reviews=value.get('reviews')
        if not isinstance(reviews,list) or len(reviews)!=len(papers):raise ValueError('INCOMPLETE_REVIEW_BATCH')
        ids=[v.get('work_id') for v in reviews]
        if any(type(i) is not int for i in ids) or set(ids)!=set(papers) or len(set(ids))!=len(ids):
            raise ValueError('REVIEW_BATCH_SOURCE_IDS_CHANGED')
        for item in reviews:
            paper=papers[item['work_id']]
            confidence=item.get('confidence')
            if type(confidence) not in (int,float) or not math.isfinite(confidence) or not 0<=confidence<=1:
                raise ValueError('INVALID_REVIEW_CONFIDENCE')
            role,stance=item.get('role'),item.get('stance')
            if role not in r.VALID_ROLES or stance not in r.VALID_STANCES:
                raise ValueError('INVALID_REVIEW_ROLE_OR_STANCE')
            level='abstract' if q.compact(paper.get('abstract')) else 'title_only'
            valid=q.excerpt_check(paper,item.get('supporting_excerpt'))
            if item.get('evidence_level')!=level or item.get('source_excerpt_verified') is not valid:
                raise ValueError('REVIEW_SOURCE_PROOF_CHANGED')
            if role in q.CORE_ROLES and (not valid or stance not in q.CORE_STANCES
                    or not item.get('supported_claim_aspects') or not q.compact(item.get('rationale'))):
                raise ValueError('UNSUPPORTED_SUBSTANTIVE_REVIEW')
    def review(job,chat):
        value=q.checked_review(r.review_evidence,r._extract_json,claim=job['claim'],
                              papers=job['papers'],chat_fn=chat,seed=job['seed'])
        validate(job,value)
        return value
    def merge(claim,papers,results,min_confidence):
        by_id={int(paper['work_id']):paper for paper in papers}
        merged={}
        for result in results:
            subset=[by_id[int(v['work_id'])] for v in result['reviews'] if int(v['work_id']) in by_id]
            validate(dict(claim=claim,papers=subset),result)
            for item in result['reviews']:
                if item['work_id'] in merged:raise ValueError('DUPLICATE_MERGED_REVIEW')
                merged[item['work_id']]=item
        if set(merged)!=set(by_id):raise ValueError('MERGE_REQUIRES_COMPLETE_FROZEN_INPUTS')
        native=dict(schema=r.SCHEMA_VERSION,claim=claim,reviews=[merged[int(x['work_id'])] for x in papers])
        pack=q.checked_pack(p.build_evidence_pack,claim=claim,papers=papers,evidence_review=native,
                            min_confidence=min_confidence,include_background=True)
        return native,pack
    identity=hashlib.sha256(repr(sorted(PINS.items())).encode()).hexdigest()
    prompt_identity=hashlib.sha256((r.EVIDENCE_SYSTEM+PINS['evidence_quality_v38.py']).encode()).hexdigest()
    return SimpleNamespace(review=review,validate=validate,merge=merge,
        normalizer_identity=identity,prompt_identity=prompt_identity,schema=r.SCHEMA_VERSION,
        validate_coverage=coverage_check)
