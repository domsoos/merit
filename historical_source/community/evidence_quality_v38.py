"""Source-grounded evidence roles; classification confidence is not claim truth."""
import copy
import json
import math

CORE_ROLES = {'Significant','Inferential'}
CORE_STANCES = {'supports','contradicts','constrains'}


def compact(value):
    return ' '.join(str(value or '').split())


def excerpt_check(paper,excerpt):
    source = compact(paper.get('abstract'))
    quote = compact(excerpt)
    return bool(source and quote and quote in source)


def checked_review(original,extract_json,*,claim,papers,chat_fn,seed=701):
    supplied = copy.deepcopy(papers)
    # The current candidate view contains title/abstract, not the full text.
    for paper in supplied:
        paper['fulltext_reviewed'] = False
    by_id = {int(paper['work_id']):paper for paper in supplied}
    result = {}
    for attempt in range(2):
        captured = {}
        def capture(**request):
            request['user_prompt'] += (
                '\nFor each non-rejected paper, add supporting_excerpt: an exact passage copied '
                'from the supplied abstract showing its stated relevance. Do not quote unavailable '
                'full text, invent passages or label a title as experimental evidence. '
                'A Significant or Inferential role must identify specific supported_claim_aspects, '
                'a supports/contradicts/constrains stance, and a scientific rationale. '
                'If no passage justifies the role, use Reject-Unclear. Relevant context may be '
                'Background; it must not be presented as confirmation. '
                'Correct any missing/invalid passage or role from the previous attempt.')
            value = extract_json(chat_fn(**request))
            for item in value.get('reviews') or []:
                try:
                    captured[int(item['work_id'])] = item
                except (KeyError,TypeError,ValueError):
                    pass
            return value
        result = original(claim=claim,papers=supplied,chat_fn=capture,seed=seed+attempt)
        same_claim = compact(result.get('claim')) == compact(claim)
        seen, needs_repair = set(), not same_claim
        for item in result.get('reviews') or []:
            identifier = int(item['work_id'])
            seen.add(identifier)
            raw = captured.get(identifier,{})
            try:
                confidence = float(raw.get('confidence',0))
                if not math.isfinite(confidence) or not 0 <= confidence <= 1:
                    confidence = 0.0
            except (TypeError,ValueError):
                confidence = 0.0
            item['confidence'] = confidence
            paper = by_id[identifier]
            item['evidence_level'] = 'abstract' if compact(paper.get('abstract')) else 'title_only'
            excerpt = str(raw.get('supporting_excerpt') or '').strip()
            valid = excerpt_check(paper,excerpt)
            item['supporting_excerpt'] = excerpt if valid else ''
            item['excerpt_source'] = 'abstract' if valid else None
            item['source_excerpt_verified'] = valid
            role = item.get('role')
            bad_core = role in CORE_ROLES and (not valid or not item.get('supported_claim_aspects')
                or item.get('stance') not in CORE_STANCES or not compact(item.get('rationale')))
            if bad_core or not same_claim:
                item['role'] = 'Reject-Unclear'
                item.setdefault('limitations',[]).append('Requested evidence role lacks a verified source passage or supported aspect.')
                needs_repair = True
            elif role == 'Background' and compact(paper.get('abstract')) and not valid:
                needs_repair = True
        if seen != set(by_id):
            needs_repair = True
        if not needs_repair:
            break
    return result


def checked_pack(original,*,claim,papers,evidence_review,min_confidence=.55,include_background=True):
    if compact(evidence_review.get('claim')) != compact(claim):
        evidence_review = {**evidence_review,'reviews':[]}
    reviewed = {int(item['work_id']):item for item in evidence_review.get('reviews') or []}
    evidence_review = {**evidence_review,'reviews':list(reviewed.values())}
    pack = original(claim=claim,papers=papers,evidence_review=evidence_review,
                    min_confidence=min_confidence,include_background=include_background)
    entries, context, leads, seen = [], [], [], set()
    for entry in pack['papers']:
        identifier = int(entry['work_id'])
        if identifier in seen:
            continue
        seen.add(identifier)
        item = reviewed[identifier]
        confidence = item.get('confidence',0)
        if not isinstance(confidence,(int,float)) or not math.isfinite(confidence) or not min_confidence <= confidence <= 1:
            continue
        valid = excerpt_check(entry,item.get('supporting_excerpt'))
        evidence = entry['evidence']
        entry['openalex_id'] = 'https://openalex.org/W'+str(identifier)
        evidence.update(supporting_excerpt=item.get('supporting_excerpt') if valid else None,
                        excerpt_source='abstract' if valid else None,source_excerpt_verified=valid,
                        evidence_level='abstract' if compact(entry.get('abstract')) else 'title_only')
        if evidence['role'] in CORE_ROLES:
            if valid and evidence.get('stance') in CORE_STANCES and evidence.get('supported_claim_aspects') and compact(evidence.get('rationale')):
                entries.append(entry)
        elif valid:
            context.append(entry)
        else:
            leads.append(entry)
    pack.update(papers=entries+context,paper_count=len(entries)+len(context),
                substantive_paper_count=len(entries),
                supporting_paper_count=sum(p['evidence']['stance'] == 'supports' for p in entries),
                contradicting_paper_count=sum(p['evidence']['stance'] == 'contradicts' for p in entries),
                constraining_paper_count=sum(p['evidence']['stance'] == 'constrains' for p in entries),
                background_paper_count=len(context),
                literature_leads=leads,literature_lead_count=len(leads),
                coverage_verified=False)
    return pack


def review_evidence(**kwargs):
    from . import evidence_review_original_v38 as original
    return checked_review(original.review_evidence,original._extract_json,**kwargs)


def build_evidence_pack(**kwargs):
    from .evidence_pack_original_v38 import build_evidence_pack as original
    return checked_pack(original,**kwargs)
