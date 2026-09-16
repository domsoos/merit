from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class NormalizedUsage(BaseModel):
    llm_calls: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    token_counts_complete: bool | None = None
    elapsed_seconds: float | None = None

    native: dict[str, Any] = Field(
        default_factory=dict
    )


class NormalizedHypothesis(BaseModel):
    source_system: str

    title: str | None = None
    hypothesis: str

    mechanism: str | None = None
    predicted_outcome: str | None = None
    falsification_test: str | None = None
    rationale: str | None = None

    native_id: str | None = None
    native_score: float | None = None
    native_rank: int | None = None

    verified_evidence: list[Any] = Field(
        default_factory=list
    )
    native_citations: list[Any] = Field(
        default_factory=list
    )
    agent_provenance: dict[str, Any] = Field(
        default_factory=dict
    )


class NormalizedBackendResult(BaseModel):
    schema_version: str = "merit-normalized-v1"

    system: str
    status: str

    architecture: str | None = None
    backend: str | None = None
    model: str | None = None
    mode: str | None = None
    goal: str | None = None

    selected_candidate: (
        NormalizedHypothesis | None
    ) = None

    usage: NormalizedUsage
    provenance: dict[str, Any] = Field(
        default_factory=dict
    )

    native_result_path: str
    native_result_sha256: str

    native_top_level_keys: list[str] = Field(
        default_factory=list
    )
