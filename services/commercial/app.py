"""Single-process local MERIT website. No SFAPI, deployment overlays or review DB."""

import fcntl
import os
import re
import secrets
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated, Literal

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, StringConstraints
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from merit.community.protocols.contracts import (
    DESCRIPTIONS,
    PROTOCOL_VERSION,
    fingerprint,
)
from merit.research.execution import (
    execute_session_community,
    validate_restored_revision,
)
from services.gateway.live.live_store import (
    Exchange,
    directory,
    lock,
    private,
    read,
    write,
)

from . import access, evidence, native
from .provider import Failure, Gemini

STATIC = Path(__file__).parent
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
QUESTION_LIMIT = 12_000
TurnText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)
]


class Start(BaseModel):
    request_id: Identifier
    question: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=3, max_length=QUESTION_LIMIT
        ),
    ]
    pilot: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)
        ]
        | None
    ) = None
    focus: Literal["materials", "algorithms"] = "materials"
    search: str = Field(default="", max_length=200)
    protocol: str = Field(pattern=r"^C[0-4]$")


class Turn(BaseModel):
    request_id: Identifier
    text: TurnText


def investigate(ex, g, previous=None):
    manifest = ex.read("manifest")

    def progress(**fields):
        science = ex.read("science")
        ex.write("science", dict(science, **fields))

    try:
        if previous is not None:
            pack = ex.read("evidence")
            if fingerprint(pack) != ex.read("science")["evidence_sha256"]:
                raise Failure("EVIDENCE_CHANGED")
        else:
            progress(state="RETRIEVING")
            pilot = manifest.get("pilot")
            target = pilot or manifest["question"]
            corpus = evidence.retrieve(target, manifest["search"])
            ex.write("retrieval", corpus)
            progress(state="REVIEWING_EVIDENCE", candidates=corpus["candidates"])
            pack = evidence.review(
                g,
                target,
                corpus,
                algorithms=manifest.get("focus") == "algorithms",
                brief=manifest["question"] if pilot else None,
            )
            ex.write("evidence", pack)
            progress(
                evidence_sha256=fingerprint(pack),
                review_policy=pack.get("review_policy", "general-hypothesis-v1"),
                papers=pack["papers"],
                gaps=pack["gaps"],
                verdict=pack["verdict"],
                reranker=pack["reranker"],
                retrieved_at=pack["retrieved_at"],
            )
            if pack["verdict"] != "ADEQUATE":
                progress(state="NEEDS_EVIDENCE")
                return
        progress(state="GENERATING")
        initial = native.generate(ex.folder, g, pack, progress, previous=previous)
        if fingerprint(ex.read("evidence")) != fingerprint(pack):
            raise Failure("EVIDENCE_CHANGED")
        progress(state="COMMUNITY", hypotheses=initial)
        output = ex.folder / "community"
        session = SimpleNamespace(
            exchange=ex,
            scratch=ex.folder,
            level=manifest["protocol"],
            pack=pack,
            pack_text=(ex.folder / "evidence.json").read_text(),
            pack_sha=ex.read("science")["evidence_sha256"],
            hypotheses=[
                {"alias": alias, "text": h["hypothesis"]}
                for alias, h in initial.items()
            ],
            state={"all_four_native_outputs": True, "grounding_executed": True},
        )
        result = execute_session_community(
            session,
            level=manifest["protocol"],
            goal=pack["claim"],
            initial=initial,
            evidence_pack=pack,
            invoke=g.invoke,
            algorithms=manifest.get("focus") == "algorithms",
            output=output,
            model=g.model,
            model_revision=g.info["version"],
            backend=g.backend,
            deadline=g.deadline,
            token_count=g.count,
            context_limit=g.info["inputTokenLimit"],
            progress=lambda **fields: progress(progress=fields),
        )
        stages = [
            {"stage": p.parent.name, "output": read(p)["output"]}
            for p in sorted(output.glob("*/validated.json"))
        ]
        progress(
            state=result["status"],
            scientific_revision_id=session.state.get("scientific_revision_id"),
            stages=stages,
            synthesis=result.get("result"),
            community_executed=result["community_executed"],
            novelty_policy_sha256=result["novelty_policy_sha256"],
            accounting=result["accounting"],
        )
    except Exception as exc:  # noqa: BLE001 - redact details at the worker boundary
        progress(
            state="FAILED",
            error=str(exc) if isinstance(exc, Failure) else "INVESTIGATION_ERROR",
        )


def reply(ex, g):
    turn = ex.next_turn()
    if turn is None:
        return
    try:
        pack = ex.read("evidence")
        science = ex.read("science")
        if fingerprint(pack) != science["evidence_sha256"]:
            raise Failure("EVIDENCE_CHANGED")
        if science["state"] == "COMPLETED":
            revision = validate_restored_revision(
                SimpleNamespace(
                    exchange=ex,
                    state=science,
                    pack=pack,
                    community_result={"result": science["synthesis"]},
                )
            )
            if revision["payload"]["receipt"]["execution_binding"][
                "blinded_hypotheses_sha256"
            ] != fingerprint(science["hypotheses"]):
                raise Failure("PROPOSALS_CHANGED")
        fields = evidence.answer(g, pack, science, ex.read("queue")["turns"], turn)
        ex.finish_turn(turn, state="ANSWERED", **fields)
    except Exception as exc:  # noqa: BLE001 - redact details at the worker boundary
        ex.finish_turn(
            turn,
            state="FAILED",
            error=str(exc) if isinstance(exc, Failure) else "DIALOGUE_ERROR",
        )


def receipt(manifest, science, turns, g):
    keys = (
        "run_id",
        "thread_id",
        "model",
        "backend",
        "protocol",
        "commit",
        "created",
        "protocol_version",
        "model_info",
    )
    out = {k: manifest[k] for k in keys}
    out["focus"] = manifest.get("focus", "materials")
    out["review_scope"] = "pilot" if manifest.get("pilot") else "full_brief"
    for k in (
        "state",
        "error",
        "novelty_policy_sha256",
        "scientific_revision_id",
        "evidence_sha256",
        "verdict",
        "review_policy",
        "native_retries",
        "retrieved_at",
        "reranker",
        "candidates",
        "accounting",
        "community_executed",
    ):
        if k in science:
            out[k] = science[k]
    out.update(
        source_ids=[p["source"] for p in science.get("papers", [])],
        gap_count=len(science.get("gaps", [])),
        stages=[s["stage"] for s in science.get("stages", [])],
        native=science.get("native", {}),
        usage=g.usage(),
        seed_forwarded=False,
        turns=[
            {
                "turn_id": t["request_id"],
                "state": t["state"],
                "sources": [x["work_id"] for x in t.get("evidence_links", [])],
            }
            for t in turns
        ],
    )
    return out


def create(root, model, info, *, backend="live", transport=None, gateway=False):
    root = private(Path(root).resolve())
    prefix = access.PREFIX if gateway else ""
    commit = (
        os.getenv("MERIT_BUILD_COMMIT")
        or subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=native.ROOT, text=True
        ).strip()
    )

    def client(ex):
        m = ex.read("manifest")
        return Gemini(
            ex.folder,
            m["model"],
            m["model_info"],
            backend=m["backend"],
            **({"transport": transport} if transport else {}),
        )

    @asynccontextmanager
    async def lifespan(app):
        with (
            (root / ".server").open("a") as guard,
            ThreadPoolExecutor(max_workers=4) as pool,
        ):
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            app.state.pool = pool
            for path in root.glob("*/manifest.json"):
                ex = Exchange(path.parent / "exchange")
                science = ex.read("science")
                if science["state"] in {
                    "QUEUED",
                    "RETRIEVING",
                    "REVIEWING_EVIDENCE",
                    "GENERATING",
                    "COMMUNITY",
                }:
                    ex.write(
                        "science",
                        dict(
                            science,
                            state="INTERRUPTED",
                            error="Server stopped. Partial results retained.",
                        ),
                    )
                for turn in ex.read("queue")["turns"]:
                    if turn["state"] in {"PENDING", "INFERENCE_STARTED"}:
                        ex.finish_turn(
                            turn, state="FAILED", error="Interrupted. Message retained."
                        )
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    router = APIRouter(prefix=prefix)
    hosts = (
        ["merit-api.lbl.gov"] if gateway else ["127.0.0.1", "localhost", "testserver"]
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)

    @app.get("/healthz")
    def health():
        return {"ready": True}

    @app.middleware("http")
    async def protect(request: Request, call_next):
        path = request.url.path
        if path == "/healthz":
            return await call_next(request)
        if gateway:
            if request.url.hostname != "merit-api.lbl.gov":
                return JSONResponse({"detail": "Invalid host"}, 400)
            if path == prefix:
                from fastapi.responses import RedirectResponse

                return RedirectResponse(prefix + "/")
            if path not in (prefix + "/style.css", prefix + "/app.js"):
                try:
                    identity = await run_in_threadpool(
                        access.resolve, request.headers.get("cookie", "")
                    )
                    if identity is None:
                        if path == prefix + "/" and request.method == "GET":
                            return FileResponse(
                                STATIC / "login.html",
                                headers={
                                    "Cache-Control": "no-store",
                                    "X-Frame-Options": "DENY",
                                },
                            )
                        raise HTTPException(401, "Sign in through MERIT")
                    request.state.user, request.state.csrf = identity
                    if request.method == "POST":
                        access.csrf(request, request.state.csrf)
                except HTTPException as exc:
                    return JSONResponse(
                        {"detail": exc.detail},
                        exc.status_code,
                        headers={"Cache-Control": "no-store"},
                    )
        else:
            token = request.cookies.get("merit_local", "")
            request.state.user = token if re.fullmatch("[0-9a-f]{64}", token) else None
            request.state.csrf = ""
            if request.method == "POST" and (
                request.headers.get("x-merit") != "1"
                or request.headers.get("origin", str(request.base_url).rstrip("/"))
                != str(request.base_url).rstrip("/")
            ):
                return JSONResponse({"detail": "Same-origin requests required"}, 403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    def owner(request):
        name = request.state.user
        if not name:
            raise HTTPException(401, "Sign in required")
        return fingerprint(["workspace" if gateway else "loopback", name])

    def owned(request, rid):
        folder = directory(root, rid)
        if not (folder / "manifest.json").exists() or read(folder / "manifest.json")[
            "owner_id"
        ] != owner(request):
            raise HTTPException(404, "Run not found")
        return Exchange(folder / "exchange")

    def available(m, s):
        return (
            s["state"] in {"COMPLETED", "NEEDS_EVIDENCE"}
            and bool(s.get("papers"))
            and m["model"] == model
            and m["backend"] == backend
            and m["model_info"] == info
        )

    @router.get("/")
    def index(request: Request):
        res = FileResponse(STATIC / "index.html")
        if not gateway and not request.state.user:
            res.set_cookie(
                "merit_local",
                secrets.token_hex(32),
                httponly=True,
                samesite="strict",
                max_age=86400 * 90,
            )
        return res

    @router.get("/app.js")
    def script():
        return FileResponse(STATIC / "app.js")

    @router.get("/style.css")
    def style():
        return FileResponse(STATIC / "style.css")

    @router.get("/config")
    def config(request: Request):
        user = owner(request)
        runs = [
            {
                "id": m["run_id"],
                "question": (m.get("pilot") or m["question"])[:72],
                "created": m["created"],
            }
            for m in map(read, root.glob("*/manifest.json"))
            if m["owner_id"] == user
        ]
        return {
            "model": model,
            "backend": backend,
            "gateway": gateway,
            "csrf": request.state.csrf,
            "levels": DESCRIPTIONS,
            "question": evidence.QUESTION,
            "question_limit": QUESTION_LIMIT,
            "search": evidence.SEARCH,
            "runs": sorted(runs, key=lambda r: -r["created"]),
        }

    def require_idle():
        for path in root.glob("*/science.json"):
            if read(path)["state"] in {
                "QUEUED",
                "RETRIEVING",
                "REVIEWING_EVIDENCE",
                "GENERATING",
                "COMMUNITY",
            }:
                raise HTTPException(409, "An investigation is in progress.")

    def retryable(m, s):
        return (
            s["state"] == "FAILED"
            and s.get("error") == "NATIVE_GENERATION_INCOMPLETE"
            and s.get("verdict") == "ADEQUATE"
            and set(s.get("native", {})) == set(native.RUNNERS)
            and any(not r["validated"] for r in s["native"].values())
            and m["model"] == model
            and m["model_info"] == info
            and m["backend"] == backend
            and m["protocol_version"] == PROTOCOL_VERSION
        )

    @router.post("/runs/{rid}/retry-native", status_code=202)
    def retry_native(rid: Identifier, request: Request):
        with lock(root):
            ex = owned(request, rid)
            m, s = ex.read("manifest"), ex.read("science")
            if not retryable(m, s):
                raise HTTPException(409, "Native retry unavailable")
            require_idle()
            previous = s["native"]
            try:
                pack = ex.read("evidence")
                if fingerprint(pack) != s["evidence_sha256"]:
                    raise Failure("EVIDENCE_CHANGED")
                native.verify_partial(ex.folder, pack, previous, model)
                g = client(ex)
                if not g.calls:
                    raise Failure("MISSING_USAGE")
            except Exception:  # noqa: BLE001 - redact private artifact details
                raise HTTPException(409, "Saved run could not be verified") from None
            s.setdefault("native_retries", []).append(
                {
                    "commit": commit,
                    "started": time.time(),
                    "prior_failures": {
                        k: v for k, v in previous.items() if not v["validated"]
                    },
                }
            )
            s["native"] = {k: v for k, v in previous.items() if v["validated"]}
            s.pop("error")
            s["state"] = "QUEUED"
            ex.write("science", s)
            app.state.pool.submit(investigate, ex, g, previous)
        return {"run_id": rid}

    @router.post("/runs", status_code=202)
    def start(data: Start, request: Request):
        user = owner(request)
        # Preserve the original request hash for default-focus retries across upgrades.
        payload = data.model_dump(exclude_none=True)
        if data.focus == "materials":
            payload.pop("focus")
        request_sha = fingerprint(payload)
        rid = fingerprint([user, data.request_id])[:32]
        folder = directory(root, rid)
        with lock(root):
            if folder.exists():
                m = owned(request, rid).read("manifest")
                if m["request_sha256"] != request_sha:
                    raise HTTPException(409, "Request ID reused")
                return {"run_id": rid}
            require_idle()
            private(folder)
            ex = Exchange(private(folder / "exchange"))
            target = data.pilot or data.question
            query = (
                data.search.strip()
                or " ".join(evidence.tokens(target)[:7])[:200]
                or target[:100]
            )
            ex.write("science", {"state": "QUEUED"})
            write(folder / "queue.json", {"turns": []})
            write(
                folder / "manifest.json",
                {
                    "owner_id": user,
                    "run_id": rid,
                    "thread_id": secrets.token_hex(16),
                    "question": data.question,
                    "pilot": data.pilot,
                    "focus": data.focus,
                    "search": query,
                    "protocol": data.protocol,
                    "protocol_version": PROTOCOL_VERSION,
                    "request_sha256": request_sha,
                    "model": model,
                    "model_info": info,
                    "backend": backend,
                    "commit": commit,
                    "created": time.time(),
                },
            )
            app.state.pool.submit(investigate, ex, client(ex))
        return {"run_id": rid}

    @router.get("/runs/{rid}")
    def status(rid: Identifier, request: Request):
        ex = owned(request, rid)
        m, s = ex.read("manifest"), ex.read("science")
        turns = ex.transcript(owner(request))
        return {
            "run_id": rid,
            "thread_id": m["thread_id"],
            "question": m["question"],
            "pilot": m.get("pilot"),
            "search": m["search"],
            "protocol": m["protocol"],
            "science": s,
            "turns": turns,
            "can_chat": available(m, s),
            "can_retry_native": retryable(m, s),
            "receipt": receipt(m, s, turns, client(ex)),
        }

    @router.post("/runs/{rid}/turns", status_code=202)
    def send(rid: Identifier, data: Turn, request: Request):
        ex = owned(request, rid)
        if not available(ex.read("manifest"), ex.read("science")):
            raise HTTPException(409, "Dialogue unavailable")
        try:
            turn = ex.enqueue(owner(request), data.request_id, data.text)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        if turn["state"] == "PENDING":
            app.state.pool.submit(reply, ex, client(ex))
        return turn

    app.include_router(router)
    return app
