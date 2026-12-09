"""Admit mechanistically grounded hypotheses with explicit, preserved evidence gaps."""
import ast
import copy
import hashlib
import json
from pathlib import Path
import re

ORIGINAL = 'cab0563426233e332f5a04289bfe68bfe93bf0e5e4b3bdee8b244039e02d73a9'
VERSION = 'mechanistic-context-with-explicit-gaps-v56'
ROUTE = 'afef5e1ce23b0cffc1bbeb9892f9abc8fdd7cb0f950c1d29db985f5d74ff546e'
RULE = """if value['decision'] == 'ADEQUATE_FOR_HYPOTHESIS' and not (valid and aspect['relevant_context_available']):
    raise ModelOutputIssue('UNCOVERED_SCIENTIFIC_ASPECT')
"""


def sha(raw):return hashlib.sha256(raw).hexdigest()
def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()


def read(path, expected=None):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>32*1024*1024:
        raise ValueError('REGULAR_BOUNDED_COVERAGE_FILE_REQUIRED')
    raw=path.read_bytes()
    if expected is not None and sha(raw)!=expected:raise ValueError('COVERAGE_ARTIFACT_CHANGED')
    return raw


def uncovered(value,pack):
    papers={p['work_id']:p for p in pack['papers']};indices=[]
    for index,aspect in enumerate(value['aspects'],1):
        core=any((papers[link['work_id']].get('evidence') or {}).get('source_excerpt_verified') is True
            and (papers[link['work_id']].get('evidence') or {}).get('role') in {'Significant','Inferential'}
            and link['connection'] in {'direct','mechanistic_analogy','constraint'} for link in aspect['source_links'])
        if not (core and aspect['relevant_context_available']):indices.append(index)
    return indices


def checker(runtime):
    runtime=Path(runtime)
    source=runtime/'coverage_assessment_original_v39.py'
    if not source.exists():source=runtime/'coverage_assessment.py'
    tree=ast.parse(read(source,ORIGINAL))
    function=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='check')
    target=ast.dump(ast.parse(RULE).body[0],include_attributes=False)
    class Transform(ast.NodeTransformer):
        count=0
        def visit_If(self,node):
            if ast.dump(node,include_attributes=False)==target:
                self.count+=1;return ast.copy_location(ast.Pass(),node)
            return self.generic_visit(node)
    transform=Transform();function=transform.visit(function)
    if transform.count!=1:raise ValueError('EXACT_PER_ASPECT_RULE_REQUIRED')
    scope=dict(re=re,ModelOutputIssue=ValueError)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[function],type_ignores=[])),'source-and-context-validation','exec'),scope)
    def check(value,goal,pack):
        scope['check'](value,goal,pack)
        if value['decision']=='ADEQUATE_FOR_HYPOTHESIS' and uncovered(value,pack):
            if not any(x.strip() for key in ('gaps','unverified_targets') for x in value[key]):
                raise ValueError('UNCOVERED_ASPECTS_REQUIRE_EXPLICIT_LIMITS')
    return check


def annotate(value,goal,pack,runtime):
    checker(runtime)(value,goal,pack)
    result=copy.deepcopy(value)
    indices=uncovered(value,pack)
    result.update(coverage_policy=VERSION,uncovered_aspect_indices=indices,
        all_aspects_have_context=not indices,coverage_review_completed=True,
        adequate_for_hypothesis_generation=value['decision']=='ADEQUATE_FOR_HYPOTHESIS',
        scientific_claim_verified=False,evidence_pack_sha256=sha(canonical(pack)),
        assessment_kind='Glimmer context assessment; source checked; explicit evidence gaps retained')
    return result


def replay(runtime,source,claim,pack,model):
    """Choose the first valid saved response. No model calls or scientific edits."""
    runtime,source=Path(runtime),Path(source)
    saved=json.loads(read(source/'current-result.json'))
    prior=dict(saved['evidence_pack']);prior.pop('coverage_assessment',None)
    if prior!=pack or prior.get('claim')!=claim:raise ValueError('SAVED_COVERAGE_INPUTS_CHANGED')
    node=next(n for n in ast.parse(read(runtime/'typed_coverage_v54.py')).body if isinstance(n,ast.FunctionDef) and n.name=='schema')
    scope={};exec(compile(ast.Module(body=[node],type_ignores=[]),'typed-schema','exec'),scope)
    expected=sha(json.dumps(scope['schema'](pack),sort_keys=True).encode())
    tree=ast.parse(read(runtime/'merit/tools/route_json_v43.py',ROUTE))
    functions=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in {'pairs','nonfinite','parse'}]
    codec=dict(json=json,copy=copy)
    exec(compile(ast.Module(body=functions,type_ignores=[]),'pinned-response-codec','exec'),codec)
    failures=[]
    for number in (1,2):
        meta_raw=read(source/('evidence_reviewer_meta_%02d.json'%number))
        meta=json.loads(meta_raw);raw=read(source/('evidence_reviewer_raw_%02d.txt'%number))
        if (meta.get('finish_reason')!='stop' or meta.get('response_format_type')!='json_schema'
                or meta.get('response_schema_sha256')!=expected or meta.get('request_model')!=model):
            raise ValueError('SAVED_MODEL_RECEIPT_BINDING_CHANGED')
        try:
            value,corrections=codec['parse'](raw.decode('utf-8'))
            result=annotate(value,claim,pack,runtime)
        except (ValueError,TypeError) as failure:
            message=str(failure)
            failures.append(message if re.fullmatch(r'[A-Z][A-Z0-9_]{1,100}',message) else type(failure).__name__);continue
        if result['adequate_for_hypothesis_generation']:
            result.update(coverage_origin_job='61287348',coverage_origin_attempt=number,
                original_response_sha256=sha(raw),original_receipt_sha256=sha(meta_raw),
                current_model_review_replayed=True,new_coverage_model_calls=0,structural_corrections=corrections)
            return result
    raise ValueError('NO_SAVED_ASSESSMENT_PASSES_CONTEXT_POLICY:'+','.join(failures))
