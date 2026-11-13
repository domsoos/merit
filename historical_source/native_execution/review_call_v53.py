"""Preserve the existing per-paper fallback without retrying auth/integrity errors."""
import json

RECOVERABLE={'EVIDENCE_REVIEW_EMPTY_RESPONSE','EVIDENCE_REVIEW_JSON_NOT_FOUND',
    'EVIDENCE_REVIEW_JSON_NOT_OBJECT','INCOMPLETE_REVIEW_BATCH',
    'REVIEW_QUESTION_OR_SCHEMA_CHANGED','REVIEW_BATCH_SOURCE_IDS_CHANGED',
    'EVIDENCE_REVIEW_EXCEEDS_MODEL_CONTEXT'}


def call(job,audit,deadline,api,factory):
    try:
        return api.review(job,factory(audit,deadline))
    except ValueError as primary:
        if len(job['papers'])<=1 or not (isinstance(primary,json.JSONDecodeError) or str(primary) in RECOVERABLE):
            raise
        reviews=[]
        for sub_index,paper in enumerate(job['papers'],1):
            directory=audit/('single-%03d'%sub_index)
            directory.mkdir(mode=0o700,exist_ok=False)
            single=dict(job,papers=[paper],seed=900+(job['batch_index']+1)*10+sub_index)
            value=api.review(single,factory(directory,deadline))
            reviews.extend(value['reviews'])
        result=dict(schema=api.schema,claim=job['claim'],reviews=reviews)
        api.validate(job,result)
        return result
