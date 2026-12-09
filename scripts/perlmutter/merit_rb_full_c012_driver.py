#!/usr/bin/env python3
"""Live C0/C1/C2 downstream of verified native ResearchBench tasks."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import random
import subprocess
import sys

SYSTEMS = ("direct", "cosci", "robin", "sakana")
MODEL_REVISION = "a4e59da52a7bc87ae7251dd5545c0dd437c44b68"

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def save_new(path, obj):
    with Path(path).open("x", encoding="utf-8") as f:
        json.dump(obj, f, sort_keys=True, indent=2, ensure_ascii=False)
        f.write("\n")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--request", type=Path, required=True)
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--max-parallel", type=int, default=2)
    ap.add_argument("--preflight", action="store_true")
    args = ap.parse_args()

    assert args.request.is_file()

    worklist = Path(os.environ["MERIT_BENCH_WORKLIST"])
    assert digest(worklist) == os.environ["MERIT_BENCH_WORKLIST_SHA"]

    rows = list(csv.DictReader(worklist.open(newline="", encoding="utf-8")))
    assert len(rows) == 1367

    pos = int(os.environ["SLURM_ARRAY_TASK_ID"])
    assert 0 <= pos < len(rows)
    row = rows[pos]
    idx = int(row["index"])

    request_path = Path(row["request_path"])
    assert digest(request_path) == row["request_sha256"]

    request = json.loads(request_path.read_text())
    assert request["mode"] == "baseline"
    assert request.get("use_mesh") is False
    assert request["systems"] == list(SYSTEMS)
    assert not (request.get("metadata") or {}).get("evidence_pack")

    goal = request.get("goal")
    assert isinstance(goal, str) and goal.strip()

    target_doi = str(row.get("target_doi") or "").lower()
    assert not target_doi or target_doi not in request_path.read_text().lower()

    task = (
        Path(os.environ["MERIT_BENCH_RESULTS_ROOT"])
        / "tasks" / f"{idx:05d}"
    )
    manifest_path = task / "native-execution.json"
    manifest = json.loads(manifest_path.read_text())

    assert manifest["four_native_complete"] is True
    assert int(manifest["benchmark_index"]) == idx
    assert manifest["request_sha256"] == row["request_sha256"]
    assert manifest["worklist_sha256"] == digest(worklist)

    selected = {}
    provenance = {}
    extra_fields = (
        "title", "mechanism", "predicted_outcome",
        "falsification_test", "rationale", "evidence", "citations"
    )

    for system in SYSTEMS:
        record = manifest["systems"][system]
        assert record["complete"] and record["exit_code"] == 0

        result_path = Path(record["output_dir"]) / "result.json"
        assert result_path.is_file()
        assert digest(result_path) == record["result_sha256"]

        result = json.loads(result_path.read_text())
        assert str(result.get("status", "")).lower() not in (
            "failed", "failure", "error"
        )

        hypothesis = result.get("final_hypothesis")
        assert isinstance(hypothesis, str) and hypothesis.strip(), (
            "EMPTY_FINAL_" + system
        )

        if isinstance(result.get("goal"), str):
            assert result["goal"].strip() == goal.strip()

        candidate = {"hypothesis": hypothesis.strip()}

        structured = []
        if isinstance(result.get("winner"), dict):
            structured.append(result["winner"])
        if isinstance(result.get("hypotheses"), list):
            structured.extend(
                x for x in result["hypotheses"]
                if isinstance(x, dict)
            )

        for item in structured:
            if (
                isinstance(item.get("hypothesis"), str)
                and item["hypothesis"].strip() == candidate["hypothesis"]
            ):
                for field in extra_fields:
                    value = item.get(field)
                    if isinstance(value, (str, list, dict)) and value:
                        candidate[field] = value
                break

        selected[system] = candidate
        provenance[system] = {
            "original_path": str(result_path),
            "original_sha256": record["result_sha256"],
        }

    ordered = list(SYSTEMS)
    seed = int(hashlib.sha256(
        (row["sample_id"] + "|merit-c012-alias-v1").encode()
    ).hexdigest(), 16)
    random.Random(seed).shuffle(ordered)

    candidates = [
        {
            "proposal_alias": alias,
            "source_system": system,
            "candidate": selected[system],
        }
        for alias, system in zip("ABCD", ordered)
    ]

    if args.preflight:
        if idx == 1:
            raw = (
                json.dumps(
                    candidates, sort_keys=True, indent=2,
                    ensure_ascii=False
                ) + "\n"
            ).encode()
            assert hashlib.sha256(raw).hexdigest() == (
                "b670e7730bbe8685af5095901ba94dd6f3787f314de6dbc49dadf2b2948743d5"
            ), "ASTRONOMY_CANDIDATE_HASH_DRIFT"

        print(
            "C012_PREFLIGHT=PASS",
            "TASK=", idx,
            "FOUR_NATIVE_HASHES=PASS",
            "CANDIDATES=", len(candidates),
            flush=True,
        )
        return

    assert os.getenv("SLURM_JOB_ID"), "MISSING_ALLOCATION"
    assert os.getenv("MERIT_OPENAI_BASE_URL")
    assert os.getenv("MERIT_SERVED_MODEL")
    assert os.getenv("MERIT_MODEL_REVISION") == MODEL_REVISION

    parent = task / "community" / "production-c012"
    parent.mkdir(parents=True, exist_ok=True)

    active = parent / ".active.lock"
    with active.open("x") as f:
        f.write(json.dumps({
            "job_id": os.environ["SLURM_JOB_ID"],
            "pid": os.getpid(),
        }) + "\n")

    try:
        attempt = 1
        while (parent / f"attempt-{attempt:03d}").exists():
            attempt += 1

        out = parent / f"attempt-{attempt:03d}"
        out.mkdir(mode=0o700)

        save_new(out / "candidates.json", candidates)
        save_new(out / "source-result.json", {
            "goal": goal,
            "status": "completed",
            "mode": "baseline",
            "sample_id": row["sample_id"],
            "native_manifest_sha256": digest(manifest_path),
        })

        (out / "evidence.txt").write_text(
            "Question-only condition: no external literature evidence "
            "was supplied. Model-generated citations are not "
            "independently verified.\n"
        )

        save_new(out / "provenance_EVAL_ONLY.json", {
            "native_results": provenance,
            "request_sha256": row["request_sha256"],
            "candidates_sha256": digest(out / "candidates.json"),
            "evidence_sha256": digest(out / "evidence.txt"),
            "code_sha256": digest(Path(__file__)),
            "alias_to_system": dict(zip("ABCD", ordered)),
        })

        runner = (
            Path.home() / "merit/experiments/mlsys2027/communication"
            / "merit_ablation_starter/run_communication_ablation.py"
        )
        assert runner.is_file()

        common = [
            sys.executable, str(runner),
            "--candidates", str(out / "candidates.json"),
            "--source-result", str(out / "source-result.json"),
            "--expected-candidates-sha256",
            digest(out / "candidates.json"),
            "--evidence-file", str(out / "evidence.txt"),
            "--backend", "live",
            "--base-url", os.environ["MERIT_OPENAI_BASE_URL"],
            "--model", os.environ["MERIT_SERVED_MODEL"],
            "--model-revision", MODEL_REVISION,
            "--timeout", "1800",
        ]

        def launch(branch):
            logfile = (out / f"{branch}.log").open("x")
            process = subprocess.Popen(
                common + [
                    "--mode", branch,
                    "--output", str(out / f"{branch}-run"),
                ],
                stdout=logfile,
                stderr=subprocess.STDOUT,
            )
            return process, logfile

        p0, log0 = launch("c0")
        rc0 = p0.wait()
        log0.close()
        assert rc0 == 0, "C0_FAILURE: " + str(out / "c0.log")

        p1, log1 = launch("c1")
        p2, log2 = launch("c2")

        rc1 = p1.wait()
        rc2 = p2.wait()
        log1.close()
        log2.close()

        if rc1 or rc2:
            raise RuntimeError(
                f"C1_OR_C2_FAILED C1={rc1} C2={rc2} OUTPUT={out}"
            )

        for branch, expected_calls in (
            ("c0", 0), ("c1", 1), ("c2", 5)
        ):
            root = out / f"{branch}-run"
            branch_manifest = json.loads(
                (root / "manifest.json").read_text()
            )
            summary = json.loads(
                (root / branch / "summary.json").read_text()
            )

            expected_sha = digest(out / "candidates.json")
            assert branch_manifest["backend"] == "live"
            assert branch_manifest["candidates_sha256"] == expected_sha
            assert summary["source_candidates_sha256"] == expected_sha
            assert summary["marginal_model_calls"] == expected_calls

            print(
                "C012_BRANCH=", branch,
                "CALLS=", expected_calls,
                "TOKENS=", summary["marginal_tokens"],
                flush=True,
            )

        save_new(out / "completed.json", {
            "status": "completed_inference_requires_quality_audit",
            "task_index": idx,
            "candidate_sha256": digest(out / "candidates.json"),
            "evidence_sha256": digest(out / "evidence.txt"),
            "native_manifest_sha256": digest(manifest_path),
            "c0_calls": 0,
            "c1_calls": 1,
            "c2_calls": 5,
            "mode": "live",
        })

        print("TASK=", idx, "FULL_C012=PASS", "OUTPUT=", out, flush=True)

    finally:
        active.unlink()

if __name__ == "__main__":
    main()
