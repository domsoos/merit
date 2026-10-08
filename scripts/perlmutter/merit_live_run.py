#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import os
import traceback
from pathlib import Path
from typing import Any

from merit.telemetry import (
    write_json_artifact,
    append_event,
    atomic_write_json,
    fail_status,
    update_status,
)


RESULT_SCHEMA = "merit-live-result-v1"
REQUEST_SCHEMA = "merit-live-request-v1"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--request",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--run-dir",
        type=Path,
        required=True,
    )

    return parser.parse_args()


def bounded_int(
    value: Any,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    if value is None:
        return default

    parsed = int(value)

    if parsed < minimum or parsed > maximum:
        raise ValueError(
            f"INTEGER_OUT_OF_RANGE={parsed};"
            f" expected {minimum}..{maximum}"
        )

    return parsed


def bounded_float(
    value: Any,
    *,
    default: float,
    minimum: float,
    maximum: float,
) -> float:
    if value is None:
        return default

    parsed = float(value)

    if parsed < minimum or parsed > maximum:
        raise ValueError(
            f"FLOAT_OUT_OF_RANGE={parsed};"
            f" expected {minimum}..{maximum}"
        )

    return parsed


def load_request(path: Path) -> dict[str, Any]:
    value = json.loads(
        path.read_text(encoding="utf-8")
    )

    if not isinstance(value, dict):
        raise ValueError(
            "LIVE_REQUEST_MUST_BE_JSON_OBJECT"
        )

    return value


def request_claim(
    request: dict[str, Any],
) -> str:
    # Support both the new schema and the existing gateway's
    # historical "query" naming.
    for key in (
        "claim",
        "prompt",
        "query",
        "goal",
    ):
        value = str(
            request.get(key)
            or ""
        ).strip()

        if value:
            return value

    raise ValueError(
        "LIVE_REQUEST_HAS_NO_SCIENTIFIC_CLAIM"
    )


def current_stage(
    run_dir: Path,
) -> str:
    path = run_dir / "status.json"

    if not path.is_file():
        return "live_grounding"

    try:
        obj = json.loads(
            path.read_text(
                encoding="utf-8"
            )
        )
    except Exception:
        return "live_grounding"

    return str(
        obj.get("stage")
        or "live_grounding"
    )


def main() -> int:
    args = parse_args()

    request_path = args.request.resolve()
    run_dir = args.run_dir.resolve()

    run_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    run_id = str(
        os.environ.get(
            "MERIT_RUN_ID"
        )
        or run_dir.name
    )

    try:
        request = load_request(
            request_path
        )

        pipeline = str(
            request.get("pipeline")
            or "literature"
        ).strip().lower()

        if pipeline not in {
            "literature",
            "grounded",
            "literature_grounding",
        }:
            raise ValueError(
                f"UNSUPPORTED_PIPELINE={pipeline}"
            )

        claim = request_claim(
            request
        )

        catalog_limit = bounded_int(
            request.get(
                "catalog_limit"
            ),
            default=300,
            minimum=1,
            maximum=1000,
        )

        qwen_limit = bounded_int(
            request.get(
                "qwen_limit"
            ),
            default=60,
            minimum=1,
            maximum=200,
        )

        review_top_k = bounded_int(
            request.get(
                "review_top_k"
            ),
            default=30,
            minimum=1,
            maximum=qwen_limit,
        )

        review_batch_size = bounded_int(
            request.get(
                "review_batch_size"
            ),
            default=2,
            minimum=1,
            maximum=20,
        )

        min_confidence = bounded_float(
            request.get(
                "min_confidence"
            ),
            default=0.55,
            minimum=0.0,
            maximum=1.0,
        )

        target_accepted_raw = request.get(
            "target_accepted"
        )

        target_accepted = (
            None
            if target_accepted_raw is None
            else bounded_int(
                target_accepted_raw,
                default=20,
                minimum=1,
                maximum=100,
            )
        )

        max_reviewed_raw = request.get(
            "max_reviewed"
        )

        max_reviewed = (
            None
            if max_reviewed_raw is None
            else bounded_int(
                max_reviewed_raw,
                default=80,
                minimum=1,
                maximum=200,
            )
        )

        recent_fraction_raw = request.get(
            "recent_fraction"
        )

        recent_fraction = (
            None
            if recent_fraction_raw is None
            else bounded_float(
                recent_fraction_raw,
                default=0.80,
                minimum=0.0,
                maximum=1.0,
            )
        )

        recent_since = str(
            request.get(
                "recent_since"
            )
            or ""
        ).strip() or None

        recent_until = str(
            request.get(
                "recent_until"
            )
            or ""
        ).strip() or None

        if (
            target_accepted is not None
            and max_reviewed is not None
            and max_reviewed
            < target_accepted
        ):
            raise ValueError(
                "MAX_REVIEWED_MUST_BE_GTE_TARGET_ACCEPTED"
            )

        normalized_request = {
            "schema": REQUEST_SCHEMA,
            "run_id": run_id,
            "pipeline": "literature",
            "claim": claim,
            "catalog_limit":
                catalog_limit,
            "qwen_limit":
                qwen_limit,
            "review_top_k":
                review_top_k,
            "review_batch_size":
                review_batch_size,
            "min_confidence":
                min_confidence,
            "target_accepted":
                target_accepted,
            "max_reviewed":
                max_reviewed,
            "recent_fraction":
                recent_fraction,
            "recent_since":
                recent_since,
            "recent_until":
                recent_until,
        }

        atomic_write_json(
            run_dir
            / "request.normalized.json",
            normalized_request,
        )

        append_event(
            run_dir,
            event="request_validated",
            stage="bootstrapping",
            message=(
                "Live request validated"
            ),
            data={
                "catalog_limit":
                    catalog_limit,
                "qwen_limit":
                    qwen_limit,
                "review_top_k":
                    review_top_k,
                "min_confidence":
                    min_confidence,
            },
        )

        # Import only after the Slurm wrapper has
        # established the complete MESH PYTHONPATH.
        from merit.tools.live_grounding import (
            generate_live_grounding,
        )

        ground = generate_live_grounding(
            claim,
            run_dir=run_dir,
            catalog_limit=catalog_limit,
            qwen_limit=qwen_limit,
            review_top_k=review_top_k,
            review_batch_size=(
                review_batch_size
            ),
            min_confidence=(
                min_confidence
            ),
            target_accepted=target_accepted,
            max_reviewed=max_reviewed,
            recent_fraction=recent_fraction,
            recent_since=recent_since,
            recent_until=recent_until,
        )

        scientific_status = str(
            ground.get("status")
            or "unknown"
        )

        result = {
            "schema":
                RESULT_SCHEMA,

            # Process execution completed.
            "status":
                "complete",

            # Scientific sufficiency remains
            # explicitly separate.
            "scientific_status":
                scientific_status,

            "run_id":
                run_id,

            "claim":
                claim,

            "retrieved_paper_count":
                int(
                    ground.get(
                        "retrieved_paper_count"
                    )
                    or 0
                ),

            "semantic_candidate_count":
                int(
                    ground.get(
                        "semantic_candidate_count"
                    )
                    or 0
                ),

            "reviewed_paper_count":
                int(
                    ground.get(
                        "reviewed_paper_count"
                    )
                    or 0
                ),

            "accepted_paper_count":
                int(
                    ground.get(
                        "accepted_paper_count"
                    )
                    or 0
                ),

            "papers":
                list(
                    ground.get("papers")
                    or []
                ),

            "evidence_pack":
                ground.get(
                    "evidence_pack"
                )
                or {},

            "retrieval_summary": {
                "query_plan":
                    ground.get(
                        "query_plan"
                    )
                    or {},

                "route_review":
                    ground.get(
                        "route_review"
                    )
                    or {},

                "selected_topic_ids":
                    ground.get(
                        "selected_topic_ids"
                    )
                    or [],

                "min_confidence":
                    ground.get(
                        "min_confidence"
                    ),

                "review":
                    ground.get(
                        "review"
                    )
                    or {},
            },

            "provenance": {
                **(
                    ground.get(
                        "provenance"
                    )
                    or {}
                ),

                "merit_code_commit":
                    os.environ.get(
                        "MERIT_CODE_COMMIT"
                    ),

                "slurm_job_id":
                    os.environ.get(
                        "SLURM_JOB_ID"
                    ),

                "slurm_node":
                    os.environ.get(
                        "SLURMD_NODENAME"
                    ),

                "grounding_artifact":
                    str(
                        run_dir
                        / "paper_grounding_result.json"
                    ),
            },
        }

        result.update({
            "target_accepted":
                ground.get(
                    "target_accepted"
                ),
            "target_reached":
                ground.get(
                    "target_reached"
                ),
            "review_budget":
                ground.get(
                    "review_budget"
                ),
            "review_stop_reason":
                ground.get(
                    "review_stop_reason"
                ),
            "review_selection":
                ground.get(
                    "review_selection"
                ),
        })

        write_json_artifact(
            run_dir,
            "result.json",
            result,
        )

        append_event(
            run_dir,
            event="result_written",
            stage="complete",
            message=(
                "Website-compatible "
                "result.json written"
            ),
            data={
                "scientific_status":
                    scientific_status,
                "accepted":
                    result[
                        "accepted_paper_count"
                    ],
            },
        )

        update_status(
            run_dir,
            run_id=run_id,
            state="completed",
            stage="complete",
            message=(
                "Live MERIT literature "
                "grounding completed"
            ),
            progress={
                "retrieved":
                    result[
                        "retrieved_paper_count"
                    ],

                "reranked":
                    result[
                        "semantic_candidate_count"
                    ],

                "reviewed":
                    result[
                        "reviewed_paper_count"
                    ],

                "review_target":
                    result[
                        "reviewed_paper_count"
                    ],

                "accepted":
                    result[
                        "accepted_paper_count"
                    ],
            },
            extra={
                "scientific_status":
                    scientific_status,
                "result_file":
                    str(
                        run_dir
                        / "result.json"
                    ),
            },
        )

        print(
            "MERIT_LIVE_RUN=PASS",
            flush=True,
        )

        print(
            "SCIENTIFIC_STATUS="
            + scientific_status,
            flush=True,
        )

        print(
            "RESULT_FILE="
            + str(
                run_dir
                / "result.json"
            ),
            flush=True,
        )

        return 0

    except Exception as exc:
        error_text = (
            f"{type(exc).__name__}: "
            f"{exc}"
        )

        failure = {
            "schema":
                "merit-live-error-v1",
            "run_id":
                run_id,
            "error":
                error_text,
            "traceback":
                traceback.format_exc(),
        }

        write_json_artifact(
            run_dir,
            "error.json",
            failure,
        )

        fail_status(
            run_dir,
            run_id=run_id,
            stage=current_stage(
                run_dir
            ),
            error=error_text,
        )

        print(
            "MERIT_LIVE_RUN=FAIL",
            flush=True,
        )

        print(
            error_text,
            flush=True,
        )

        return 1


if __name__ == "__main__":
    raise SystemExit(main())
