#!/usr/bin/env python3
"""Full ResearchBench contamination inventory, evaluation-only."""
from __future__ import annotations
import hashlib, json, os, re, sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

EXPECTED = {
    "retrieve":1367, "generation":1367,
    "ranking":1323, "papers":1369
}
PATHS = {
    name:f"{name}/{name}.jsonl"
    for name in EXPECTED
}

def sha(x):
    return hashlib.sha256(x).hexdigest()

def file_sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(
            lambda:f.read(1024*1024), b""
        ):
            h.update(block)
    return h.hexdigest()

def normdoi(s):
    s=str(s or "").strip().lower()
    s=re.sub(
        r"^https?://(?:dx\.)?doi\.org/", "", s
    )
    return s.removeprefix("doi:").strip()

def read_rows(path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r=json.loads(line)
                assert isinstance(r,dict)
                yield r

def save(path,records):
    with path.open("x",encoding="utf-8") as f:
        os.fchmod(f.fileno(),0o600)
        for r in records:
            f.write(json.dumps(
                r,sort_keys=True,ensure_ascii=False
            )+"\n")
        f.flush()
        os.fsync(f.fileno())

def main(dataset,base):
    stats={}
    hashes={}
    by_doi=defaultdict(lambda:defaultdict(list))
    missing=[]
    proxies=[]
    ineligible=[]
    registry=[]
    retrieval_dois=set()

    for split,relative in PATHS.items():
        p=dataset/relative
        assert p.is_file(),f"MISSING={p}"
        hashes[split]=file_sha(p)

        ids=set()
        counts=Counter()
        fields=set()
        n=0
        ids_present=0

        for i,r in enumerate(read_rows(p)):
            n+=1
            fields.update(r)
            sid=str(r.get("sample_id") or "")
            doi=normdoi(r.get("doi"))

            if sid:
                if split!="papers":
                    assert sid not in ids, (
                        "DUPLICATE_ID="+split
                    )
                ids.add(sid)
                ids_present+=1

            if doi and doi not in ("null","none"):
                counts[doi]+=1
                by_doi[doi][split].append(
                    sid or f"row:{i:05d}"
                )
                if split=="retrieve":
                    retrieval_dois.add(doi)
            else:
                missing.append({
                    "split":split,"row":i,
                    "sample_id_sha256":
                    sha(sid.encode()) if sid else None
                })

            question=r.get("research_question")
            registry.append({
                "split":split,
                "row_index":i,
                "sample_id":sid or f"row-{i:05d}",
                "doi":doi,
                "discipline":r.get("discipline"),
                "question_sha256":
                    sha(question.encode())
                    if isinstance(question,str)
                    else None
            })

            if split in ("generation","ranking"):
                text=r.get("gold_hypothesis")
                if (not isinstance(text,str)
                    or len(text.strip())<36):
                    ineligible.append({
                        "split":split,"row":i,"doi":doi
                    })
                else:
                    proxies.append({
                        "id":f"rb-{split}-{i:05d}",
                        "sample_id":sid or f"row-{i:05d}",
                        "doi":doi,
                        "kind":
                            "benchmark_gold_hypothesis_PROXY_NOT_PAPER_TEXT",
                        "source_field":
                            split+".gold_hypothesis",
                        "label_status":
                            "UNKNOWN_CHECKPOINT_MEMBERSHIP",
                        "sha256":sha(text.encode()),
                        "text":text
                    })

        assert n==EXPECTED[split],(
            f"{split}:EXPECTED_{EXPECTED[split]}_GOT_{n}"
        )
        stats[split]={
            "rows":n,
            "records_with_doi":sum(counts.values()),
            "unique_dois":len(counts),
            "duplicate_doi_records":
                sum(v-1 for v in counts.values()),
            "sample_ids_present":ids_present,
            "fields":sorted(fields)
        }

    worklist=[
        {
            "doi":doi,
            "source_splits":sorted(by_doi[doi]),
            "record_counts":{
                split:len(records)
                for split,records
                in sorted(by_doi[doi].items())
            }
        }
        for doi in sorted(by_doi)
    ]

    stamp=datetime.now(
        timezone.utc
    ).strftime("%Y%m%dT%H%M%SZ")
    out=base/(
        "full_researchbench_contamination_v1-"+stamp
    )
    out.mkdir(mode=0o700)

    save(out/"all_target_dois_EVAL_ONLY.jsonl",
         worklist)
    save(out/"benchmark_task_registry_EVAL_ONLY.jsonl",
         registry)
    save(out/"gold_hypothesis_proxies_EVAL_ONLY.jsonl",
         proxies)
    save(out/"missing_dois_EVAL_ONLY.jsonl",
         missing)
    save(out/"ineligible_proxies_EVAL_ONLY.jsonl",
         ineligible)

    report={
        "protocol":"FULL_RESEARCHBENCH_CONTAM_V1",
        "source_sha256":hashes,
        "split_statistics":stats,
        "retrieval_unique_target_dois":
            len(retrieval_dois),
        "all_split_unique_target_dois":
            len(worklist),
        "benchmark_reference_probes":len(proxies),
        "missing_doi_records":len(missing),
        "ineligible_proxies":len(ineligible),
        "gold_is_evaluation_only":True,
        "gold_hypotheses_are_not_paper_text":True,
        "paper_text_membership_verified":False,
        "training_membership_labels_known":False,
        "gpu_calls":0
    }
    with (out/"inventory.json").open("x") as f:
        os.fchmod(f.fileno(),0o600)
        json.dump(report,f,indent=2)
        f.write("\n")

    print("FULL_INVENTORY=",out)
    for split,x in stats.items():
        print(split.upper(),
              "ROWS=",x["rows"],
              "UNIQUE_DOIS=",x["unique_dois"])
    print("RETRIEVAL_TARGET_DOIS=",
          len(retrieval_dois))
    print("ALL_SPLIT_TARGET_DOIS=",len(worklist))
    print("REFERENCE_PROXIES=",len(proxies))
    print("MISSING_DOI_RECORDS=",len(missing))
    print("MODEL_MEMBERSHIP=NOT_YET_TESTED")
    print("GPU_CALLS=0")
    print("SLURM_MUTATIONS=0")

if __name__=="__main__":
    assert len(sys.argv)==3
    main(Path(sys.argv[1]),Path(sys.argv[2]))
