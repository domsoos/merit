#!/usr/bin/env python3
"""Full ResearchBench DOI-to-OpenAlex abstract scan."""
import hashlib,json,os,socket,sys,time
from pathlib import Path

def sha(b):
    return hashlib.sha256(b).hexdigest()

def write_new(path,data):
    with path.open("x") as f:
        os.fchmod(f.fileno(),0o600)
        json.dump(data,f,ensure_ascii=False)
        f.write("\n")

def main():
    if len(sys.argv) not in (4,5):
        raise SystemExit(
            "USAGE: script INVENTORY CATALOG OUT [SHARDS]"
        )

    inv,cat,out=map(Path,sys.argv[1:4])
    limit=int(sys.argv[4]) if len(sys.argv)==5 else 1
    assert 1<=limit<=16

    assert not socket.gethostname().startswith("login"), \
        "COMPUTE_NODE_REQUIRED"
    assert os.getenv("SLURM_JOB_ID"), \
        "SLURM_ALLOCATION_REQUIRED"

    work=inv/"all_target_dois_EVAL_ONLY.jsonl"
    targets=[
        json.loads(line)["doi"]
        for line in work.read_text().splitlines()
        if line.strip()
    ]
    assert targets and len(targets)==len(set(targets))

    shards=sorted(cat.glob("rank-*.parquet"))
    assert len(shards)==16

    import duckdb
    db=duckdb.connect(":memory:")

    threads=max(1,min(
        4,int(os.getenv("SLURM_CPUS_PER_TASK") or 1)
    ))
    db.execute(f"SET threads={threads}")
    db.execute("SET memory_limit='1GB'")

    temp=Path("/tmp")/(
        "merit-rb-contam-"+os.environ["SLURM_JOB_ID"]
    )
    temp.mkdir(mode=0o700,exist_ok=True)
    safe=str(temp).replace("'","''")
    db.execute(f"SET temp_directory='{safe}'")

    p=str(shards[0]).replace("'","''")
    columns=db.execute(
        f"DESCRIBE SELECT * FROM read_parquet('{p}')"
    ).fetchall()

    required={
        "doi","work_id","title",
        "abstract","publication_date"
    }
    assert required.issubset({x[0] for x in columns})

    protocol={
        "protocol":"RB_FULL_DOI_ABSTRACT_SCAN_V1",
        "worklist_sha256":sha(work.read_bytes()),
        "target_dois":len(targets),
        "shards":[p.name for p in shards],
        "membership_labels_known":False,
        "paper_text_authenticity_verified":False,
        "gold_never_in_generation":True
    }

    if out.exists():
        assert json.loads(
            (out/"manifest.json").read_text()
        )==protocol,"RESUME_MANIFEST_MISMATCH"
    else:
        out.mkdir(mode=0o700)
        write_new(out/"manifest.json",protocol)

    db.execute(
        "CREATE TEMP TABLE targets "
        "(doi VARCHAR PRIMARY KEY)"
    )
    db.executemany(
        "INSERT INTO targets VALUES (?)",
        [(doi,) for doi in targets]
    )

    sql=r"""
    SELECT t.doi,
           CAST(p.work_id AS VARCHAR),
           CAST(p.title AS VARCHAR),
           CAST(p.abstract AS VARCHAR),
           CAST(p.publication_date AS VARCHAR)
    FROM read_parquet(?) p
    JOIN targets t ON
      regexp_replace(
        regexp_replace(
          lower(trim(CAST(p.doi AS VARCHAR))),
          '^https?://(dx\.)?doi\.org/', ''
        ),
        '^doi:', ''
      ) = t.doi
    WHERE p.doi IS NOT NULL
    """

    remaining=sorted(
        [
            p for p in shards
            if not (out/(p.stem+".json")).exists()
        ],
        key=lambda p:p.stat().st_size
    )

    for shard in remaining[:limit]:
        start=time.monotonic()
        rows=db.execute(sql,[str(shard)]).fetchall()

        unique={}
        for doi,wid,title,abstract,date in rows:
            key=(doi,wid)
            item={
                "doi":doi,
                "work_id":wid,
                "title_sha256":
                    sha((title or "").encode()),
                "abstract":abstract,
                "abstract_sha256":
                    sha(abstract.encode())
                    if abstract else None,
                "publication_date":date
            }
            if (key not in unique
                or len(abstract or "")>
                   len(unique[key]["abstract"] or "")):
                unique[key]=item

        write_new(
            out/(shard.stem+".json"),
            {
                "shard":shard.name,
                "matched_catalog_rows":len(rows),
                "distinct_work_records":len(unique),
                "elapsed_seconds":
                    round(time.monotonic()-start,2),
                "matches":list(unique.values())
            }
        )

        print(
            "SHARD=",shard.name,
            "MATCHED_ROWS=",len(rows),
            "DISTINCT_WORKS=",len(unique),
            "SECONDS=",round(
                time.monotonic()-start,1
            ),
            flush=True
        )

    complete=list(out.glob("rank-*.json"))
    dois=set()
    with_abstract=set()

    for p in complete:
        for item in json.loads(
            p.read_text()
        )["matches"]:
            dois.add(item["doi"])
            if item.get("abstract"):
                with_abstract.add(item["doi"])

    print("SHARDS_COMPLETED=",len(complete),"/16")
    print("TARGET_DOIS_FOUND=",len(dois),"/",len(targets))
    print("TARGET_DOIS_WITH_ABSTRACT=",len(with_abstract))
    print("TRAINING_MEMBERSHIP=UNKNOWN")
    print("SCAN_DIR=",out)

if __name__=="__main__":
    main()
