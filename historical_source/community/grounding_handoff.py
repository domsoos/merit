"""Apply source guards and a relevance review to the existing grounding loop."""
from functools import partial
import json
from pathlib import Path
from coverage_assessment import assess_pack


def evidence_api():
    from evidence_review_original_v38 import review_evidence, _extract_json
    from evidence_pack_original_v38 import build_evidence_pack
    from evidence_quality_v38 import checked_pack, checked_review
    return (partial(checked_review, review_evidence, _extract_json),
            partial(checked_pack, build_evidence_pack))


def reviewed_result(*, result, goal, chat_fn, run_dir):
    from community_journal import atomic
    pack = result.get('evidence_pack')
    if not isinstance(pack, dict) or pack.get('claim') != goal:
        raise ValueError('EVIDENCE_QUESTION_MISMATCH')
    directory = Path(run_dir)
    assessment = assess_pack(goal=goal, pack=pack, chat_fn=chat_fn,
                             output=directory / 'coverage-assessment.json')
    pack['coverage_assessment'] = assessment
    # The old publication flag described adequacy too strongly; retain the explicit limits.
    pack['coverage_verified'] = False
    core = [p for p in pack.get('papers') or []
            if (p.get('evidence') or {}).get('role') in {'Significant', 'Inferential'}]
    result.update(evidence_pack=pack, papers=pack.get('papers', []), accepted_paper_count=len(core),
                  coverage_assessment=assessment, paper_count_target_is_soft=True)
    adequate = assessment.get('adequate_for_hypothesis_generation') is True
    result['status'] = 'complete' if adequate else {
        'NEEDS_RETRY': 'needs_retry', 'NEEDS_CLARIFICATION': 'needs_clarification',
    }.get(assessment['decision'], 'insufficient_evidence')
    atomic(directory / 'paper_grounding_result.json', result)
    return result


def session_assessment(result):
    pack = result.get('evidence_pack') or {}
    return pack.get('coverage_assessment') or {}


def evidence_ready(result):
    from contracts import fingerprint
    assessment = session_assessment(result)
    pack = dict(result.get('evidence_pack') or {})
    pack.pop('coverage_assessment', None)
    return (assessment.get('coverage_review_completed') is True
            and assessment.get('adequate_for_hypothesis_generation') is True
            and assessment.get('evidence_pack_sha256') == fingerprint(pack)
            and bool((result.get('evidence_pack') or {}).get('papers')))


def evidence_summary(pack):
    from science_session_legacy_v29 import public_papers
    titles = public_papers(pack)
    for public, original in zip(titles, pack.get('papers') or []):
        evidence = original.get('evidence') or {}
        public.update(role=evidence.get('role'), stance=evidence.get('stance'),
                      excerpt=evidence.get('supporting_excerpt'), evidence_level='abstract',
                      source_excerpt_verified=evidence.get('source_excerpt_verified') is True)
    return titles
