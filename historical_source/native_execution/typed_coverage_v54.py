"""Typed coverage JSON, two total model calls, unchanged scientific validation."""
import hashlib
import json
import urllib.error
from pathlib import Path
from parallel_review import checkpoint

class CoverageOutputExhausted(RuntimeError):pass


def schema(pack):
    def obj(properties):return dict(type='object',additionalProperties=False,properties=properties,required=list(properties))
    def array(items,**bounds):return dict(type='array',items=items,**bounds)
    text=dict(type='string')
    link=obj(dict(work_id=dict(type='integer',enum=[p['work_id'] for p in pack['papers']]),
        excerpt=dict(type='string',minLength=20),
        connection=dict(type='string',enum=['direct','mechanistic_analogy','constraint','background','contradiction']),
        rationale=dict(type='string',minLength=1)))
    aspect=obj(dict(question_excerpt=dict(type='string',minLength=1),
        relevant_context_available=dict(type='boolean'),source_links=array(link)))
    return obj(dict(scientific_question=dict(type='string',const=pack['claim']),
        decision=dict(type='string',enum=['ADEQUATE_FOR_HYPOTHESIS','NEEDS_EVIDENCE','NEEDS_CLARIFICATION']),
        aspects=array(aspect,minItems=1,maxItems=30),gaps=array(text),
        unverified_targets=array(text),clarification_questions=array(text)))


class TypedChat:
    def __init__(self,chat,pack,output):
        self.chat,self.shape,self.output=chat,schema(pack),Path(output)
        self.calls=0
        self.shape_sha=hashlib.sha256(json.dumps(self.shape,sort_keys=True).encode()).hexdigest()
    def __call__(self,**request):
        from merit.tools.route_json_v43 import parse
        current=dict(request,response_schema=self.shape)
        while self.calls<2:
            self.calls+=1;number=self.calls
            audit=dict(schema='merit-typed-coverage-v54',attempt=number,response_schema_sha256=self.shape_sha)
            try:
                raw=self.chat(**current)
            except urllib.error.HTTPError as failure:
                code=failure.code;failure.close()
                if code not in {408,429,500,502,503,504}:raise
                audit.update(status='TRANSPORT_RETRY',http_status=code)
                checkpoint(self.output/('typed-coverage-%02d.json'%number),audit);continue
            except (TimeoutError,urllib.error.URLError):
                audit.update(status='TRANSPORT_RETRY')
                checkpoint(self.output/('typed-coverage-%02d.json'%number),audit);continue
            # Preserve full original replies in the existing private client audit.
            metadata=self.output/('evidence_reviewer_meta_%02d.json'%number)
            if metadata.is_symlink():raise ValueError('COVERAGE_META_SYMLINK_REFUSED')
            if not metadata.is_file():raise ValueError('COVERAGE_MODEL_RECEIPT_REQUIRED')
            meta=json.loads(metadata.read_bytes())
            if meta.get('response_format_type')!='json_schema' or meta.get('response_schema_sha256')!=self.shape_sha:
                raise ValueError('COVERAGE_SCHEMA_NOT_SENT')
            audit.update(finish_reason=meta.get('finish_reason'),response_sha256=hashlib.sha256(raw.encode()).hexdigest())
            if meta.get('finish_reason')!='stop':
                audit.update(status='INCOMPLETE_MODEL_RESPONSE')
            else:
                try:
                    value,corrections=parse(raw)
                    normalized=json.dumps(value,ensure_ascii=False,allow_nan=False)
                except (ValueError,TypeError):audit.update(status='INVALID_MODEL_JSON')
                else:
                    audit.update(status='JSON_PARSED',structural_corrections=corrections)
                    checkpoint(self.output/('typed-coverage-%02d.json'%number),audit)
                    return normalized
            checkpoint(self.output/('typed-coverage-%02d.json'%number),audit)
            current['user_prompt']=request['user_prompt']+'\nReturn one complete JSON object matching the response schema. Preserve every scientific value and exact source passage.'
        raise CoverageOutputExhausted('COVERAGE_OUTPUT_REPAIR_EXHAUSTED')


def review_result(*,result,goal,chat_fn,run_dir):
    from grounding_handoff import reviewed_result
    call=TypedChat(chat_fn,result['evidence_pack'],run_dir)
    try:return reviewed_result(result=result,goal=goal,chat_fn=call,run_dir=run_dir)
    except CoverageOutputExhausted:
        assessment=dict(decision='NEEDS_RETRY',adequate_for_hypothesis_generation=False,
            coverage_review_completed=False,reason='COVERAGE_OUTPUT_REPAIR_EXHAUSTED')
        result['evidence_pack']['coverage_assessment']=assessment
        result['evidence_pack']['coverage_verified']=False
        result.update(status='needs_retry',coverage_assessment=assessment)
        checkpoint(Path(run_dir)/'paper_grounding_result.json',result)
        return result
