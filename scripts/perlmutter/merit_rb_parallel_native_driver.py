import argparse
import concurrent.futures
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

base = Path(__file__).with_name("merit_rb_batch_driver.py")
spec = importlib.util.spec_from_file_location("merit_rb_base", base)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def run_one(system, command, req, task):
    parent = task / "native" / system
    parent.mkdir(parents=True, exist_ok=True)

    attempt = 1
    while (parent / f"attempt-{attempt:03d}").exists():
        attempt += 1

    out = parent / f"attempt-{attempt:03d}"
    out.mkdir(mode=0o700)

    command = command + [
        "--request", str(req),
        "--output-dir", str(out),
        "--base-url", os.environ["MERIT_OPENAI_BASE_URL"],
        "--model", os.environ["MERIT_SERVED_MODEL"],
    ]

    started = time.monotonic()
    cap = mod.LIMITS[system][1]
    rc, timed_out = 127, False

    with (out / "stdout.log").open("x") as stdout, \
         (out / "stderr.log").open("x") as stderr:
        try:
            p = subprocess.Popen(
                command, stdout=stdout, stderr=stderr,
                start_new_session=True
            )
            try:
                rc = p.wait(timeout=cap)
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
            rc = 127

    verified, digest, usage = mod.verify_result(system, out)
    return {
        "complete": rc == 0 and verified,
        "exit_code": rc,
        "timed_out": timed_out,
        "wall_seconds": round(time.monotonic() - started, 3),
        "output_dir": str(out),
        "result_sha256": digest,
        "usage": usage,
        "usage_status": (
            "recorded" if usage is not None else "unavailable"
        ),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument(
        "--max-parallel", type=int,
        choices=(1, 2, 3, 4), default=2
    )
    args = parser.parse_args()

    assert args.request.is_file(), "SENTINEL_REQUEST_MISSING"

    rows, worklist = mod.read_plan()
    assert int(os.environ["MERIT_BENCH_CHUNK_SIZE"]) == 1

    row = rows[int(os.environ["SLURM_ARRAY_TASK_ID"])]
    request_file = Path(row["request_path"])

    assert mod.digest(request_file) == row["request_sha256"]
    request = json.loads(request_file.read_text())

    assert request.get("mode") == "baseline"
    assert request.get("use_mesh") is False
    assert request.get("systems") == list(mod.SYSTEMS)
    assert not (request.get("metadata") or {}).get("evidence_pack")

    doi = str(row.get("target_doi") or "").lower()
    assert not doi or doi not in request_file.read_text().lower()

    sak_args, cap = mod.LIMITS["sakana"]
    assert cap == 5400
    assert sak_args[sak_args.index("--expansions") + 1] == "6"
    assert sak_args[sak_args.index("--root-drafts") + 1] == "2"

    if args.preflight:
        print(
            "PREFLIGHT=PASS",
            "BENCHMARK_INDEX=" + str(row["index"]),
            "MAX_PARALLEL=" + str(args.max_parallel),
            "FULL_SAKANA_SEARCH=YES",
            "GPU_CALLS=ZERO",
        )
        return 0

    assert os.environ.get("SLURM_JOB_ID"), "ALLOCATION_REQUIRED"
    assert os.environ.get("MERIT_OPENAI_BASE_URL")
    assert os.environ.get("MERIT_SERVED_MODEL")

    task = (
        Path(os.environ["MERIT_BENCH_RESULTS_ROOT"])
        / "tasks"
        / f"{int(row['index']):05d}"
    )
    task.mkdir(mode=0o700, parents=True, exist_ok=True)

    lock = task / ".parallel-worker-active.lock"
    with lock.open("x") as f:
        f.write(json.dumps({
            "pid": os.getpid(),
            "slurm_job": os.environ["SLURM_JOB_ID"],
        }) + "\n")

    manifest_path = task / "native-execution.json"

    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        assert manifest["request_sha256"] == row["request_sha256"]
        assert manifest["worklist_sha256"] == mod.digest(worklist)
    else:
        manifest = {
            "protocol": "full_researchbench_question_only_native_v1",
            "benchmark_index": int(row["index"]),
            "discipline": row["discipline"],
            "sample_id": row["sample_id"],
            "request_sha256": row["request_sha256"],
            "worklist_sha256": mod.digest(worklist),
            "model_revision": os.environ.get("MERIT_MODEL_REVISION"),
            "code_commit": os.environ.get("MERIT_CODE_COMMIT"),
            "systems": {},
        }

    to_run = []

    for system in mod.SYSTEMS:
        prior = manifest["systems"].get(system) or {}
        ok, digest, _ = mod.verify_result(
            system,
            Path(prior.get("output_dir") or "/nonexistent")
        )
        if (
            prior.get("complete")
            and ok
            and digest == prior.get("result_sha256")
        ):
            print(
                f"TASK={row['index']} BACKEND={system} "
                "STATUS=SKIP_COMPLETED",
                flush=True
            )
        else:
            to_run.append(system)

    commands = {
        system: mod.native_command(system)
        for system in to_run
    }

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=args.max_parallel
    ) as pool:
        futures = {
            pool.submit(
                run_one, system, commands[system], request_file, task
            ): system
            for system in to_run
        }

        for future in concurrent.futures.as_completed(futures):
            system = futures[future]
            result = future.result()
            manifest["systems"][system] = result
            mod.atomic_json(manifest_path, manifest)

            print(
                f"TASK={row['index']} BACKEND={system} "
                f"STATUS={'PASS' if result['complete'] else 'FAIL'} "
                f"RC={result['exit_code']}",
                flush=True
            )

    complete = all(
        manifest["systems"].get(s, {}).get("complete")
        for s in mod.SYSTEMS
    )
    manifest["four_native_complete"] = complete
    mod.atomic_json(manifest_path, manifest)

    print("FOUR_NATIVE_COMPLETE=", complete, flush=True)
    lock.unlink()
    return 0 if complete else 1


if __name__ == "__main__":
    sys.exit(main())
