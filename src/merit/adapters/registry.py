from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from merit.adapters.config import resolve_runner


@dataclass(frozen=True)
class BackendSpec:
    name: str
    label: str
    repo_name: str | None
    runner_env: str


def runtime_root() -> Path:
    pscratch = os.environ.get("PSCRATCH")

    if not pscratch:
        raise RuntimeError("PSCRATCH_IS_NOT_SET")

    return Path(pscratch) / "merit"


SPECS = {
    "direct": BackendSpec(
        name="direct",
        label="Direct baseline",
        repo_name=None,
        runner_env="MERIT_DIRECT_RUNNER",
    ),

    "cosci": BackendSpec(
        name="cosci",
        label="LLNL Open AI Co-Scientist",
        repo_name="open-ai-co-scientist",
        runner_env="MERIT_COSCI_RUNNER",
    ),

    "robin": BackendSpec(
        name="robin",
        label="FutureHouse Robin",
        repo_name="robin",
        runner_env="MERIT_ROBIN_RUNNER",
    ),

    "sakana": BackendSpec(
        name="sakana",
        label="Sakana AI Scientist v2 / BFTS",
        repo_name="AI-Scientist-v2",
        runner_env="MERIT_SAKANA_RUNNER",
    ),
}


ORDER = [
    "direct",
    "cosci",
    "robin",
    "sakana",
]


def resolve_systems(value: str) -> list[str]:
    value = value.strip().lower()

    if value in {
        "all",
        "community",
    }:
        return list(ORDER)

    systems = [
        x.strip().lower()
        for x in value.split(",")
        if x.strip()
    ]

    unknown = [
        x
        for x in systems
        if x not in SPECS
    ]

    if unknown:
        raise ValueError(
            "UNKNOWN_SYSTEMS="
            + ",".join(unknown)
        )

    if not systems:
        raise ValueError(
            "NO_SYSTEMS_SELECTED"
        )

    return systems


def describe_backend(name: str) -> dict:
    spec = SPECS[name]

    root = runtime_root()

    repo = (
        root
        / "upstream"
        / spec.repo_name
        if spec.repo_name
        else None
    )

    runner = resolve_runner(
        name,
        spec.runner_env,
    )

    return {
        "name": name,
        "label": spec.label,
        "repository": (
            str(repo)
            if repo
            else None
        ),
        "repository_present": (
            repo.exists()
            if repo
            else None
        ),
        "runner_env": spec.runner_env,
        "runner": runner,
        "configured": bool(runner),
    }
