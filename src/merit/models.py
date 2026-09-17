from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class RunMode(str, Enum):
    baseline = "baseline"
    merit_grounded = "merit_grounded"


class RunRequest(BaseModel):
    run_id: str
    goal: str = Field(min_length=1)

    systems: list[str]

    mode: RunMode = RunMode.baseline

    constraints: list[str] = []

    cutoff_year: int | None = None

    use_mesh: bool = False

    community: bool = False

    metadata: dict[str, Any] = {}


class BackendLaunch(BaseModel):
    system: str
    configured: bool
    repository: str | None = None
    runner: str | None = None
    command: list[str] | None = None


class BackendResult(BaseModel):
    system: str
    status: str

    output_dir: str

    return_code: int | None = None

    result_file: str | None = None

    message: str | None = None


class MeritRunResult(BaseModel):
    status: str
    request: RunRequest

    run_dir: str

    mesh: dict[str, Any] | None = None

    community: dict[str, Any] | None = None

    community_failure: str | None = None

    backends: list[BackendResult] = Field(
        default_factory=list
    )
    backend_failures: list[dict[str, Any]] = Field(
        default_factory=list
    )
