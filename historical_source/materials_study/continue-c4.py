import ast,hashlib,json,os,shutil,subprocess
from pathlib import Path
os.umask(0o077)
base=Path('/global/homes/d/domsoos/merit')
parent=base/'staging/study-v87-A-extension'
target=base/'staging/study-v90-C4'
study=Path('/pscratch/sd/d/domsoos/merit/studies/naacl-demo-v61')
case=study/'cases/q3_oxide_low_kl'
core='/pscratch/sd/d/domsoos/merit/envs/core/bin/python'
def digest(raw):return hashlib.sha256(raw).hexdigest()
def sha(path):return digest(path.read_bytes())
def once(text,old,new):
    assert text.count(old)==1,'SOURCE_ANCHOR_CHANGED:'+old[:90]
    return text.replace(old,new,1)
def publish(path,raw):
    if path.exists() or path.is_symlink():
        assert path.is_file() and not path.is_symlink() and path.read_bytes()==raw,'EXISTING_FILE_PRESERVED:'+str(path)
    else:
        with path.open('xb') as stream:stream.write(raw)

profile_path=parent/'execution-cpu-plan.json'
assert sha(profile_path)=='606775a2d257bf7e762537c130ac3aad96ca3147ed1e2b79852bb3dfe2179ec4','PARENT_PROFILE_CHANGED'
profile=json.loads(profile_path.read_text())
for folder,key in ((parent,'execution_source_sha256'),(Path(profile['study_source_root']),'source_sha256')):
    for name,pin in profile[key].items():
        path=folder/name
        assert Path(name).name==name and path.is_file() and not path.is_symlink() and sha(path)==pin,str(path)

ledger_path=study/'study-budget-v87-A-extension.json'
ledger_raw=ledger_path.read_bytes()
ledger=json.loads(ledger_raw)
assert ledger['total_cap_gpu_seconds']==14400 and ledger['profile_sha256']==sha(profile_path)
assert len(ledger['attempts'])==1
row=ledger['attempts'][0]
assert row['state']=='ACCOUNTED' and str(row['slurm_job_id'])=='61474459' and row['spent_gpu_seconds']==13926

assert (case/'case.json').is_file(),'FROZEN_CASE_REQUIRED_NO_UPSTREAM_RERUN'
for level in ('C0','C1','C2','C3'):
    assert json.loads((case/level/'result.json').read_text())['status']=='COMPLETED',level
assert json.loads((case/'C4/result.json').read_text())['status']=='BUDGET_EXHAUSTED','C4_STATE_CHANGED'

manifest=json.loads((case/'inputs/native/native-manifest.json').read_text())
assert {r['system'] for r in manifest['systems']}=={'direct','cosci','robin','sakana'}
for native in manifest['systems']:
    folder=case/'inputs/native'/native['system']
    assert native['completed'] and (folder/'SUCCESS').is_file()
    assert sha(folder/'result.json')==native['result_sha256']
assert json.loads((case/'sakana-checkpoint/progress.json').read_text())['completed_calls']==16

preserved=[case/'case.json']
preserved+=list((case/'inputs').rglob('*'))
for level in ('C0','C1','C2','C3'):
    preserved+=list((case/level).rglob('*'))
preserved+=list((case/'C4').rglob('validated.json'))
pins={str(p.relative_to(case)):sha(p) for p in preserved if p.is_file()}
target.mkdir(mode=0o700,exist_ok=True)
backup=target/'checkpoint-before'
if not backup.exists():
    shutil.copytree(case/'C4',backup/'C4')
    publish(backup/'preserved-sha256.json',(json.dumps(pins,sort_keys=True,indent=2)+'\n').encode())
else:
    assert json.loads((backup/'preserved-sha256.json').read_text())==pins,'CHECKPOINT_STATE_CHANGED'

budget=(parent/'study_budget_v62.py').read_text()
budget=once(budget,'\nCAP=14400\n','\nCAP=7200\n')
budget=budget.replace('study-budget-v87-A-extension.json','study-budget-v90-C4.json')
budget=once(budget,'I_AUTHORIZE_V87_A_EXTENSION_14400_GPU_SECONDS','I_AUTHORIZE_V90_C4_7200_GPU_SECONDS')
budget=once(budget,'max_wall_seconds_per_allocation=7200','max_wall_seconds_per_allocation=3600')
budget=once(budget,'wall=min(7200,','wall=min(3600,')
budget=budget.replace('AUTHORIZED=14400','AUTHORIZED=7200').replace('CAP=14400','CAP=7200')
budget=once(budget,'merit-oxide-ext-v87-','merit-oxide-c4-v90-')
budget=once(budget,'parent_lane_a_ledger_sha256=','parent_study_ledger_sha256=')

launch=(parent/'study_launch_v62.py').read_text().replace('study-budget-v87-A-extension.json','study-budget-v90-C4.json')
worker=(parent/'study_worker_v61.py').read_text()
anchor='                if not prepare(self,runtime,root,plan,problem):'
worker=once(worker,anchor,"                if not (root/'cases'/problem/'case.json').is_file():raise ValueError('FROZEN_CASE_REQUIRED_NO_UPSTREAM_RERUN')\n"+anchor)
for source in (budget,launch,worker):
    ast.parse(source)

new=json.loads(json.dumps(profile))
new.update(study_gpu_seconds_cap=7200,additional_authorization_gpu_seconds=7200,new_budget_authorized=True,max_wall_seconds_per_allocation=3600)
new['separate_parallel_cap_gpu_seconds']=profile['separate_parallel_cap_gpu_seconds']+7200
new['approved_extension']=dict(
    parent_execution_profile_sha256=sha(profile_path),
    parent_ledger=str(ledger_path),
    parent_ledger_sha256=digest(ledger_raw),
    parent_cap_gpu_seconds=14400,
    parent_spent_gpu_seconds=13926,
    additional_authorization_gpu_seconds=7200,
    allocation_limit=1,gpus=2,max_wall_seconds=3600,
    approval='User requested C4 launch in tmux on 2026-11-17; bounded single two-GPU one-hour continuation.',
    native_systems_to_execute=[],
    native_systems_to_reuse=['direct','cosci','robin','sakana'],
    community_conditions_to_resume=['C4'],
    preserved_checkpoint_sha256=digest((json.dumps(pins,sort_keys=True,indent=2)+'\n').encode())
)
files={p.name:p.read_bytes() for p in parent.iterdir() if p.is_file() and not p.is_symlink()}
files.update({
    'study_budget_v62.py':budget.encode(),
    'study_launch_v62.py':launch.encode(),
    'study_worker_v61.py':worker.encode()
})
for name in ('study_budget_v62.py','study_launch_v62.py','study_worker_v61.py'):
    new['execution_source_sha256'][name]=digest(files[name])
files['execution-cpu-plan.json']=(json.dumps(new,sort_keys=True,indent=2)+'\n').encode()
for name,raw in files.items():
    publish(target/name,raw)
assert ledger_path.read_bytes()==ledger_raw,'PARENT_LEDGER_CHANGED'

p=target/'execution-cpu-plan.json'
pin=sha(p)
print('C4_PROFILE_SHA256:',pin,flush=True)
print('C4_CONTINUATION; TWO_GPUS; ONE_HOUR; CAP=7200_GPU_SECONDS; ONE_ALLOCATION',flush=True)
command=[core,'-B',str(target/'study_launch_v62.py')]
args=['--profile',str(p),'--profile-sha',pin]
subprocess.run(command+['check']+args,check=True)
subprocess.run(command+['authorize']+args+['--confirmation','I_AUTHORIZE_V90_C4_7200_GPU_SECONDS'],check=True)
result=subprocess.run(command+['start']+args)
print('C4_RESUME_EXIT:',result.returncode,flush=True)
assert all(sha(case/name)==value for name,value in pins.items()),'PREVIOUSLY_VALIDATED_ARTIFACT_CHANGED'
print('FROZEN_INPUTS_AND_PRIOR_VALIDATED_OUTPUTS_UNCHANGED=PASS',flush=True)
if result.returncode not in (0,3):
    raise SystemExit(result.returncode)
subprocess.run([core,'-B',str(base/'staging/review-v68/import_completed_v68.py'),'--commit'],check=True)
print('C4_FINAL_STATUS:',json.loads((case/'C4/result.json').read_text()).get('status'),flush=True)
