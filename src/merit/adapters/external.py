from __future__ import annotations

import os
import shlex
import subprocess
from pathlib import Path

from merit.adapters.config import resolve_runner
from merit.adapters.registry import SPECS
from merit.models import BackendResult


def run_external_backend(
    system: str,
    request_file: Path,
    output_dir: Path,
) -> BackendResult:

    spec = SPECS[
        system
    ]

    runner = resolve_runner(
        system,
        spec.runner_env,
    )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    if not runner:
        return BackendResult(
            system=system,
            status="not_configured",
            output_dir=str(
                output_dir
            ),
            message=(
                f"{spec.runner_env} "
                "is not configured yet"
            ),
        )

    command = [
        *shlex.split(
            runner
        ),
        "--request",
        str(request_file),
        "--output-dir",
        str(output_dir),
    ]

    stdout_file = (
        output_dir
        / "stdout.log"
    )

    stderr_file = (
        output_dir
        / "stderr.log"
    )

    with (
        stdout_file.open(
            "w"
        ) as out,
        stderr_file.open(
            "w"
        ) as err,
    ):
        proc = subprocess.run(
            command,
            stdout=out,
            stderr=err,
            text=True,
            check=False,
        )

    result_file = (
        output_dir
        / "result.json"
    )

    return BackendResult(
        system=system,
        status=(
            "completed"
            if proc.returncode == 0
            else "failed"
        ),
        output_dir=str(
            output_dir
        ),
        return_code=proc.returncode,
        result_file=(
            str(result_file)
            if result_file.exists()
            else None
        ),
    )
