from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any


RUN_ID_RE = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
)


class RunNotFoundError(FileNotFoundError):
    pass


class ResultNotReadyError(FileNotFoundError):
    pass


def default_run_root() -> Path:
    configured = os.environ.get(
        "MERIT_RUN_ROOT"
    )

    if configured:
        return Path(configured).expanduser().resolve()

    pscratch = os.environ.get("PSCRATCH")

    if pscratch:
        return (
            Path(pscratch)
            / "merit"
            / "runs"
        ).resolve()

    raise RuntimeError(
        "MERIT_RUN_ROOT_OR_PSCRATCH_REQUIRED"
    )


def validate_run_id(
    run_id: str,
) -> str:
    value = str(run_id).strip()

    if not RUN_ID_RE.fullmatch(value):
        raise ValueError(
            "INVALID_MERIT_RUN_ID"
        )

    return value


def run_directory(
    run_id: str,
    *,
    root: Path | None = None,
) -> Path:
    value = validate_run_id(run_id)

    base = (
        root.resolve()
        if root is not None
        else default_run_root()
    )

    candidate = (
        base / value
    ).resolve()

    try:
        candidate.relative_to(base)
    except ValueError as exc:
        raise ValueError(
            "RUN_PATH_ESCAPES_ROOT"
        ) from exc

    return candidate


def read_json(
    path: Path,
) -> dict[str, Any]:
    value = json.loads(
        path.read_text(
            encoding="utf-8"
        )
    )

    if not isinstance(value, dict):
        raise ValueError(
            f"JSON_OBJECT_REQUIRED={path}"
        )

    return value


def get_status(
    run_id: str,
    *,
    root: Path | None = None,
) -> dict[str, Any]:
    directory = run_directory(
        run_id,
        root=root,
    )

    if not directory.is_dir():
        raise RunNotFoundError(run_id)

    status_path = (
        directory / "status.json"
    )

    if status_path.is_file():
        status = read_json(
            status_path
        )

        status.setdefault(
            "run_id",
            run_id,
        )

        return status

    job_path = (
        directory
        / "slurm-job-id.txt"
    )

    if job_path.is_file():
        job_id = (
            job_path
            .read_text(
                encoding="utf-8"
            )
            .strip()
        )

        return {
            "schema":
                "merit-live-status-v1",
            "run_id":
                run_id,
            "state":
                "queued",
            "stage":
                "slurm_queue",
            "message":
                "Waiting for Slurm allocation",
            "slurm_job_id":
                job_id,
        }

    return {
        "schema":
            "merit-live-status-v1",
        "run_id":
            run_id,
        "state":
            "created",
        "stage":
            "request_created",
        "message":
            "Run directory exists but has not been submitted",
    }


def get_result(
    run_id: str,
    *,
    root: Path | None = None,
) -> dict[str, Any]:
    directory = run_directory(
        run_id,
        root=root,
    )

    if not directory.is_dir():
        raise RunNotFoundError(run_id)

    result_path = (
        directory / "result.json"
    )

    if not result_path.is_file():
        raise ResultNotReadyError(
            run_id
        )

    result = read_json(
        result_path
    )

    result.setdefault(
        "run_id",
        run_id,
    )

    return result


def get_events(
    run_id: str,
    *,
    root: Path | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    directory = run_directory(
        run_id,
        root=root,
    )

    if not directory.is_dir():
        raise RunNotFoundError(run_id)

    event_path = (
        directory / "events.jsonl"
    )

    if not event_path.is_file():
        return []

    rows: list[dict[str, Any]] = []

    for line in event_path.read_text(
        encoding="utf-8"
    ).splitlines():
        line = line.strip()

        if not line:
            continue

        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue

        if isinstance(value, dict):
            rows.append(value)

    safe_limit = max(
        1,
        min(
            int(limit),
            1000,
        ),
    )

    return rows[-safe_limit:]
