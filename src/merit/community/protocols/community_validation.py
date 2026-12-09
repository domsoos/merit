"""Validate role outputs against the frozen, source-checked EvidencePack."""
import math
from .contracts import ALIASES, NOVELTY_POLICY


class ModelOutputIssue(ValueError):
    pass


def text(value, label):
    if not isinstance(value, str) or not value.strip() or len(value) > 12000:
        raise ModelOutputIssue('INVALID_' + label)


def items(value, label):
    if not isinstance(value, list) or len(value) > 100:
        raise ModelOutputIssue('INVALID_' + label)


def evidence_links(links, papers, *, substantive=False):
    items(links, 'EVIDENCE_LINKS')
    found = False
    for item in links:
        if not isinstance(item, dict) or type(item.get('work_id')) is not int or item['work_id'] not in papers:
            raise ModelOutputIssue('UNKNOWN_SOURCE_REFERENCE')
        source = papers[item['work_id']]
        quote = ' '.join(str(item.get('excerpt') or '').split())
        abstract = ' '.join(str(source.get('abstract') or '').split())
        if len(quote) < 20 or quote not in abstract:
            raise ModelOutputIssue('SOURCE_EXCERPT_MISMATCH')
        text(item.get('statement'), 'CITED_STATEMENT')
        relation = item.get('relationship')
        if not isinstance(relation, str) or relation not in {'supports', 'analogy', 'constrains', 'contradicts', 'background'}:
            raise ModelOutputIssue('INVALID_EVIDENCE_RELATIONSHIP')
        evidence = source.get('evidence') or {}
        role = evidence.get('role')
        if role == 'Background' and relation not in {'background', 'analogy'}:
            raise ModelOutputIssue('CONTEXT_IS_NOT_DIRECT_SUPPORT')
        if evidence.get('stance') == 'contradicts' and relation not in {'contradicts', 'constrains'}:
            raise ModelOutputIssue('CONTRADICTING_SOURCE_IS_NOT_SUPPORT')
        confidence = evidence.get('confidence')
        verified = (evidence.get('source_excerpt_verified') is True
                    and type(confidence) in {int, float} and math.isfinite(confidence)
                    and .55 <= confidence <= 1)
        found |= verified and role in {'Significant', 'Inferential'} and relation in {'supports', 'analogy', 'constrains'}
    if substantive and not found:
        raise ModelOutputIssue('SUBSTANTIVE_MECHANISTIC_EVIDENCE_REQUIRED')


def validate(kind, value, actor, papers, *, expected_reviews=()):
    if not isinstance(value, dict):
        raise ModelOutputIssue('JSON_OBJECT_REQUIRED')
    if kind == 'planning':
        items(value.get('agenda'), 'AGENDA'); items(value.get('evidence_gaps'), 'EVIDENCE_GAPS')
        if not value['agenda'] or any(not isinstance(x, str) or not x.strip() for x in value['agenda']):
            raise ModelOutputIssue('COMMUNITY_AGENDA_REQUIRED')
    elif kind == 'cross_review':
        reviews = value.get('reviews'); items(reviews, 'REVIEWS')
        if (len(reviews) != 3 or any(not isinstance(x, dict) or x.get('target') not in ALIASES for x in reviews)
                or {x['target'] for x in reviews} != set(ALIASES) - {actor}):
            raise ModelOutputIssue('REVIEW_EACH_PEER_ONCE_AND_NEVER_SELF')
        for review in reviews:
            text(review.get('critique'), 'CRITIQUE'); text(review.get('test'), 'DISCRIMINATING_TEST')
            evidence_links(review.get('evidence_links', []), papers)
    elif kind == 'rebuttal':
        text(value.get('response'), 'REBUTTAL')
        addressed = value.get('addressed_reviews'); items(addressed, 'ADDRESSED_REVIEWS')
        if (not expected_reviews or any(not isinstance(x, str) for x in addressed)
                or sorted(addressed) != sorted(expected_reviews)):
            raise ModelOutputIssue('REBUTTAL_MUST_ADDRESS_EACH_INCOMING_REVIEW')
        evidence_links(value.get('evidence_links', []), papers)
    elif kind == 'evidence_exchange':
        evidence_links(value.get('evidence_links'), papers, substantive=True)
        items(value.get('uncertainties'), 'UNCERTAINTIES')
    elif kind in {'revision', 'evolution', 'synthesis'}:
        for field in ('hypothesis', 'mechanism', 'predicted_outcome', 'falsification_test'):
            text(value.get(field), field.upper())
        evidence_links(value.get('evidence_links'), papers, substantive=True)
        items(value.get('assumptions'), 'ASSUMPTIONS'); items(value.get('evidence_gaps'), 'EVIDENCE_GAPS')
        if value.get('validation_status') != 'HYPOTHESIS_ONLY':
            raise ModelOutputIssue('NO_UNPERFORMED_EXPERIMENT_OR_SIMULATION_CLAIM')
        if value.get('novelty_target') not in NOVELTY_POLICY['priority_order']:
            raise ModelOutputIssue('NOVELTY_TARGET_REQUIRED')
        if kind == 'evolution':
            parents = value.get('parent_aliases'); items(parents, 'PARENT_ALIASES')
            if not parents or any(x not in ALIASES for x in parents):
                raise ModelOutputIssue('EVOLUTION_LINEAGE_REQUIRED')
    else:
        raise ModelOutputIssue('UNKNOWN_PROTOCOL_STAGE')
