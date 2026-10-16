#!/usr/bin/env python3
"""Four independent native MERIT systems on one running Glimmer server."""
import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from merit.adapters.config import resolve_runner
from merit.adapters.registry import SPECS

os.umask(0o077)

ap = argparse.ArgumentParser()
ap.add_argument("--request", type=Path, required=True)
ap.add_argument("--run-dir", type=Path, required=True)
ap.add_argument("--preflight", action="store_true")
args = ap.parse_args()

raw = args.request.read_bytes()
request = json.loads(raw)
evidence = request["metadata"]["evidence_pack"]

expected_sha = (
    "c7dd4b32d8f9fe343a894366b81e6841ca0f3e0c1ff9e2e2a7f3b049c0bbaeaa"
)
actual_sha = hashlib.sha256(evidence.encode()).hexdigest()

assert actual_sha == expected_sha, "EVIDENCE_CHECKSUM_MISMATCH"
assert request["systems"] == ["direct", "cosci", "robin", "sakana"]
assert request["mode"] == "merit_grounded"
assert len(json.loads(evidence)["papers"]) == 19
assert "10.1016/j.compositesb.2023.111075" not in evidence.lower()

# Native framework architectures are preserved.
# Parameters bound this first development execution.
options = {
    "direct": (
        ["--max-tokens", "3072"], 900
    ),
    "cosci": (
        ["--wall-clock", "600",
         "--concurrency", "1",
         "--max-ideas", "4"], 1100
    ),
    "robin": (
        ["--ranking-concurrency", "2",
         "--timeout", "1200"], 1450
    ),
    "sakana": (
        ["--root-drafts", "2",
         "--expansions", "6",
         "--max-depth", "3",
         "--max-children", "2",
         "--timeout", "1500"], 1850
    ),
}

plans = []
for system, (flags, timeout) in options.items():
    runner = resolve_runner(
        system, SPECS[system].runner_env
    )
    assert runner, f"RUNNER_MISSING:{system}"

    command = shlex.split(runner)
    executable = command[0]
    available = (
        Path(executable).is_file()
        if "/" in executable
        else shutil.which(executable) is not None
    )
    assert available, f"RUNNER_EXECUTABLE_MISSING:{system}"

    if system == "cosci" and "--cosci-bin" not in command:
        cosci_bin = os.environ.get("MERIT_COSCI_BIN", "").strip()
        assert cosci_bin, "COSCI_BIN_NOT_CONFIGURED"
        command.extend(["--cosci-bin", cosci_bin])

    command.extend(flags)
    plans.append((system, command, timeout))

if args.preflight:
    print("NATIVE_PREFLIGHT=PASS")
    print("SYSTEMS=" + ",".join(p[0] for p in plans))
    print("EVIDENCE_SHA256=" + actual_sha)
    print("MODEL_NOT_LOADED=TRUE")
    raise SystemExit(0)

root = args.run_dir
assert root.is_dir()
assert args.request.is_file()

results = []

for system, base_command, timeout in plans:
    dest = root / "native" / system
    dest.mkdir(parents=True, exist_ok=False)

    command = base_command + [
        "--request", str(args.request),
        "--output-dir", str(dest),
        "--base-url", os.environ["MERIT_OPENAI_BASE_URL"],
        "--model", os.environ["MERIT_SERVED_MODEL"],
    ]

    start = time.monotonic()
    with (dest / "stdout.log").open("x") as stdout, \
         (dest / "stderr.log").open("x") as stderr:
        try:
            proc = subprocess.run(
                command,
                stdout=stdout,
                stderr=stderr,
                timeout=timeout,
                cwd=Path.home() / "merit",
            )
            rc = proc.returncode
            timed_out = False
        except subprocess.TimeoutExpired:
            rc = 124
            timed_out = True

    result_file = dest / "result.json"
    success = dest / "SUCCESS"

    ok = (
        rc == 0
        and result_file.is_file()
        and success.is_file()
    )

    record = {
        "system": system,
        "completed": ok,
        "exit_code": rc,
        "timed_out": timed_out,
        "elapsed_seconds": round(
            time.monotonic() - start, 1
        ),
        "result_sha256": (
            hashlib.sha256(
                result_file.read_bytes()
            ).hexdigest()
            if result_file.is_file()
            else None
        ),
    }
    results.append(record)

    print(
        f"BACKEND={system} "
        f"STATUS={'PASS' if ok else 'FAIL'} "
        f"RC={rc}",
        flush=True,
    )

manifest = {
    "protocol": "target_excluded_contemporary_development_only",
    "model_revision": os.getenv("MERIT_MODEL_REVISION"),
    "code_commit": os.getenv("MERIT_CODE_COMMIT"),
    "request_sha256": hashlib.sha256(raw).hexdigest(),
    "evidence_sha256": actual_sha,
    "native_parameters": {
        name: {
            "flags": flags,
            "wall_timeout_seconds": limit,
        }
        for name, (flags, limit) in options.items()
    },
    "systems": results,
}

(root / "native-manifest.json").write_text(
    json.dumps(manifest, indent=2) + "\n"
)

completed = sum(r["completed"] for r in results)
print(f"NATIVE_COMPLETED={completed}/4")
print("SCIENTIFIC_TEXT_NOT_PRINTED=TRUE")

raise SystemExit(0 if completed == 4 else 1)
