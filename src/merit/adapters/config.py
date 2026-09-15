from __future__ import annotations

import os
import subprocess
from pathlib import Path


def merit_source_root() -> Path:
    override = os.environ.get(
        "MERIT_HOME"
    )

    if override:
        return Path(
            override
        ).expanduser()

    return (
        Path.home()
        / "merit"
    )


def backend_config_path(
    system: str,
) -> Path:
    return (
        merit_source_root()
        / "config"
        / "backends"
        / f"{system}.env"
    )


def load_backend_config(
    system: str,
) -> dict[str, str]:
    path = backend_config_path(
        system
    )

    if not path.is_file():
        return {}

    proc = subprocess.run(
        [
            "/bin/bash",
            "-c",
            (
                'set -a\n'
                'source "$1"\n'
                'env -0\n'
            ),
            "merit-backend-config",
            str(path),
        ],
        env=os.environ.copy(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )

    if proc.returncode != 0:
        stderr = proc.stderr.decode(
            errors="replace"
        ).strip()

        raise RuntimeError(
            "BACKEND_CONFIG_LOAD_FAILED="
            f"{system}:"
            f"{path}:"
            f"rc={proc.returncode}:"
            f"{stderr}"
        )

    loaded: dict[str, str] = {}

    for entry in proc.stdout.split(
        b"\0"
    ):
        if not entry:
            continue

        if b"=" not in entry:
            continue

        key, value = entry.split(
            b"=",
            1,
        )

        loaded[
            os.fsdecode(key)
        ] = os.fsdecode(value)

    return loaded


def resolve_runner(
    system: str,
    runner_env: str,
) -> str | None:
    explicit = os.environ.get(
        runner_env
    )

    if explicit:
        return explicit

    config = load_backend_config(
        system
    )

    runner = config.get(
        runner_env
    )

    if not runner:
        return None

    return runner
