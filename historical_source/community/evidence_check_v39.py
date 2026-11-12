"""CPU fixtures against the pinned original evidence code; no model calls."""
import copy,json,sys,tempfile
from pathlib import Path
stage,scratch=map(Path,sys.argv[1:])
sys.path.insert(0,str(stage))
sys.path.insert(0,str(stage/'semantic_grounding_v38'))
from evidence_review_original_v38 import review_evidence,_extract_json
from evidence_pack_original_v38 import build_evidence_pack
from evidence_quality_v38 import checked_review,checked_pack
from grounding_handoff import reviewed_result,evidence_ready

goal="ENGINEERING FIXTURE: propose a material with Young's modulus > 300 GPa."
quote='Engineering fixture: lattice modes couple to the elastic response of the material.'
paper={'work_id':7,'title':'ENGINEERING FIXTURE ONLY','abstract':quote}
item={'work_id':7,'role':'Inferential','stance':'supports','confidence':.9,
      'supported_claim_aspects':['elastic mechanism'],'limitations':[],
      'rationale':'A mechanistic analogy to evaluate.','supporting_excerpt':quote}
def pack(changes):
    row={**copy.deepcopy(item),**changes}
    review=checked_review(review_evidence,_extract_json,claim=goal,papers=[paper],
        chat_fn=lambda **_: {'claim':goal,'reviews':[row]})
    return checked_pack(build_evidence_pack,claim=goal,papers=[paper],evidence_review=review)
good=pack({})
assert good['supporting_paper_count']==1 and not good['coverage_verified']
assert pack({'supporting_excerpt':'A fabricated passage not in the supplied abstract.'})['supporting_paper_count']==0
context=pack({'role':'Background','stance':'background'})
assert context['background_paper_count']==1 and context['substantive_paper_count']==0
opposed=pack({'stance':'contradicts'})
assert opposed['contradicting_paper_count']==1 and opposed['supporting_paper_count']==0
print('REAL_EVIDENCE_SCHEMA_AND_SOURCE_GUARDS=PASS; FIXTURE_INPUTS_ONLY')
assessment={'scientific_question':goal,'decision':'ADEQUATE_FOR_HYPOTHESIS',
    'aspects':[{'question_excerpt':goal,'relevant_context_available':True,
       'source_links':[{'work_id':7,'excerpt':quote,'connection':'mechanistic_analogy',
                       'rationale':'A mechanism to test, not proof of the target.'}]}],
    'gaps':[],'unverified_targets':['The modulus target remains untested.'],
    'clarification_questions':[]}
with tempfile.TemporaryDirectory(prefix='evidence-v39-cpu-',dir=scratch) as root:
    result=reviewed_result(result={'evidence_pack':good},goal=goal,
        chat_fn=lambda **_: json.dumps(assessment),run_dir=Path(root))
    assert evidence_ready(result)
    assert not result['coverage_assessment']['scientific_claim_verified']
    altered=copy.deepcopy(result);altered['evidence_pack']['papers'][0]['abstract']+=' changed'
    assert not evidence_ready(altered)
print('RELEVANCE_HANDOFF_AND_EVIDENCE_HASH_BINDING=PASS; FIXTURE_REVIEW_ONLY')
print('BATCH_6_EVIDENCE_CHECK=PASS; MODELS_LOADED=0; JOBS_SUBMITTED=0; WEBSITE_UNCHANGED')
