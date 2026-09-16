from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from merit.community.models import (
    NormalizedBackendResult,
    NormalizedHypothesis,
    NormalizedUsage,
)


def _as_dict(
    value: Any,
) -> dict[str, Any]:
    if isinstance(value, dict):
        return value

    return {}


def _as_list(
    value: Any,
) -> list[Any]:
    if isinstance(value, list):
        return value

    return []


def _as_float(
    value: Any,
) -> float | None:
    if isinstance(value, bool):
        return None

    if isinstance(value, (int, float)):
        return float(value)

    return None


def _as_int(
    value: Any,
) -> int | None:
    if isinstance(value, bool):
        return None

    if isinstance(value, int):
        return value

    return None


def _normalize_usage(
    result: dict[str, Any],
) -> NormalizedUsage:
    usage = _as_dict(
        result.get("usage")
    )

    return NormalizedUsage(
        llm_calls=_as_int(
            usage.get("llm_calls")
        ),
        prompt_tokens=_as_int(
            usage.get("prompt_tokens")
        ),
        completion_tokens=_as_int(
            usage.get("completion_tokens")
        ),
        total_tokens=_as_int(
            usage.get("total_tokens")
        ),
        token_counts_complete=(
            usage.get("token_counts_complete")
            if isinstance(
                usage.get(
                    "token_counts_complete"
                ),
                bool,
            )
            else None
        ),
        elapsed_seconds=_as_float(
            result.get("elapsed_seconds")
        ),
        native=usage,
    )


def _selected_candidate(
    result: dict[str, Any],
) -> NormalizedHypothesis | None:
    system = str(
        result.get("system") or ""
    )

    final_text = result.get(
        "final_hypothesis"
    )

    if not isinstance(
        final_text,
        str,
    ) or not final_text.strip():
        return None

    winner = _as_dict(
        result.get("winner")
    )

    if system == "sakana":
        return NormalizedHypothesis(
            source_system=system,
            title=winner.get("title"),
            hypothesis=(
                winner.get("hypothesis")
                if isinstance(
                    winner.get("hypothesis"),
                    str,
                )
                else final_text
            ),
            mechanism=winner.get(
                "mechanism"
            ),
            predicted_outcome=winner.get(
                "predicted_outcome"
            ),
            falsification_test=winner.get(
                "falsification_test"
            ),
            rationale=winner.get(
                "rationale"
            ),
            native_id=(
                str(winner["node_id"])
                if winner.get("node_id")
                is not None
                else None
            ),
            native_score=_as_float(
                winner.get("score")
            ),
            verified_evidence=[],
            native_citations=[],
            agent_provenance={},
        )

    if system == "robin":
        return NormalizedHypothesis(
            source_system=system,
            title=winner.get("title"),
            hypothesis=(
                winner.get("hypothesis")
                if isinstance(
                    winner.get("hypothesis"),
                    str,
                )
                else final_text
            ),
            rationale=winner.get(
                "reasoning"
            ),
            native_id=(
                str(winner["index"])
                if winner.get("index")
                is not None
                else None
            ),
        )

    return NormalizedHypothesis(
        source_system=system,
        hypothesis=final_text,
    )


def normalize_result(
    result: dict[str, Any],
    *,
    native_result_path: str,
    native_result_sha256: str,
) -> NormalizedBackendResult:
    system = result.get("system")

    if not isinstance(
        system,
        str,
    ) or not system:
        raise ValueError(
            "NORMALIZATION_MISSING_SYSTEM"
        )

    status = result.get("status")

    if not isinstance(
        status,
        str,
    ) or not status:
        raise ValueError(
            "NORMALIZATION_MISSING_STATUS"
        )

    provenance = _as_dict(
        result.get("provenance")
    )

    selected = _selected_candidate(
        result
    )

    if (
        status == "completed"
        and selected is None
    ):
        raise ValueError(
            "NORMALIZATION_COMPLETED_WITHOUT_"
            "FINAL_HYPOTHESIS="
            f"{system}"
        )

    return NormalizedBackendResult(
        system=system,
        status=status,
        architecture=result.get(
            "architecture"
        ),
        backend=result.get(
            "backend"
        ),
        model=result.get(
            "model"
        ),
        mode=result.get(
            "mode"
        ),
        goal=result.get(
            "goal"
        ),
        selected_candidate=selected,
        usage=_normalize_usage(
            result
        ),
        provenance=provenance,
        native_result_path=(
            native_result_path
        ),
        native_result_sha256=(
            native_result_sha256
        ),
        native_top_level_keys=sorted(
            str(k)
            for k in result.keys()
        ),
    )


def normalize_result_file(
    path: str | Path,
) -> NormalizedBackendResult:
    path = Path(path)

    data = path.read_bytes()

    digest = hashlib.sha256(
        data
    ).hexdigest()

    result = json.loads(
        data
    )

    if not isinstance(
        result,
        dict,
    ):
        raise ValueError(
            "NORMALIZATION_RESULT_NOT_OBJECT"
        )

    return normalize_result(
        result,
        native_result_path=str(path),
        native_result_sha256=digest,
    )
