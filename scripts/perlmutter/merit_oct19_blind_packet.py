#!/usr/bin/env python3
"""Create a blinded, CIF-linked evaluation packet from validated model outputs.
Only packet is reviewer-visible. Map stays evaluation-only and private; publishing
must be wired to the existing authenticated review portal after owner checks.
"""
import argparse, hashlib, json, os, secrets
from pathlib import Path


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def build(manifest_files, out):
    if out.exists(): raise ValueError('REFUSE_OVERWRITE_REVIEW_PACKET')
    loaded=[]
    for file in manifest_files:
        file=Path(file)
        m=json.loads(file.read_text())
        if m.get('structure_roundtrip')!='PASS' or m.get('physics_validated') is not False:
            raise ValueError('NOT_STRUCTURALLY_VALIDATED_OR_PHYSICS_FLAG_INVALID')
        if m.get('problem_id') not in ('NTE_50_1800','PERO_E300'):
            raise ValueError('UNSUPPORTED_PROBLEM_ID')
        if m.get('hypothesis_origin') not in ('MODEL_GENERATED_DEVELOPMENT','NATIVE_HYPOTHESIS_STRUCTURAL_EXTRACTION'):
            raise ValueError('REFUSE_HAND_AUTHORED_SEEDS_AS_MODEL_OUTPUTS')
        cif=file.parent / m.get('cif_filename','')
        if not cif.is_file() or sha(cif)!=m.get('cif_sha256'):
            raise ValueError('CIF_HASH_MISMATCH')
        loaded.append((m,file,cif))
    if len(loaded)<2 or len({x[0]['problem_id'] for x in loaded}) != 1:
        raise ValueError('COMPARE_2_OR_MORE_SAME_PROBLEM_CANDIDATES')
    if len({x[0]['raw_model_sha256'] for x in loaded})!=len(loaded):
        raise ValueError('DUPLICATE_RAW_INFERENCE_NOT_INDEPENDENT')
    order=list(range(len(loaded)))
    secrets.SystemRandom().shuffle(order)
    cards=[]; mapping=[]
    for k,index in enumerate(order):
        m,file,cif=loaded[index]
        alias='Candidate_'+chr(65+k) if k<26 else 'Candidate_'+str(k+1)
        cards.append({'alias':alias, 'problem_id':m['problem_id'],
            'hypothesis':m['hypothesis'], 'mechanism':m['mechanism'],
            'falsification':m['falsification'],
            'formula':m['formula'], 'inferred_space_group':m['inferred_space_group'],
            'cif_sha256':m['cif_sha256'], 'structurally_validated':True,
            'physics_validated':False,
            'cif_artifact_ref':m['cif_sha256'],
            'note':'Resolve CIF download only through owner-authorized artifact service'})
        mapping.append({'alias':alias, 'manifest_file':str(file), 'manifest_sha256':sha(file),
                        'cif_file':str(cif), 'native_source_sha256':m.get('native_source_sha256'),
                        'hypothesis_origin':m['hypothesis_origin']})
    out.mkdir(mode=0o700,parents=False,exist_ok=False)
    def write(name,data):
        with (out/name).open('x') as f:
            os.fchmod(f.fileno(),0o600)
            json.dump(data,f,indent=2,ensure_ascii=False);f.write('\n')
    write('blind_review_packet.json',{'protocol':'MERIT_BLINDED_CIF_V1',
        'problem_id':loaded[0][0]['problem_id'], 'cards':cards,
        'rubric':['mechanism_quality','physical_plausibility','evidence_support',
                  'novelty','falsifiability','experimental_feasibility'],
        'labels_exposed':False, 'review_submitted':False})
    write('sealed_identity_map_EVAL_ONLY.json',{'protocol':'MERIT_BLINDED_CIF_V1',
       'identities':mapping,'DO_NOT_SERVE':True})
    return {'packet':str(out/'blind_review_packet.json'),
            'sealed_map':str(out/'sealed_identity_map_EVAL_ONLY.json'),
            'candidates':len(cards), 'status':'PREPARED_NOT_DEPLOYED'}


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('manifest',type=Path,nargs='+')
    a=p.parse_args()
    print(json.dumps(build(a.manifest,a.out),indent=2))

if __name__=='__main__':main()
