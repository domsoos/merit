from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


STATUS_SCHEMA = "merit-live-status-v1"
EVENT_SCHEMA = "merit-live-event-v1"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}

    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}

    return value if isinstance(value, dict) else {}


def atomic_write_json(
    path: Path,
    value: dict[str, Any],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    temporary = path.with_name(
        f".{path.name}.{os.getpid()}.tmp"
    )

    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(
            value,
            handle,
            indent=2,
            ensure_ascii=False,
        )
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())

    os.replace(temporary, path)


def append_event(
    run_dir: str | Path,
    *,
    event: str,
    stage: str | None = None,
    message: str | None = None,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    directory = Path(run_dir)
    directory.mkdir(parents=True, exist_ok=True)

    record: dict[str, Any] = {
        "schema": EVENT_SCHEMA,
        "timestamp": utc_now(),
        "event": str(event),
    }

    if stage is not None:
        record["stage"] = str(stage)

    if message is not None:
        record["message"] = str(message)

    if data:
        record["data"] = data

    path = directory / "events.jsonl"

    with path.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                record,
                ensure_ascii=False,
            )
            + "\n"
        )
        handle.flush()
        os.fsync(handle.fileno())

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
    directory.mkdir(parents=True, exist_ok=True)

    status_path = directory / "status.json"

    current = _read_json(status_path)

    timestamp = utc_now()

    if not current:
        current = {
            "schema": STATUS_SCHEMA,
            "created_at": timestamp,
        }

    current["schema"] = STATUS_SCHEMA
    current["state"] = str(state)
    current["stage"] = str(stage)
    current["updated_at"] = timestamp

    if run_id is not None:
        current["run_id"] = str(run_id)

    if message is not None:
        current["message"] = str(message)

    if progress is not None:
        current["progress"] = progress

    if extra:
        current.update(extra)

    atomic_write_json(
        status_path,
        current,
    )

    append_event(
        directory,
        event="status",
        stage=stage,
        message=message,
        data={
            "state": state,
            "progress": progress or {},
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
            "error": str(error),
        },
    )
