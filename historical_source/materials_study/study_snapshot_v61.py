"""Freeze the existing real quartet and syntheses without editing old records."""
import json
from pathlib import Path
from source_trace_v61 import canonical,fingerprint,need,ledger,display
from study_bindings_v61 import read,sha,write,audit

def quartet(attempt,pack,initial):
    attempt=Path(attempt);request_raw=read(attempt/'native-input.json');request=json.loads(request_raw)
    manifest_raw=read(attempt/'native/native-manifest.json');manifest=json.loads(manifest_raw)
    evidence=request['metadata']['evidence_pack']
    need(json.loads(evidence)==pack and request['metadata']['evidence_pack_sha256']==sha(evidence.encode())
         and manifest['evidence_sha256']==sha(evidence.encode()) and manifest['request_sha256']==sha(request_raw),'NATIVE_EVIDENCE_BINDING_CHANGED')
    rows=manifest['systems'];need(len(rows)==4 and {r['system'] for r in rows}=={'direct','cosci','robin','sakana'},'FOUR_NATIVE_RESULTS_REQUIRED')
    original=json.loads(read(attempt/'native-provenance.json'))['outputs']
    need(len(original)==4 and set(initial)==set('ABCD'),'FOUR_ORIGINAL_ALIASES_REQUIRED')
    aliases={}
    for alias,item in zip('ABCD',original):
        system=item['system'];folder=attempt/'native'/system;raw=read(folder/'result.json');result=json.loads(raw)
        row=next(r for r in rows if r['system']==system)
        need(row['completed'] is True and row['result_sha256']==sha(raw) and item['artifact_sha256']==sha(raw)
             and (folder/'SUCCESS').is_file() and not (folder/'SUCCESS').is_symlink(),'PROVEN_NATIVE_COMPLETION_REQUIRED')
        views=[result]+[result[k] for k in ('result','output') if isinstance(result.get(k),dict)]
        text=next((v.get('final_hypothesis') or v.get('hypothesis') for v in views if isinstance(v.get('final_hypothesis') or v.get('hypothesis'),str)),None)
        need(text==item['text'] and initial[alias]==dict(hypothesis=text),'ORIGINAL_ALIAS_TEXT_CHANGED');aliases[alias]=system
    need(len(set(aliases.values()))==4,'DISTINCT_NATIVE_SYSTEMS_REQUIRED')
    return dict(native_manifest_sha256=sha(manifest_raw),native_request_sha256=sha(request_raw),alias_systems=aliases,
        model_revision=manifest.get('model_revision'),native_model_seed_propagation='NOT_VERIFIED')


def snapshot(runtime,attempt,destination,model,revision):
    attempt,destination=Path(attempt),Path(destination)
    pack_raw=read(attempt/'evidence-pack.json');pack=json.loads(pack_raw)
    need(pack.get('claim') and pack.get('papers'),'FROZEN_EVIDENCE_REQUIRED')
    coverage=pack.get('coverage_assessment') or {};base=dict(pack);base.pop('coverage_assessment',None)
    need(coverage.get('coverage_review_completed') is True and coverage.get('adequate_for_hypothesis_generation') is True
         and coverage.get('evidence_pack_sha256')==fingerprint(base),'SOURCE_BOUND_COVERAGE_REQUIRED')
    original=json.loads(read(attempt/'native-provenance.json'))['outputs']
    initial={chr(65+i):dict(hypothesis=x['text']) for i,x in enumerate(original)}
    native=quartet(attempt,pack,initial);need(native['model_revision']==revision,'NATIVE_MODEL_REVISION_CHANGED')
    result,receipt=audit(runtime,attempt/'community',pack,initial,'C0',10000,model,revision)
    trace=ledger(result,pack,runtime.validation.validate);projection=display(result,pack,trace)
    inputs=destination/'inputs'
    for name,raw in (('evidence-pack.json',pack_raw),('initial.json',canonical(initial)),('native-binding.json',canonical(native))):write(inputs/name,raw)
    for name in ('native-input.json','native-provenance.json','native/native-manifest.json'):
        write(inputs/name,read(attempt/name))
    for system in ('direct','cosci','robin','sakana'):
        write(inputs/'native'/system/'result.json',read(attempt/'native'/system/'result.json'))
        write(inputs/'native'/system/'SUCCESS',read(attempt/'native'/system/'SUCCESS'))
    source=attempt/'community';target=destination/'C0'
    for path in sorted(source.rglob('*')):
        need(not path.is_symlink(),'COMMUNITY_SYMLINK_REFUSED')
        if path.is_file() and path.suffix=='.json':write(target/path.relative_to(source),read(path))
    # Re-audit the copied tree; copying is not a model execution.
    copied,copied_receipt=audit(runtime,target,pack,initial,'C0',10000,model,revision)
    need(copied==result and copied_receipt==receipt,'COPIED_COMMUNITY_AUDIT_CHANGED')
    for name,value in (('source-trace.json',trace),('review-display.json',projection),('execution-audit.json',receipt)):
        write(destination/'C0-export'/name,canonical(value))
    binding=dict(schema='merit-frozen-study-case-v61',problem='q5_lfp_barrier',seed=10000,
        runtime_manifest_sha256=runtime.manifest_sha256,question_sha256=sha(pack['claim'].encode()),
        evidence_sha256=fingerprint(pack),evidence_artifact_sha256=sha(pack_raw),initial_sha256=fingerprint(initial),
        source_attempt=str(attempt),source_result_sha256=sha(read(attempt/'community/result.json')),
        model=model,protocol_sha256=fingerprint(runtime.contracts.protocol_manifest()),**native)
    write(destination/'case.json',canonical(binding))
    return binding,dict(paper_count=len(trace['sources']),cited_papers=len({x['work_id'] for x in trace['evidence_links']}),
        evidence_links=len(trace['evidence_links']),original_c0_reused=True,model_calls=0,new_allocations=0,
        full_text_verified=False,scientific_claims_verified=False,exhaustive_claim_coverage=False)
