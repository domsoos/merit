"""Replay and validate the existing source-bound coverage decision."""
import hashlib
from parallel_review import canonical,checkpoint


def checked_coverage(*,current,claim,api,directory,assess,deadline):
    frozen_pack=canonical(current['evidence_pack'])
    pack_sha=hashlib.sha256(frozen_pack).hexdigest()
    saved_path=directory/'completed.json'
    if saved_path.is_symlink():raise ValueError('COVERAGE_CACHE_SYMLINK_REFUSED')
    if saved_path.exists():
        saved=__import__('json').loads(saved_path.read_bytes())
        if saved.get('key')!=pack_sha or saved.get('result_sha256')!=hashlib.sha256(canonical(saved.get('result'))).hexdigest():
            raise ValueError('COVERAGE_CHECKPOINT_BINDING_FAILED')
        assessed=saved['result']
    else:
        import tempfile
        from pathlib import Path
        attempt=Path(tempfile.mkdtemp(prefix='attempt-',dir=directory))
        assessed=assess(current,attempt,deadline)
    if assessed.get('claim')!=claim:raise ValueError('COVERAGE_QUESTION_CHANGED')
    assessed_pack=dict(assessed.get('evidence_pack') or {})
    assessment=assessed_pack.pop('coverage_assessment',{})
    if canonical(assessed_pack)!=frozen_pack:raise ValueError('COVERAGE_CHANGED_CHECKED_PACK')
    if assessment.get('coverage_review_completed') is True:
        if assessment.get('evidence_pack_sha256')!=pack_sha:raise ValueError('COVERAGE_PACK_HASH_CHANGED')
        api.validate_coverage(assessment,claim,assessed_pack)
        if assessment.get('adequate_for_hypothesis_generation') is not (assessment.get('decision')=='ADEQUATE_FOR_HYPOTHESIS'):
            raise ValueError('COVERAGE_ADMISSION_FLAG_CHANGED')
        checkpoint(saved_path,dict(key=pack_sha,result=assessed,
            result_sha256=hashlib.sha256(canonical(assessed)).hexdigest()))
    elif assessment.get('adequate_for_hypothesis_generation') is True:
        raise ValueError('UNCHECKED_COVERAGE_CANNOT_ADMIT')
    else:
        checkpoint(directory/('incomplete-'+hashlib.sha256(canonical(assessed)).hexdigest()+'.json'),assessed)
        return assessed
    return assessed
