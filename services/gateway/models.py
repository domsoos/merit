from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, model_validator


EvidenceTarget = Literal[10, 20, 30]

LiteratureMix = Literal[
    "balanced",
    "recent_80",
]

Pipeline = Literal[
    "literature",
    "community",
]


class GatewayRunRequest(BaseModel):
    """
    Public MERIT gateway request.

    These are user-facing scientific controls.
    Internal acceptance thresholds remain server-controlled.
    """

    claim: str = Field(
        min_length=10,
        max_length=12000,
    )

    pipeline: Pipeline = "literature"

    evidence_target: EvidenceTarget = 20

    literature_mix: LiteratureMix = "recent_80"

    recent_since: date = date(
        2025,
        1,
        1,
    )

    max_reviewed: int = Field(
        default=80,
        ge=20,
        le=200,
    )

    @model_validator(mode="after")
    def validate_review_budget(
        self,
    ) -> "GatewayRunRequest":
        if (
            self.max_reviewed
            < self.evidence_target
        ):
            raise ValueError(
                "max_reviewed must be >= "
                "evidence_target"
            )

        return self

    @property
    def recent_fraction(
        self,
    ) -> float | None:
        if self.literature_mix == "recent_80":
            return 0.80

        return None

    def to_compute_request(
        self,
    ) -> dict:
        """
        Convert the public request into the stable
        Perlmutter request schema.

        Some fields are forward-compatible and will become
        active when adaptive EvidencePack20 retrieval lands.
        """

        return {
            "schema":
                "merit-live-request-v1",

            "pipeline":
                self.pipeline,

            "claim":
                self.claim.strip(),

            # Retrieval universe
            "catalog_limit":
                300,

            # Larger semantic pool for Grounded20+
            "qwen_limit":
                120,

            # Compatibility with current fixed reviewer path.
            # Adaptive review will supersede this.
            "review_top_k":
                min(
                    self.max_reviewed,
                    80,
                ),

            "review_batch_size":
                2,

            # Scientific acceptance standard:
            # intentionally NOT user-adjustable.
            "min_confidence":
                0.55,

            # Grounded20+ controls
            "target_accepted":
                self.evidence_target,

            "max_reviewed":
                self.max_reviewed,

            # Recency balancing
            "literature_mix":
                self.literature_mix,

            "recent_fraction":
                self.recent_fraction,

            "recent_since":
                (
                    self.recent_since
                    .isoformat()
                ),

            "recent_until":
                None,
        }


class GatewayRunCreated(BaseModel):
    run_id: str
    status: str = "queued"
    status_url: str
    result_url: str


class GatewayRunStatus(BaseModel):
    run_id: str
    state: str
    stage: str
    message: str | None = None
    scientific_status: str | None = None
    slurm_job_id: str | None = None


class GatewayError(BaseModel):
    error: str
    detail: str | None = None
