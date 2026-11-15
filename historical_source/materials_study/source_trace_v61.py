"""Build a source ledger from supplied records, without inventing citations."""
import hashlib
import json
import re
from urllib.parse import urlsplit


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()


def fingerprint(value):return hashlib.sha256(canonical(value)).hexdigest()


def need(value,code):
    if not value:raise ValueError(code)


def source_url(paper):
    for value in (paper.get('url'),paper.get('doi_url'),paper.get('doi')):
        if not isinstance(value,str) or not value.strip():continue
        value=value.strip()
        if re.fullmatch(r'10\.[0-9]{4,9}/[^\s]+',value):value='https://doi.org/'+value
        try:parsed=urlsplit(value)
        except ValueError:continue
        if parsed.scheme in {'https','http'} and parsed.hostname and not parsed.username and not parsed.password:
            return value
    need(type(paper.get('work_id')) is int and paper['work_id']>0,'KNOWN_PAPER_ID_REQUIRED')
    return 'https://openalex.org/W'+str(paper['work_id'])


def ledger(result,pack,validate):
    need(result.get('status')=='COMPLETED' and result.get('community_executed') is True
         and result.get('backend')=='live','COMPLETED_LIVE_RESULT_REQUIRED')
    need(result.get('goal')==pack.get('claim') and result.get('evidence_sha256')==fingerprint(pack),
         'RESULT_PACK_BINDING_CHANGED')
    rows=pack.get('papers') or []
    need(rows and all(type(p.get('work_id')) is int and p['work_id']>0 for p in rows),'PAPER_IDS_REQUIRED')
    papers={p['work_id']:p for p in rows};need(len(papers)==len(rows),'DUPLICATE_PAPER_ID')
    final=result['result'];validate('synthesis',final,'coordinator',papers)
    sources=[]
    for paper in rows:
        abstract=paper.get('abstract') or '';need(isinstance(abstract,str),'ABSTRACT_TEXT_REQUIRED')
        sources.append(dict(work_id=paper['work_id'],title=paper.get('title') or paper.get('display_name') or 'Evidence paper',
            url=source_url(paper),abstract=abstract,source_sha256=fingerprint(paper),
            evidence_level='abstract' if abstract else 'title_only'))
    links=[]
    for index,link in enumerate(final['evidence_links'],1):
        paper=papers[link['work_id']]
        links.append(dict(id='E'+str(index),work_id=paper['work_id'],statement=link['statement'],
            relationship=link['relationship'],excerpt=link['excerpt'],source_sha256=fingerprint(paper),
            url=source_url(paper),excerpt_match='NORMALIZED_WHITESPACE_SUBSTRING',
            statement_truth_independently_verified=False))
    return dict(schema='merit-source-trace-v61',result_sha256=fingerprint(result),evidence_sha256=fingerprint(pack),
        sources=sources,evidence_links=links,
        validation_scope='Known source IDs, original supplied passages and recorded evidence relationships.',
        exhaustive_claim_coverage=False,full_text_verified=False,scientific_claims_verified=False,
        unlinked_text_policy='Unlinked statements and novel predictions are not certified as literature-supported.',
        retrieval_provenance_scope='The frozen supplied EvidencePack; no new search is asserted.')


def display(result,pack,trace):
    """Use the immutable final synthesis, never the native overview as the study item."""
    need(trace['result_sha256']==fingerprint(result) and trace['evidence_sha256']==fingerprint(pack),
         'TRACE_DISPLAY_BINDING_CHANGED')
    final=result['result'];sections=[]
    for key,label in (('hypothesis','Hypothesis'),('mechanism','Mechanism'),('predicted_outcome','Predicted outcome'),('falsification_test','Falsification test')):
        sections.append(label+':\n'+final[key])
    for key,label in (('assumptions','Assumptions'),('evidence_gaps','Evidence gaps')):
        need(isinstance(final.get(key),list) and all(isinstance(x,str) for x in final[key]),'TEXT_LIST_REQUIRED')
        sections.append(label+':\n'+('\n'.join('- '+x for x in final[key]) or 'None recorded.'))
    sections.append('Evidence use:\n'+'\n\n'.join('['+x['id']+'; W'+str(x['work_id'])+'] '+x['relationship']+': '+x['statement']+'\nCited passage: '+x['excerpt']+'\nSource: '+x['url'] for x in trace['evidence_links']))
    sections.append('Novelty target: '+final['novelty_target']+'; independent novelty assessment pending.')
    sections.append('Validation status: '+final['validation_status']+'. Source passages are checked against supplied abstracts; predictions and scientific support require review.')
    cards=[dict(title='[W'+str(p['work_id'])+'] '+p['title'],url=p['url'],excerpt=p['abstract'],evidence_level=p['evidence_level']) for p in trace['sources']]
    return dict(research_question=result['goal'],hypothesis='\n\n'.join(sections),sources=cards)

def check_protocols(runtime):
    import time,tempfile
    from pathlib import Path
    goal='SYNTHETIC CPU QUESTION';passage='This synthetic abstract passage is used only to verify the source-reference contract.'
    pack=dict(claim=goal,papers=[dict(work_id=1,abstract=passage,evidence=dict(role='Significant',stance='supports',confidence=.9,source_excerpt_verified=True))])
    initial={a:dict(hypothesis='SYNTHETIC '+a) for a in 'ABCD'};counts=[];calls=[]
    def invoke(**request):
        payload=json.loads(request['user_prompt']);value=payload['required_schema'];stage=payload['context']['stage'];calls.append(stage)
        if stage in {'evidence_exchange','revision','evolution','synthesis'}:
            value['evidence_links']=[dict(work_id=1,statement='Synthetic mechanistic motivation',excerpt=passage,relationship='analogy')]
        return dict(model='CPU_FIXTURE',finish_reason='stop',content=value,usage=dict(total_tokens=10))
    with tempfile.TemporaryDirectory(prefix='merit-study-protocol-cpu-') as td:
        options=dict(goal=goal,initial=initial,evidence_pack=pack,invoke=invoke,model='CPU_FIXTURE',
            model_revision='CPU_FIXTURE',backend='test_fixture',seed=10000,deadline=time.monotonic()+60)
        for level in ('C0','C1','C2','C3','C4'):
            result=runtime.engine.run_community(level=level,output=Path(td)/level,**options)
            if result['status']!='COMPLETED' or result.get('eligible_scientific_result') is not False:raise ValueError('CPU_PROTOCOL_FAILED')
            counts.append(result['completed_stages'])
        before=len(calls)
        runtime.engine.run_community(level='C4',output=Path(td)/'C4',**options)
        if counts!=[1,5,9,13,22] or len(calls)!=before or before!=50:raise ValueError('CPU_PROTOCOL_OR_RESUME_COUNT_CHANGED')
    print('INSTALLED_C0_C4_CPU=PASS; STAGES=1,5,9,13,22; SYNTHETIC_ONLY; MODEL_CALLS=0')

