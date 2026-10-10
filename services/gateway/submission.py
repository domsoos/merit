from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from merit.telemetry import (
    atomic_write_json,
    update_status,
)

from services.gateway.models import (
    GatewayRunRequest,
)

from services.gateway.run_store import (
    default_run_root,
    read_json,
    run_directory,
)

from services.gateway.sfapi import (
    SfapiClient,
    SfapiError,
    SfapiTaskNotComplete,
    extract_slurm_job_id,
)


RUN_ID_SAFE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
)


@dataclass(frozen=True)
class PreparedRun:
    run_id: str
    control_dir: Path
    compute_dir: Path
    request_path: Path
    submit_script_path: Path
    sfapi_script_path: Path


def required_absolute_env(
    name: str,
) -> Path:
    value = str(
        os.environ.get(name)
        or ""
    ).strip()

    if not value:
        raise RuntimeError(
            f"MISSING_ENV={name}"
        )

    path = Path(value)

    if not path.is_absolute():
        raise RuntimeError(
            f"ENV_MUST_BE_ABSOLUTE={name}"
        )

    return path


def new_run_id() -> str:
    stamp = (
        datetime.now(timezone.utc)
        .strftime("%Y%m%dT%H%M%SZ")
    )

    random_part = os.urandom(4).hex()

    return (
        f"merit-live-"
        f"{stamp}-"
        f"{random_part}"
    )


def slurm_account() -> str:
    return str(
        os.environ.get(
            "MERIT_SLURM_ACCOUNT",
            "m5216_g",
        )
    ).strip()


def slurm_qos() -> str:
    return str(
        os.environ.get(
            "MERIT_SLURM_QOS",
            "shared",
        )
    ).strip()


def slurm_constraint() -> str:
    return str(
        os.environ.get(
            "MERIT_SLURM_CONSTRAINT",
            "gpu&hbm80g",
        )
    ).strip()


def _quote_shell(
    value: str | Path,
) -> str:
    text = str(value)

    return (
        "'"
        + text.replace(
            "'",
            "'\"'\"'",
        )
        + "'"
    )


def build_submission_script(
    *,
    run_id: str,
    control_dir: Path,
    compute_dir: Path,
    code_root: Path,
) -> str:
    live_runner = (
        code_root
        / "scripts"
        / "perlmutter"
        / "merit_live_run.slurm"
    )

    request_path = (
        control_dir / "request.json"
    )

    stdout_path = (
        control_dir / "slurm.out"
    )

    stderr_path = (
        control_dir / "slurm.err"
    )

    return f"""#!/bin/bash

#SBATCH -A {slurm_account()}
#SBATCH -C {slurm_constraint()}
#SBATCH -q {slurm_qos()}
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 64
#SBATCH --gpus=2
#SBATCH --time=02:00:00
#SBATCH -J merit-live
#SBATCH -o {stdout_path}
#SBATCH -e {stderr_path}

set -euo pipefail

export MERIT_CONTROL_DIR={_quote_shell(control_dir)}
export MERIT_GATEWAY_RUN_ID={_quote_shell(run_id)}
export MERIT_CODE_ROOT={_quote_shell(code_root)}

exec \\
    {_quote_shell(live_runner)} \\
    {_quote_shell(request_path)} \\
    {_quote_shell(compute_dir)}
"""


def prepare_run(
    request: GatewayRunRequest,
    *,
    run_id: str | None = None,
) -> PreparedRun:
    run_id = (
        str(run_id).strip()
        if run_id is not None
        else new_run_id()
    )

    if not RUN_ID_SAFE.fullmatch(
        run_id
    ):
        raise ValueError(
            "INVALID_RUN_ID"
        )

    control_root = (
        default_run_root()
    )

    control_dir = run_directory(
        run_id,
        root=control_root,
    )

    if control_dir.exists():
        raise FileExistsError(
            f"RUN_ALREADY_EXISTS={run_id}"
        )

    control_dir.mkdir(
        parents=True,
        mode=0o2770,
    )

    try:
        control_dir.chmod(
            0o2770
        )
    except PermissionError:
        pass

    compute_root = (
        required_absolute_env(
            "MERIT_PERLMUTTER_RUN_ROOT"
        )
    )

    code_root = (
        required_absolute_env(
            "MERIT_PERLMUTTER_CODE_ROOT"
        )
    )

    compute_dir = (
        compute_root / run_id
    )

    compute_request = (
        request.to_compute_request()
    )

    compute_request[
        "gateway_run_id"
    ] = run_id

    atomic_write_json(
        control_dir
        / "request.json",
        compute_request,
    )

    perlmutter_control_dir = (
        required_absolute_env(
            "MERIT_PERLMUTTER_CONTROL_ROOT"
        )
        / run_id
    )

    script = build_submission_script(
        run_id=run_id,
        control_dir=perlmutter_control_dir,
        compute_dir=compute_dir,
        code_root=code_root,
    )

    submit_script_path = (
        control_dir
        / "submit.slurm"
    )

    submit_script_path.write_text(
        script,
        encoding="utf-8",
    )

    submit_script_path.chmod(
        0o750
    )

    update_status(
        control_dir,
        run_id=run_id,
        state="created",
        stage="gateway_created",
        message=(
            "Gateway run created; "
            "awaiting SFAPI submission"
        ),
        extra={
            "control_dir":
                str(control_dir),
            "compute_dir":
                str(compute_dir),
        },
    )

    return PreparedRun(
        run_id=run_id,
        control_dir=control_dir,
        compute_dir=compute_dir,
        request_path=(
            control_dir
            / "request.json"
        ),
        submit_script_path=(
            submit_script_path
        ),
        sfapi_script_path=(
            perlmutter_control_dir / "submit.slurm"
        ),
    )


def submit_prepared_run(
    prepared: PreparedRun,
    client: SfapiClient,
) -> dict[str, Any]:
    update_status(
        prepared.control_dir,
        run_id=prepared.run_id,
        state="submitting",
        stage="sfapi_submission",
        message=(
            "Submitting job to "
            "Perlmutter through SFAPI"
        ),
    )

    task_id = client.submit_job(
        prepared.sfapi_script_path
    )

    (
        prepared.control_dir
        / "sfapi-task-id.txt"
    ).write_text(
        task_id + "\n",
        encoding="utf-8",
    )

    update_status(
        prepared.control_dir,
        run_id=prepared.run_id,
        state="submitting",
        stage="sfapi_submission",
        message=(
            "SFAPI accepted the submission request"
        ),
        extra={
            "sfapi_task_id":
                task_id,
        },
    )

    return {
        "run_id":
            prepared.run_id,
        "sfapi_task_id":
            task_id,
        "state":
            "submitting",
    }


def submit_run(
    request: GatewayRunRequest,
    client: SfapiClient,
) -> dict[str, Any]:
    prepared = prepare_run(
        request
    )

    try:
        return submit_prepared_run(
            prepared,
            client,
        )

    except Exception as exc:
        update_status(
            prepared.control_dir,
            run_id=prepared.run_id,
            state="failed",
            stage="sfapi_submission",
            message=str(exc),
            extra={
                "error":
                    str(exc),
            },
        )

        raise


def sfapi_task_id(
    run_id: str,
) -> str | None:
    directory = run_directory(
        run_id
    )

    path = (
        directory
        / "sfapi-task-id.txt"
    )

    if not path.is_file():
        return None

    value = (
        path.read_text(
            encoding="utf-8"
        )
        .strip()
    )

    return value or None


def reconcile_submission(
    run_id: str,
    client: SfapiClient,
) -> dict[str, Any]:
    directory = run_directory(
        run_id
    )

    status_path = (
        directory / "status.json"
    )

    if status_path.is_file():
        existing = read_json(
            status_path
        )

        # Once Perlmutter/CFS telemetry has moved the
        # run past the submission/queue phase, do not
        # overwrite scientific execution status.
        stage = str(
            existing.get("stage")
            or ""
        )

        if stage not in {
            "gateway_created",
            "sfapi_submission",
            "slurm_queue",
        }:
            return existing

    task_id = sfapi_task_id(
        run_id
    )

    if not task_id:
        raise RuntimeError(
            "RUN_HAS_NO_SFAPI_TASK_ID"
        )

    task = client.get_task(
        task_id
    )

    task_status = str(
        task.get("status")
        or ""
    ).lower()

    if task_status in {
        "failed",
        "error",
        "cancelled",
        "canceled",
        "expired",
    }:
        error_code = (
            f"SFAPI_TASK_{task_status.upper()}"
        )

        return update_status(
            directory,
            run_id=run_id,
            state="failed",
            stage="sfapi_submission",
            message=(
                f"SFAPI submission task ended: "
                f"{task_status}"
            ),
            extra={
                "sfapi_task_id": task_id,
                "sfapi_task_status": task_status,
                "error": error_code,
            },
        )

    if task_status not in {
        "complete",
        "completed",
    }:
        return update_status(
            directory,
            run_id=run_id,
            state="submitting",
            stage="sfapi_submission",
            message=(
                "Waiting for SFAPI job "
                "submission task"
            ),
            extra={
                "sfapi_task_id":
                    task_id,
                "sfapi_task_status":
                    task_status,
            },
        )

    try:
        job_id = (
            extract_slurm_job_id(
                task
            )
        )

    except (
        SfapiError,
        SfapiTaskNotComplete,
    ) as exc:
        return update_status(
            directory,
            run_id=run_id,
            state="failed",
            stage="sfapi_submission",
            message=str(exc),
            extra={
                "sfapi_task_id":
                    task_id,
                "error":
                    str(exc),
            },
        )

    (
        directory
        / "slurm-job-id.txt"
    ).write_text(
        job_id + "\n",
        encoding="utf-8",
    )

    return update_status(
        directory,
        run_id=run_id,
        state="queued",
        stage="slurm_queue",
        message=(
            "Job submitted to Slurm; "
            "waiting for allocation"
        ),
        extra={
            "sfapi_task_id":
                task_id,
            "slurm_job_id":
                job_id,
        },
    )
