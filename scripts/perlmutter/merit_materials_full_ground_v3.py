#!/usr/bin/env python3
"""Existing MERIT full grounding; no lexical-only fallback."""
import argparse
import hashlib
import json
import os
from pathlib import Path

QUESTIONS = {
    "nte": "0048237b32a1138551fd73228d4eb21e552a721904bf52519732d673b6a2676d",
    "perovskite": "98dd4917e941f6afaafc6d6b31e99f2fc6b0cc6e1cd368d19a37b9fb140e51ef",
}

def sha(data):
    return hashlib.sha256(data).hexdigest()

def immutable(path, obj):
    data = (
        json.dumps(obj, indent=2, ensure_ascii=False) + "\n"
    ).encode()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)

    if path.exists():
        assert path.read_bytes() == data, (
            f"EXISTING_FILE_CONFLICT={path}"
        )
        return

    with path.open("xb") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--problem", choices=QUESTIONS, required=True
    )
    parser.add_argument(
        "--base", type=Path, required=True
    )
    args = parser.parse_args()

    assert os.getenv("SLURM_JOB_ID"), (
        "COMPUTE_ALLOCATION_REQUIRED"
    )
    assert not os.uname().nodename.startswith("login")

    url = os.getenv("MERIT_OPENAI_BASE_URL", "")
    assert url.startswith("http://127.0.0.1:"), (
        "PRIVATE_LOCAL_GLIMMER_URL_REQUIRED"
    )

    src = (
        args.base / "open-problems-exact-v2"
        / f"{args.problem}_question.txt"
    )
    question = src.read_bytes()
    assert sha(question) == QUESTIONS[args.problem], (
        "EXACT_PROMPT_HASH_MISMATCH"
    )

    out = (
        args.base / "materials_full_ground_v3"
        / args.problem
    )
    out.mkdir(parents=True, exist_ok=True, mode=0o700)

    raw = out / "full_grounding_result.json"
    failure = out / "FAILURE.json"

    if raw.exists():
        result = json.loads(raw.read_text())
        print("GROUNDING_RESULT_REUSED", args.problem)
    else:
        assert not failure.exists(), (
            "PRIOR_FAILURE_REQUIRES_INSPECTION"
        )

        from merit.tools.live_grounding import (
            generate_live_grounding
        )

        try:
            result = generate_live_grounding(
                question.decode("utf-8").strip(),
                run_dir=out / "pipeline_records",
                catalog_limit=300,
                qwen_limit=20,
                review_top_k=10,
                review_batch_size=2,
                min_confidence=0.55,
            )
            # Save the actual return before checking acceptance.
            immutable(raw, result)
        except Exception as exc:
            immutable(failure, {
                "stage": "full_grounding",
                "error_type": type(exc).__name__,
                "error": str(exc)[:500],
            })
            raise

    assert isinstance(result, dict)
    assert result.get("status") == "complete", (
        "FULL_GROUNDING_NOT_COMPLETE"
    )

    pack = result.get("evidence_pack")
    assert isinstance(pack, dict)
    assert isinstance(pack.get("papers"), list)
    assert pack["papers"], "NO_ACCEPTED_EVIDENCE"

    immutable(out / "evidence_pack.json", pack)

    immutable(out / "provenance_v3.json", {
        "protocol": "MATERIALS_FULL_GROUND_V3",
        "question_sha256": sha(question),
        "entrypoint":
            "merit.tools.live_grounding.generate_live_grounding",
        "raw_result_sha256": sha(raw.read_bytes()),
        "evidence_pack_sha256": sha(
            (out / "evidence_pack.json").read_bytes()
        ),
        "accepted_papers": len(pack["papers"]),
        "stage_trace_audit":
            "PENDING_INDEPENDENT_VERIFICATION",
        "generation_authorized": False,
        "lexical_only_fallback_used": False,
        "physics_validated": False,
    })

    print(
        "FULL_GROUNDING_RETURNED_COMPLETE",
        args.problem,
        "PAPERS", len(pack["papers"]),
        flush=True
    )
    print("STAGE_TRACE_AUDIT=PENDING", flush=True)

if __name__ == "__main__":
    main()
