from __future__ import annotations

import datetime
import json
import os
import uuid
from pathlib import Path

from merit.adapters.external import (
    run_external_backend,
)
from merit.adapters.registry import (
    SPECS,
    describe_backend,
    resolve_systems,
)
from merit.models import (
    MeritRunResult,
    RunMode,
    RunRequest,
)
from merit.community.engine import run_community
from merit.tools.mesh_bridge import (
    MeshBridge,
)


def runtime_root() -> Path:
    pscratch = os.environ.get(
        "PSCRATCH"
    )

    if not pscratch:
        raise RuntimeError(
            "PSCRATCH_IS_NOT_SET"
        )

    return (
        Path(pscratch)
        / "merit"
    )


def new_run_id() -> str:
    timestamp = (
        datetime.datetime.now(
            datetime.timezone.utc
        )
        .strftime(
            "%Y%m%dT%H%M%SZ"
        )
    )

    suffix = (
        uuid.uuid4()
        .hex[:8]
    )

    return (
        f"merit-{timestamp}-{suffix}"
    )


from merit.tools.science_route_review import route_science_goal

def build_request(
    goal: str,
    systems: str,
    mode: str,
    constraints: list[str] | None,
    cutoff_year: int | None,
    use_mesh: bool,
) -> RunRequest:

    parsed_mode = RunMode(
        mode
    )

    community_requested = (
        systems.strip().lower()
        == "community"
    )

    selected = resolve_systems(
        systems
    )

    if (
        parsed_mode
        == RunMode.baseline
        and use_mesh
    ):
        raise ValueError(
            "BASELINE_MODE_CANNOT_USE_MESH"
        )

    return RunRequest(
        run_id=new_run_id(),
        goal=goal.strip(),
        systems=selected,
        mode=parsed_mode,
        constraints=(
            constraints
            or []
        ),
        cutoff_year=cutoff_year,
        use_mesh=use_mesh,
        community=community_requested,
    )


def execute(
    request: RunRequest,
    dry_run: bool = False,
) -> dict:

    root = runtime_root()

    run_dir = (
        root
        / "runs"
        / request.run_id
    )

    if run_dir.exists():
        raise RuntimeError(
            f"RUN_ALREADY_EXISTS={run_dir}"
        )

    run_dir.mkdir(
        parents=True
    )

    request_file = (
        run_dir
        / "request.json"
    )

    request_file.write_text(
        json.dumps(
            request.model_dump(
                mode="json"
            ),
            indent=2,
        )
        + "\n"
    )

    mesh_result = None

    if request.use_mesh:
        bridge = MeshBridge()

        mesh_result = (
            route_science_goal(bridge, 
                request.goal,
                year=request.cutoff_year,
            )
        )

        (
            run_dir
            / "mesh_route.json"
        ).write_text(
            json.dumps(
                mesh_result,
                indent=2,
            )
            + "\n"
        )

        evidence_pack = (
            "MESH GROUNDING CONTEXT\n"
            "Source: local MESH LiteratureService using "
            "OpenAlex-derived topic/community routing.\n"
            "Interpretation: supplied scientific routing context; "
            "this is not a claim of exhaustive full-text literature search.\n\n"
            + json.dumps(
                mesh_result.get(
                    "evidence_context",
                    mesh_result,
                ),
                indent=2,
            )
        )

        request.metadata[
            "evidence_pack"
        ] = evidence_pack

        request.metadata[
            "grounding_source"
        ] = "mesh"

        request.metadata[
            "grounding_kind"
        ] = "openalex_topic_community_route"

        # request.json was initially written before MESH ran.
        # Rewrite it now so every backend receives the same
        # grounded request.
        request_file.write_text(
            json.dumps(
                request.model_dump(
                    mode="json"
                ),
                indent=2,
            )
            + "\n"
        )

    plan = []

    for system in request.systems:
        info = describe_backend(
            system
        )

        plan.append(
            info
        )

    (
        run_dir
        / "launch_plan.json"
    ).write_text(
        json.dumps(
            plan,
            indent=2,
        )
        + "\n"
    )

    if dry_run:
        result = {
            "request":
                request.model_dump(
                    mode="json"
                ),

            "run_dir":
                str(run_dir),

            "dry_run":
                True,

            "mesh":
                mesh_result,

            "launch_plan":
                plan,
        }

        (
            run_dir
            / "DRY_RUN_SUCCESS"
        ).touch()

        (
            run_dir
            / "run_result.json"
        ).write_text(
            json.dumps(
                result,
                indent=2,
            )
            + "\n"
        )

        return result

    backend_results = []

    for system in request.systems:

        result = (
            run_external_backend(
                system=system,
                request_file=request_file,
                output_dir=(
                    run_dir
                    / "systems"
                    / system
                ),
            )
        )

        backend_results.append(
            result
        )

    backend_failures = []

    for result in backend_results:
        output_dir = Path(
            result.output_dir
        )

        result_path = (
            Path(result.result_file)
            if result.result_file
            else None
        )

        reasons = []

        if result.status != "completed":
            reasons.append(
                f"status={result.status}"
            )

        if result.return_code != 0:
            reasons.append(
                f"return_code={result.return_code}"
            )

        if (
            result_path is None
            or not result_path.is_file()
        ):
            reasons.append(
                "missing_result_json"
            )

        if not (
            output_dir
            / "SUCCESS"
        ).is_file():
            reasons.append(
                "missing_system_SUCCESS"
            )

        if reasons:
            backend_failures.append(
                {
                    "system": result.system,
                    "reasons": reasons,
                }
            )

    community_result = None
    community_failure = None

    if (
        request.community
        and not backend_failures
    ):
        try:
            community_result = run_community(
                run_dir=run_dir,
                request=request,
                backend_results=backend_results,
            )
        except Exception as exc:
            community_failure = (
                f"{type(exc).__name__}: {exc}"
            )

            community_dir = (
                run_dir
                / "community"
            )

            community_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            (
                community_dir
                / "FAILED"
            ).write_text(
                community_failure
                + "\n"
            )

    run_status = (
        "completed"
        if (
            not backend_failures
            and community_failure is None
        )
        else "failed"
    )

    run_failures = list(
        backend_failures
    )

    if community_failure is not None:
        run_failures.append(
            {
                "system": "community",
                "reasons": [
                    community_failure
                ],
            }
        )

    final = MeritRunResult(
        status=run_status,
        request=request,
        run_dir=str(
            run_dir
        ),
        mesh=mesh_result,
        backends=backend_results,
        community=community_result,
        community_failure=community_failure,
        backend_failures=backend_failures,
    )

    payload = final.model_dump(
        mode="json"
    )

    (
        run_dir
        / "run_result.json"
    ).write_text(
        json.dumps(
            payload,
            indent=2,
        )
        + "\n"
    )

    if run_status == "completed":
        (
            run_dir
            / "SUCCESS"
        ).touch()
    else:
        (
            run_dir
            / "FAILED"
        ).write_text(
            json.dumps(
                run_failures,
                indent=2,
            )
            + "\n"
        )

    return payload
