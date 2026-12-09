#!/usr/bin/env python3
"""Freeze ResearchBench generation tasks into question-only MERIT inputs.

No model calls. Gold answers are written separately and never included in task_input.json.
Official ResearchBench composition and MERIT autonomous-retrieval protocols differ;
this tool prepares the latter (question only), not the official scored composition task.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path

REGISTRY_FIELDS = [
    "task_id", "benchmark", "target_paper_doi", "first_public_date",
    "evidence_cutoff", "model_id", "model_training_cutoff", "prompt_sha256",
    "target_text_sha256", "temporal_audit", "minkpp_score",
    "ftd_selected_clean", "audit_notes",
]
GOLD_KEYS = {
    "gold_hypothesis", "gold_inspirations", "fine_grained_hypothesis",
    "experiments_details", "true_retrieve", "default_params", "background_survey",
}


def canonical(obj: object) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def secure_write(dest: Path, contents: bytes) -> None:
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(contents)
    except Exception:
        dest.unlink(missing_ok=True)
        raise


def process(data: Path, output: Path, discipline: str, model_id: str, revision: str) -> int:
    if output.exists():
        raise ValueError(f"OUTPUT_ALREADY_EXISTS={output}")
    if not data.is_file():
        raise ValueError(f"DATA_NOT_FOUND={data}")
    selected = []
    seen = set()
    source_sha256 = digest(data.read_bytes())
    with data.open("r", encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"INVALID_JSON_LINE={line_number}") from exc
            if not isinstance(row, dict):
                raise ValueError(f"NOT_JSON_OBJECT_LINE={line_number}")
            if str(row.get("discipline", "")).casefold() != discipline.casefold():
                continue
            task_id = str(row.get("sample_id", "")).strip()
            question = row.get("research_question")
            if not task_id or not isinstance(question, str) or not question.strip():
                raise ValueError(f"INVALID_SELECTED_TASK_LINE={line_number}")
            if task_id in seen:
                raise ValueError(f"DUPLICATE_SAMPLE_ID={task_id}")
            if not ("gold_hypothesis" in row and "gold_inspirations" in row):
                raise ValueError(f"MISSING_REFERENCE_FIELDS={task_id}")
            seen.add(task_id)
            selected.append((task_id, row))

    if not selected:
        raise ValueError(f"NO_TASKS_FOR_DISCIPLINE={discipline}")
    output.mkdir(parents=True, mode=0o700)
    rows_csv = []
    for i, (task_id, row) in enumerate(selected, 1):
        folder = output / f"task_{i:03d}"
        folder.mkdir(mode=0o700)
        prompt = {
            "sample_id": task_id,
            "discipline": row["discipline"],
            "research_question": row["research_question"],
            "protocol": "MERIT_QUESTION_ONLY",
        }
        prompt_bytes = canonical(prompt)
        # The reference is deliberately kept separate; do not feed it to the models.
        ref = {"sample_id": task_id, "original_record": row}
        target_hash = digest(canonical(row["gold_hypothesis"]))
        secure_write(folder / "task_input.json", prompt_bytes)
        secure_write(folder / "sealed_reference.json", canonical(ref))
        secure_write(folder / "manifest.json", canonical({
            "sample_id": task_id,
            "discipline": row["discipline"],
            "dataset_file": str(data.resolve()),
            "dataset_sha256": source_sha256,
            "source_record_sha256": digest(canonical(row)),
            "task_input_sha256": digest(prompt_bytes),
            "sealed_reference_sha256": digest(canonical(ref)),
            "model_id": model_id,
            "model_revision": revision,
            "gold_used_as_input": False,
            "background_survey_used_as_input": False,
            "frozen_evidence_pack": None,
            "first_publication_date_verified": False,
            "membership_scoring_completed": False,
            "eligible_for_paper_results": False,
            "note": "Tiny data are for smoke tests; frozen evidence, chronology and evaluation not audited",
        }))
        rows_csv.append({
            "task_id": task_id,
            "benchmark": "ResearchBench_tiny_question_only",
            "target_paper_doi": str(row.get("doi", "") or ""),
            "first_public_date": "",
            "evidence_cutoff": "",
            "model_id": model_id,
            "model_training_cutoff": "",
            "prompt_sha256": digest(prompt_bytes),
            "target_text_sha256": target_hash,
            "temporal_audit": "pending",
            "minkpp_score": "",
            "ftd_selected_clean": "",
            "audit_notes": "tiny smoke only; gold/reference sealed; no evidence pack frozen",
        })
        print(f"FROZEN_TASK={task_id} INPUT={folder / 'task_input.json'}")
    registry = output / "registry_proposals.csv"
    with registry.open("x", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=REGISTRY_FIELDS)
        writer.writeheader()
        writer.writerows(rows_csv)
    os.chmod(registry, 0o600)
    print(f"FROZEN_TASK_COUNT={len(selected)}")
    print(f"REGISTRY_PROPOSALS={registry}")
    print("NO_MODEL_CALLS=TRUE")
    print("PAPER_READY=FALSE")
    return len(selected)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--discipline", default="Material Science")
    p.add_argument("--model-id", default="muse-glimmer")
    p.add_argument("--model-revision", default="a4e59da52a7bc87ae7251dd5545c0dd437c44b68")
    args = p.parse_args()
    process(args.data, args.output, args.discipline, args.model_id, args.model_revision)

if __name__ == "__main__":
    main()
