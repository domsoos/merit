"""Versioned website protocols; the historical ResearchBench ablation is separate."""
import hashlib
import json

PROTOCOL_VERSION = 'merit-website-community-v1'
ALIASES = ('A','B','C','D')
NOVELTY_POLICY = {
    'id':'merit-materials-novelty-priority-v1',
    'priority_order':['N1','N2','N3'],
    'tiers':{
        'N1':{'label':'Previously unreported materials',
              'requirement':'No prior material report, experimental characterization or computational characterization found in a documented search.'},
        'N2':{'label':'Known materials for new applications',
              'requirement':'The material is known; the proposed material/application combination has not been found in the documented search.'},
        'N3':{'label':'Experimentally known materials without prior computational characterization',
              'requirement':'Experimental characterization is documented and no prior computational characterization is found in the documented search.'}},
    'negative_search_claim':'No prior report found in the searched sources as of the recorded cutoff; not proof of universal absence.',
    'grounding_rule':'Novel materials may be motivated by relevant mechanisms and analogues. Do not claim that an analogy verifies the proposed material.',
    'search_time_scope':'all available years through the recorded cutoff',
    'fixed_tier_quotas':None,
}

DESCRIPTIONS = {
    'C0':'Independent native hypotheses and blind final synthesis. No peer communication.',
    'C1':'One anonymous cross-review round, followed by synthesis.',
    'C2':'Anonymous peer critique, targeted rebuttal, then synthesis.',
    'C3':'C2 plus individual hypothesis revisions, then synthesis.',
    'C4':'Community planning, evidence exchange, debate, one bounded evolution round, and synthesis.',
}


def stages(level):
    if level not in DESCRIPTIONS:
        raise ValueError('UNKNOWN_COMMUNITY_LEVEL')
    result = []
    def add(kind,actors):
        result.extend({'kind':kind,'actor':actor} for actor in actors)
    if level == 'C4':
        add('planning',('coordinator',))
        add('evidence_exchange',ALIASES)
    if level != 'C0':
        add('cross_review',ALIASES)
    if level in {'C2','C3','C4'}:
        add('rebuttal',ALIASES)
    if level in {'C3','C4'}:
        add('revision',ALIASES)
    if level == 'C4':
        add('evolution',ALIASES)
    add('synthesis',('coordinator',))
    return result


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()


def fingerprint(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def protocol_manifest():
    return {'schema':PROTOCOL_VERSION,'definitions':DESCRIPTIONS,
            'stages':{level:stages(level) for level in DESCRIPTIONS},
            'initial_generation':'Four existing native frameworks; frozen before Community stages.',
            'coordination_backend':'Glimmer role contexts; not native-framework continuation APIs.',
            'c4_planning_scope':'Plan Community refinement of the shared initial proposals.',
            'shared_evidence':'One immutable EvidencePack per problem and study snapshot.',
            'evolution_rounds':1,
            'novelty_policy_sha256':fingerprint(NOVELTY_POLICY)}
