"""Check real first-stage prompts with the installed tokenizer, without inference."""
import json
import os
from pathlib import Path
import sys
from source_trace_v61 import fingerprint,need
from study_bindings_v61 import read,load_runtime


def check(runtime,manifest,study):
    from transformers import AutoTokenizer
    runtime=load_runtime(Path(runtime),manifest);root=Path(study)/'cases/q5_lfp_barrier/inputs'
    pack=json.loads(read(root/'evidence-pack.json'));initial=json.loads(read(root/'initial.json'))
    tokenizer=AutoTokenizer.from_pretrained(os.environ['MERIT_MODEL_PATH'],local_files_only=True)
    path=Path(os.environ['MERIT_MODEL_PATH'])/'chat_template.jinja'
    if path.is_file():tokenizer.chat_template=path.read_text()
    papers={p['work_id']:p for p in pack['papers']};checks={}
    for level in ('C0','C1','C2','C3','C4'):
        stage=runtime.contracts.stages(level)[0]
        system,user=runtime.modules['community_prompts'].prompt(stage['kind'],stage['actor'],pack['claim'],initial,initial,[],fingerprint(pack),papers,())
        count=len(tokenizer.apply_chat_template([dict(role='system',content=system),dict(role='user',content=user)],tokenize=True,add_generation_prompt=True))
        checks[level]=count+4608<=int(os.environ['MERIT_MAX_MODEL_LEN'])
    print('REAL_FIRST_STAGE_CONTEXT_FIT='+json.dumps(checks,sort_keys=True))
    need(all(checks.values()),'STUDY_FIRST_STAGE_CONTEXT_LIMIT')
    print('REAL_C0_C4_FIRST_STAGE_CONTEXT=PASS; MODEL_CALLS=0; FUTURE_RESPONSES_STILL_REQUIRE_RUNTIME_CHECKS')


if __name__=='__main__':check(*sys.argv[1:4])
