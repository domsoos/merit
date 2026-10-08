from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


STATUS_SCHEMA = "merit-live-status-v1"
EVENT_SCHEMA = "merit-live-event-v1"

CONTROL_DIR_ENV = "MERIT_CONTROL_DIR"


def utc_now() -> str:
    return datetime.now(
        timezone.utc
    ).isoformat()


def _read_json(
    path: Path,
) -> dict[str, Any]:
    if not path.is_file():
        return {}

    try:
        value = json.loads(
            path.read_text(
                encoding="utf-8"
            )
        )
    except Exception:
        return {}

    return (
        value
        if isinstance(value, dict)
        else {}
    )


def _control_directory(
    run_dir: str | Path,
) -> Path | None:
    value = str(
        os.environ.get(
            CONTROL_DIR_ENV
        )
        or ""
    ).strip()

    if not value:
        return None

    control = (
        Path(value)
        .expanduser()
    )

    local = Path(run_dir)

    try:
        if (
            control.resolve()
            == local.resolve()
        ):
            return None
    except Exception:
        pass

    return control


def atomic_write_json(
    path: Path,
    value: dict[str, Any],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary = path.with_name(
        f".{path.name}.{os.getpid()}.tmp"
    )

    with temporary.open(
        "w",
        encoding="utf-8",
    ) as handle:
        json.dump(
            value,
            handle,
            indent=2,
            ensure_ascii=False,
        )

        handle.write("\n")
        handle.flush()
        os.fsync(
            handle.fileno()
        )

    os.replace(
        temporary,
        path,
    )


def write_json_artifact(
    run_dir: str | Path,
    filename: str,
    value: dict[str, Any],
) -> None:
    directory = Path(run_dir)

    atomic_write_json(
        directory / filename,
        value,
    )

    control = _control_directory(
        directory
    )

    if control is not None:
        atomic_write_json(
            control / filename,
            value,
        )


def _append_event_file(
    path: Path,
    record: dict[str, Any],
) -> None:
    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with path.open(
        "a",
        encoding="utf-8",
    ) as handle:
        handle.write(
            json.dumps(
                record,
                ensure_ascii=False,
            )
            + "\n"
        )

        handle.flush()
        os.fsync(
            handle.fileno()
        )


def append_event(
    run_dir: str | Path,
    *,
    event: str,
    stage: str | None = None,
    message: str | None = None,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    directory = Path(run_dir)

    directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    record: dict[str, Any] = {
        "schema":
            EVENT_SCHEMA,
        "timestamp":
            utc_now(),
        "event":
            str(event),
    }

    if stage is not None:
        record["stage"] = str(
            stage
        )

    if message is not None:
        record["message"] = str(
            message
        )

    if data:
        record["data"] = data

    _append_event_file(
        directory / "events.jsonl",
        record,
    )

    control = _control_directory(
        directory
    )

    if control is not None:
        _append_event_file(
            control / "events.jsonl",
            record,
        )

    return record


def update_status(
    run_dir: str | Path,
    *,
    state: str,
    stage: str,
    run_id: str | None = None,
    message: str | None = None,
    progress: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    directory = Path(run_dir)

    directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    status_path = (
        directory / "status.json"
    )

    current = _read_json(
        status_path
    )

    control = _control_directory(
        directory
    )

    # Preserve gateway-side metadata such as
    # sfapi_task_id, slurm_job_id, control_dir
    # and compute_dir when the compute worker
    # produces its first local status update.
    if (
        not current
        and control is not None
    ):
        current = _read_json(
            control / "status.json"
        )

    timestamp = utc_now()

    if not current:
        current = {
            "schema":
                STATUS_SCHEMA,
            "created_at":
                timestamp,
        }

    current["schema"] = (
        STATUS_SCHEMA
    )

    current["state"] = str(
        state
    )

    current["stage"] = str(
        stage
    )

    current["updated_at"] = (
        timestamp
    )

    if run_id is not None:
        current["run_id"] = str(
            run_id
        )

    if message is not None:
        current["message"] = str(
            message
        )

    if progress is not None:
        current["progress"] = (
            progress
        )

    if extra:
        current.update(
            extra
        )

    write_json_artifact(
        directory,
        "status.json",
        current,
    )

    append_event(
        directory,
        event="status",
        stage=stage,
        message=message,
        data={
            "state":
                state,
            "progress":
                progress or {},
        },
    )

    return current


def fail_status(
    run_dir: str | Path,
    *,
    stage: str,
    error: str,
    run_id: str | None = None,
) -> dict[str, Any]:
    return update_status(
        run_dir,
        state="failed",
        stage=stage,
        run_id=run_id,
        message=str(error),
        extra={
            "error":
                str(error),
        },
    )
