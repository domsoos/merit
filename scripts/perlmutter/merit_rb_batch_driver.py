#!/usr/bin/env python3
"""Checkpointed full ResearchBench question-only *independent* native framework runner.

NO communication ablation is run by this driver. C0/C1/C2 must be executed
only after validated, normalized candidate sets have been frozen.
"""
import argparse
import csv
import hashlib
import json
import os
import signal
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

os.umask(0o077)
SYSTEMS = ("direct", "cosci", "robin", "sakana")
LIMITS = {
    "direct": (["--max-tokens", "3072"], 1000),
    "cosci": (["--wall-clock", "600", "--concurrency", "1", "--max-ideas", "4"], 1100),
    "robin": (["--ranking-concurrency", "2", "--timeout", "1200"], 1450),
    "sakana": (["--root-drafts", "2", "--expansions", "6", "--max-depth", "3",
                "--max-children", "2", "--timeout", "1500"], 5400),
}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def atomic_json(path, obj):
    path = Path(path)
    temp = path.with_name(path.name + f".tmp-{os.getpid()}")
    with temp.open("x", encoding="utf-8") as fp:
        json.dump(obj, fp, ensure_ascii=False, indent=2)
        fp.write("\n")
    os.replace(temp, path)


def verify_result(system, result_dir):
    result_path = result_dir / "result.json"
    if not result_path.is_file():
        return False, None, None
    try:
        d = json.loads(result_path.read_text())
        if not isinstance(d, dict):
            return False, None, None
        status = str(d.get("status") or "").lower()
        if system == "cosci":
            # CoSci has no SUCCESS file in the observed native wrapper.
            ok = (status == "completed"
                  and d.get("native_return_code") == 0
                  and isinstance(d.get("final_hypothesis"), str)
                  and bool(d["final_hypothesis"].strip()))
        else:
            ok = (result_dir / "SUCCESS").is_file() and status not in (
                "failed", "failure", "error", "invalid"
            )
        usage = d.get("usage") if isinstance(d.get("usage"), dict) else None
        return ok, digest(result_path), usage
    except (ValueError, OSError):
        return False, None, None


def read_plan():
    worklist = Path(os.environ["MERIT_BENCH_WORKLIST"])
    expected_sha = os.environ["MERIT_BENCH_WORKLIST_SHA"]
    assert digest(worklist) == expected_sha, "WORKLIST_TAMPERED"
    rows = list(csv.DictReader(worklist.open(newline="", encoding="utf-8")))
    assert len(rows) == 1367, f"EXPECTED_1367_ROWS_GOT_{len(rows)}"
    assert len({r["index"] for r in rows}) == len(rows)
    assert len({r["sample_id"] for r in rows}) == len(rows)
    assert len({r["discipline"] for r in rows}) == 12
    return rows, worklist


def native_command(system):
    from merit.adapters.config import resolve_runner
    from merit.adapters.registry import SPECS
    runner = resolve_runner(system, SPECS[system].runner_env)
    assert runner, f"RUNNER_UNCONFIGURED_{system}"
    argv = shlex.split(runner)
    assert argv, f"RUNNER_EMPTY_{system}"
    exe = argv[0]
    assert (Path(exe).is_file() if "/" in exe else shutil.which(exe)), (
        f"RUNNER_MISSING_{system}"
    )
    if system == "cosci" and "--cosci-bin" not in argv:
        binary = os.getenv("MERIT_COSCI_BIN")
        assert binary, "COSCI_BIN_MISSING"
        argv.extend(["--cosci-bin", binary])
    return argv + LIMITS[system][0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--request", type=Path, required=True,
                    help="Existing launcher sentinel request (not the study input)")
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--preflight", action="store_true")
    a = ap.parse_args()
    rows, worklist = read_plan()
    array_id = int(os.getenv("SLURM_ARRAY_TASK_ID", "0"))
    chunk_size = int(os.environ["MERIT_BENCH_CHUNK_SIZE"])
    assert 1 <= chunk_size <= 10
    start = array_id * chunk_size
    selected = rows[start:start+chunk_size]
    assert selected, f"EMPTY_ARRAY_CHUNK_{array_id}"
    commands = {s: native_command(s) for s in SYSTEMS}
    print("ARRAY_ELEMENT=", array_id, "CHUNK_ROWS=", len(selected), flush=True)
    print("WORKLIST_SHA256=", digest(worklist), flush=True)
    if a.preflight:
        for row in selected:
            req_path = Path(row["request_path"])
            assert digest(req_path) == row["request_sha256"]
            r = json.loads(req_path.read_text())
            assert r.get("mode") == "baseline" and r.get("use_mesh") is False
            assert r.get("systems") == list(SYSTEMS)
            doi = str(row.get("target_doi") or "").lower()
            assert not doi or doi not in req_path.read_text().lower()
            assert not (r.get("metadata") or {}).get("evidence_pack")
        print("PREFLIGHT=PASS GPU_CALLS=ZERO SCIENTIFIC_TEXT_PRINTED=NO")
        return 0
    assert os.environ.get("MERIT_OPENAI_BASE_URL")
    assert os.environ.get("MERIT_SERVED_MODEL")
    base = Path(os.environ["MERIT_BENCH_RESULTS_ROOT"]) / "tasks"
    base.mkdir(parents=True, exist_ok=True)
    failures = 0
    for row in selected:
        idx = int(row["index"])
        task = base / f"{idx:05d}"
        task.mkdir(mode=0o700, exist_ok=True)
        request_file = Path(row["request_path"])
        assert digest(request_file) == row["request_sha256"]
        request = json.loads(request_file.read_text())
        assert request.get("mode") == "baseline"
        assert not (request.get("metadata") or {}).get("evidence_pack")
        doi = str(row.get("target_doi") or "").lower()
        assert not doi or doi not in request_file.read_text().lower()
        assert request.get("systems") == list(SYSTEMS)
        manifest_path = task / "native-execution.json"
        manifest = json.loads(manifest_path.read_text()) if manifest_path.is_file() else {
            "protocol": "full_researchbench_question_only_native_v1",
            "benchmark_index": idx,
            "discipline": row["discipline"],
            "sample_id": row["sample_id"],
            "request_sha256": row["request_sha256"],
            "worklist_sha256": digest(worklist),
            "model_revision": os.environ.get("MERIT_MODEL_REVISION"),
            "code_commit": os.environ.get("MERIT_CODE_COMMIT"),
            "systems": {},
        }
        assert manifest["request_sha256"] == row["request_sha256"]
        assert manifest["worklist_sha256"] == digest(worklist)
        for system in SYSTEMS:
            prior = manifest["systems"].get(system) or {}
            prior_dir = Path(prior.get("output_dir") or "/nonexistent")
            verified, result_sha, usage = verify_result(system, prior_dir)
            if prior.get("complete") and verified and result_sha == prior.get("result_sha256"):
                print(f"TASK={idx} BACKEND={system} STATUS=SKIP_COMPLETED", flush=True)
                continue
            parent = task / "native" / system
            parent.mkdir(parents=True, exist_ok=True)
            attempt = 1
            while (parent / f"attempt-{attempt:03d}").exists():
                attempt += 1
            output = parent / f"attempt-{attempt:03d}"
            output.mkdir(mode=0o700)
            cmd = commands[system] + [
                "--request", str(request_file), "--output-dir", str(output),
                "--base-url", os.environ["MERIT_OPENAI_BASE_URL"],
                "--model", os.environ["MERIT_SERVED_MODEL"],
            ]
            started = time.monotonic()
            timeout = LIMITS[system][1]
            with (output / "stdout.log").open("x") as out, (output / "stderr.log").open("x") as err:
                try:
                    # Start a dedicated process group: CoSci may spawn child processes.
                    p = subprocess.Popen(cmd, stdout=out, stderr=err,
                                         start_new_session=True)
                    try:
                        rc = p.wait(timeout=timeout)
                        timed_out = False
                    except subprocess.TimeoutExpired:
                        timed_out = True
                        try:
                            os.killpg(p.pid, signal.SIGTERM)
                        except ProcessLookupError:
                            pass
                        try:
                            p.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            try:
                                os.killpg(p.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                            p.wait()
                        rc = 124
                except OSError:
                    rc, timed_out = 127, False
            verified, result_sha, usage = verify_result(system, output)
            complete = rc == 0 and verified
            manifest["systems"][system] = {
                "complete": complete, "exit_code": rc, "timed_out": timed_out,
                "wall_seconds": round(time.monotonic() - started, 3),
                "output_dir": str(output), "result_sha256": result_sha,
                "usage": usage, "usage_status": ("recorded" if usage is not None else "unavailable"),
            }
            atomic_json(manifest_path, manifest)
            print(f"TASK={idx} BACKEND={system} STATUS={'PASS' if complete else 'FAIL'} RC={rc}", flush=True)
        ok = all(manifest["systems"].get(x, {}).get("complete") for x in SYSTEMS)
        manifest["four_native_complete"] = ok
        atomic_json(manifest_path, manifest)
        failures += int(not ok)
        print(f"TASK={idx} FOUR_NATIVE_COMPLETE={'YES' if ok else 'NO'}", flush=True)
    print(f"CHUNK_COMPLETED={len(selected)-failures}/{len(selected)}", flush=True)
    print("C1_C2_RUN=NO (dependent ablation is a separate stage)", flush=True)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
