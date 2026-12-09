"""Normalize search-supported novelty; absence of search results is not global proof."""
import copy
import re
from urllib.parse import urlsplit
from contracts import NOVELTY_POLICY, fingerprint


def _quoted(finding,records):
    refs = finding.get('records') or []
    if not isinstance(refs,list) or not refs:
        return False
    for item in refs:
        if not isinstance(item,dict) or item.get('record_id') not in records:
            return False
        record = records[item['record_id']]
        url = urlsplit(str(record.get('url') or ''))
        if url.scheme not in {'http','https'} or not url.hostname or url.username or url.password:
            return False
        text = ' '.join(str(record.get('content') or '').split())
        quote = ' '.join(str(item.get('excerpt') or '').split())
        if not quote or quote not in text:
            return False
    return True


def assess(response,search_bundle):
    records = {item['id']:item for item in search_bundle.get('records',[])}
    receipts = list(search_bundle.get('receipts') or [])
    facts, unknown = {}, []
    identity = search_bundle.get('candidate_identity_sha256')
    identified = isinstance(identity,str) and re.fullmatch(r'[0-9a-f]{64}',identity) is not None
    dated = isinstance(search_bundle.get('as_of'),str) and bool(search_bundle['as_of'].strip())
    required = ('material_reported','experimental_characterization','computational_characterization','application_reported')
    for key in required:
        finding = response.get(key) or {}
        value = finding.get('value')
        if value is True:
            facts[key] = True if _quoted(finding,records) else None
        elif value is False:
            valid = [item for item in receipts if item.get('scope') == key
                     and item.get('status') == 'complete' and item.get('all_time') is True
                     and identified and dated and item.get('query') and item.get('id')
                     and item.get('as_of') == search_bundle.get('as_of')
                     and item.get('candidate_identity_sha256') == identity]
            families = {item.get('family') for item in valid}
            expected = {'literature'} if key == 'application_reported' else {'literature','materials_database'}
            facts[key] = False if expected.issubset(families) else None
        else:
            facts[key] = None
        if facts[key] is None:
            unknown.append(key)
    eligible = []
    if facts['material_reported'] is False and facts['experimental_characterization'] is False and facts['computational_characterization'] is False:
        eligible.append('N1')
    if facts['material_reported'] is True and facts['application_reported'] is False:
        eligible.append('N2')
    if facts['experimental_characterization'] is True and facts['computational_characterization'] is False:
        eligible.append('N3')
    ordered = [tier for tier in NOVELTY_POLICY['priority_order'] if tier in eligible]
    return {'schema':'merit-materials-novelty-assessment-v1',
            'policy_sha256':fingerprint(NOVELTY_POLICY),
            'candidate_identity_sha256':search_bundle.get('candidate_identity_sha256'),
            'as_of':search_bundle.get('as_of'),
            'status':'SUPPORTED_WITHIN_SEARCH_SCOPE' if ordered else 'UNRESOLVED',
            'preferred_tier':ordered[0] if ordered else None,'eligible_tiers':ordered,
            'facts':facts,'unresolved_facts':unknown,
            'search_receipts':copy.deepcopy(receipts),
            'scope_statement':NOVELTY_POLICY['negative_search_claim'],
            'global_novelty_proven':False}
