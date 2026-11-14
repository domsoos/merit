"""Use the audited current-model coverage assessment without another model call."""
import json
import os
from pathlib import Path
from context_policy import read,sha,canonical,replay,VERSION


def review_result(*,result,goal,chat_fn,run_dir):
    root=Path(os.environ['MERIT_WARM_SCIENCE_ROOT'])
    proof=json.loads(read(os.environ['MERIT_CURRENT_COVERAGE_V56'],os.environ['MERIT_CURRENT_COVERAGE_SHA_V56']))
    pack=result['evidence_pack']
    if (proof.get('policy')!=VERSION or proof.get('question_sha256')!=sha(goal.encode())
            or proof.get('input_evidence_sha256')!=sha(canonical(pack))
            or proof.get('model_binding_sha256')!=os.environ['MERIT_CONTEXT_MODEL_BINDING_V56']):
        raise ValueError('CURRENT_COVERAGE_CHECKPOINT_BINDING_CHANGED')
    assessment=replay(root,proof['source_directory'],goal,pack,os.environ['MERIT_OPENAI_MODEL'])
    if assessment!=proof['assessment']:raise ValueError('CURRENT_COVERAGE_REPLAY_CHANGED')
    pack.update(coverage_assessment=assessment,coverage_verified=False)
    result.update(status='complete',coverage_assessment=assessment)
    from parallel_review import checkpoint
    checkpoint(Path(run_dir)/'paper_grounding_result.json',result)
    return result
