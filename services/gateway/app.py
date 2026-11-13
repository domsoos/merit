from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    status,
)

from fastapi.staticfiles import StaticFiles

from fastapi.middleware.cors import (
    CORSMiddleware,
)

from fastapi.responses import (
    JSONResponse,
)

from merit.telemetry import (
    atomic_write_json,
)

from services.review_portal.routes import make_review_router

from services.gateway.auth import (
    require_user,
)

from services.gateway.models import (
    GatewayRunCreated,
    GatewayRunRequest,
)

from services.gateway.run_store import (
    ResultNotReadyError,
    RunNotFoundError,
    default_run_root,
    get_events,
    get_result,
    get_status,
)

from services.gateway.sfapi import (
    SfapiClient,
)

from services.gateway.submission import (
    reconcile_submission,
    submit_run,
)


def cors_origins() -> list[str]:
    raw = str(
        os.environ.get(
            "MERIT_CORS_ORIGINS",
            "https://domsoos.github.io",
        )
    )

    return [
        item.strip()
        for item in raw.split(",")
        if item.strip()
    ]


def default_sfapi_factory() -> SfapiClient:
    return SfapiClient.from_env()


def create_app(
    *,
    sfapi_factory: Callable[
        [],
        SfapiClient,
    ] = default_sfapi_factory,
) -> FastAPI:
    app = FastAPI(
        title="MERIT Science Gateway",
        version="0.1.0",
        description=(
            "Gateway for literature-grounded "
            "MERIT scientific runs on NERSC."
        ),
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins(),
        allow_credentials=False,
        allow_methods=[
            "GET",
            "POST",
            "OPTIONS",
        ],
        allow_headers=[
            "Authorization",
            "Content-Type",
        ],
    )

    @app.get(
        "/api/health",
    )
    def health():
        root = default_run_root()

        return {
            "status": "ok",
            "service":
                "merit-gateway",
            "run_root":
                str(root),
            "run_root_exists":
                root.is_dir(),
        }

    @app.post(
        "/api/runs",
        response_model=GatewayRunCreated,
        status_code=status.HTTP_202_ACCEPTED,
    )
    def create_run(
        request: GatewayRunRequest,
        user: str = Depends(
            require_user
        ),
    ):
        try:
            client = (
                sfapi_factory()
            )

            submitted = submit_run(
                request,
                client,
            )

        except Exception as exc:
            raise HTTPException(
                status_code=(
                    status.HTTP_502_BAD_GATEWAY
                ),
                detail=str(exc),
            ) from exc

        run_id = str(
            submitted["run_id"]
        )

        root = default_run_root()

        metadata_path = (
            root
            / run_id
            / "gateway-metadata.json"
        )

        atomic_write_json(
            metadata_path,
            {
                "run_id":
                    run_id,
                "submitted_by":
                    user,
                "pipeline":
                    request.pipeline,
                "evidence_target":
                    request.evidence_target,
                "literature_mix":
                    request.literature_mix,
            },
        )

        return GatewayRunCreated(
            run_id=run_id,
            status="submitting",
            status_url=(
                f"/api/runs/{run_id}"
            ),
            result_url=(
                f"/api/runs/"
                f"{run_id}/result"
            ),
        )

    @app.get(
        "/api/runs/{run_id}",
    )
    def run_status(
        run_id: str,
        user: str = Depends(
            require_user
        ),
    ):
        del user

        try:
            current = get_status(
                run_id
            )

        except RunNotFoundError as exc:
            raise HTTPException(
                status_code=404,
                detail="Run not found",
            ) from exc

        stage = str(
            current.get("stage")
            or ""
        )

        state = str(
            current.get("state")
            or ""
        )

        # During the asynchronous SFAPI handoff,
        # opportunistically reconcile task_id -> job_id.
        if (
            state == "submitting"
            and stage
            == "sfapi_submission"
        ):
            try:
                current = (
                    reconcile_submission(
                        run_id,
                        sfapi_factory(),
                    )
                )
            except Exception:
                # Status reads remain available even if
                # NERSC has a transient API failure.
                current = get_status(
                    run_id
                )

        return current

    @app.get(
        "/api/runs/{run_id}/result",
    )
    def run_result(
        run_id: str,
        user: str = Depends(
            require_user
        ),
    ):
        del user

        try:
            return get_result(
                run_id
            )

        except RunNotFoundError as exc:
            raise HTTPException(
                status_code=404,
                detail="Run not found",
            ) from exc

        except ResultNotReadyError:
            current = get_status(
                run_id
            )

            return JSONResponse(
                status_code=(
                    status.HTTP_202_ACCEPTED
                ),
                content={
                    "run_id":
                        run_id,
                    "status":
                        "not_ready",
                    "run":
                        current,
                },
            )

    @app.get(
        "/api/runs/{run_id}/events",
    )
    def run_events(
        run_id: str,
        limit: int = 100,
        user: str = Depends(
            require_user
        ),
    ):
        del user

        try:
            events = get_events(
                run_id,
                limit=limit,
            )

        except RunNotFoundError as exc:
            raise HTTPException(
                status_code=404,
                detail="Run not found",
            ) from exc

        return {
            "run_id":
                run_id,
            "events":
                events,
        }

    app.include_router(make_review_router())
    from services.gateway.workspace_router_v1 import make_workspace_router
    app.include_router(make_workspace_router(require_user, sfapi_factory=sfapi_factory))

    site_dir = Path(__file__).resolve().parent / "site"
    if (site_dir / "index.html").is_file():
        app.mount(
            "/",
            StaticFiles(directory=str(site_dir), html=True),
            name="merit_website",
        )


    return app


app = create_app()
