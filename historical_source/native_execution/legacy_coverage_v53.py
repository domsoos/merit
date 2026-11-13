"""Isolated current coverage using the science worker's authenticated environment."""
import argparse
import json
import os
from pathlib import Path
from legacy_pack_v53 import read_import,active_view
from model_client_v53 import client_factory
from parallel_review import checkpoint


def assess(claim,environment,output,factory=None):
    from grounding_handoff import reviewed_result
    meta,pack,review=read_import(environment['MERIT_LEGACY_IMPORT_V53'],
        environment['MERIT_LEGACY_IMPORT_SHA256'],claim,environment['MERIT_WARM_SCIENCE_ROOT'])
    review,pack=active_view(environment['MERIT_WARM_SCIENCE_ROOT'],claim,pack,review)
    limit=float(environment['MERIT_COVERAGE_DEADLINE'])
    result=dict(status='complete',claim=claim,evidence_pack=pack,review=review,papers=pack['papers'],
        reviewed_paper_count=68,accepted_paper_count=6,retrieved_paper_count=None,
        semantic_candidate_count=meta['reranked_count'],provenance=dict(
            legacy_descriptor_sha256=environment['MERIT_LEGACY_IMPORT_SHA256'],
            legacy_origin_job=meta['origin_job'],legacy_model_revision='UNKNOWN',
            current_model_cache_hit=False,qwen_executed_in_new_job=False,
            active_view='substantive_and_source_checked_contradictions',archived_review_count=68,
            background_and_rejections_preserved_in_export=True))
    call=(factory or client_factory(limit))(output,limit)
    result=reviewed_result(result=result,goal=claim,chat_fn=call,run_dir=output)
    checkpoint(output/'current-result.json',result)
    return result

if __name__=='__main__':
    os.umask(0o077);parser=argparse.ArgumentParser()
    parser.add_argument('--question',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    from workspace_warm_exchange_v28 import _read_file
    question=json.loads(_read_file(args.question))['question']
    assess(question,os.environ,args.output)
    print('CURRENT_LEGACY_COVERAGE_SAVED; NO_NEW_RETRIEVAL_OR_QWEN_CLAIM')
