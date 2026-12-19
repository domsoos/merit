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
    canonical,
    fingerprint,
)
from merit.community.protocols.contracts import stages as schedule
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

from . import access, evidence, native, pricing
from .provider import Failure, Gemini, check_model

STATIC = Path(__file__).parent
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
QUESTION_LIMIT = 12_000
TurnText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)
]


class Start(BaseModel):
    model: str | None = Field(default=None, min_length=1, max_length=128)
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
    parent_run: Identifier | None = None
    feedback: TurnText | None = None
    source_turn: Identifier | None = None


class ConfirmedStart(Start):
    confirmation: Identifier | None = None


class Retry(BaseModel):
    confirmation: str | None = None


class Turn(BaseModel):
    mode: Literal["discuss", "develop", "challenge"] = "discuss"
    request_id: Identifier
    text: TurnText


def investigate(ex, g, previous=None, *, preflight=None, resume=False):
    manifest = ex.read("manifest")
    context = manifest.get("round_context")

    def progress(**fields):
        science = ex.read("science")
        ex.write("science", dict(science, **fields))

    try:
        if resume or previous is not None:
            pack = ex.read("evidence")
            if fingerprint(pack) != ex.read("science")["evidence_sha256"]:
                raise Failure("EVIDENCE_CHANGED")
        else:
            if preflight:
                progress(state="CHECKING_MODEL")
                preflight(g)
            if context:
                pack = ex.read("evidence")
                if fingerprint(pack) != context["evidence_sha256"]:
                    raise Failure("EVIDENCE_CHANGED")
                progress(
                    candidates=pack["candidates"], revision_feedback=context["feedback"]
                )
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
        if resume:
            initial = ex.read("science")["hypotheses"]
        else:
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
            feedback=[context] if context else (),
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


def verified_context(ex):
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
    return pack, science


def reply(ex, g):
    turn = ex.next_turn()
    if turn is None:
        return
    try:
        pack, science = verified_context(ex)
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
    if context := manifest.get("round_context"):
        out.update(
            {k: context[k] for k in ("parent_run", "parent_revision", "source_turn")}
        )
        out["revision_context_sha256"] = fingerprint(context)
    if "forecast" in manifest:
        out["forecast"] = manifest["forecast"]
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
        "community_resumes",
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
        budget=g.budget(),
        cost=pricing.estimate(g.model, g.calls) if g.backend == "live" else None,
        seed_forwarded=False,
        turns=[
            {
                "turn_id": t["request_id"],
                "mode": t.get("mode", "discuss"),
                "state": t["state"],
                "sources": [x["work_id"] for x in t.get("evidence_links", [])],
            }
            for t in turns
        ],
    )
    return out


def create(
    root, model, info, *, backend="live", transport=None, gateway=False, models=None
):
    root = private(Path(root).resolve())
    prefix = access.PREFIX if gateway else ""
    commit = (
        os.getenv("MERIT_BUILD_COMMIT")
        or subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=native.ROOT, text=True
        ).strip()
    )

    catalog = {**(models or {}), model: info}
    verified = {model}
    unavailable = set()

    def preflight(g):
        try:
            check_model(g)
        except Failure as exc:
            if str(exc) in {
                "GEMINI_HTTP_403",
                "GEMINI_HTTP_404",
                "PROVIDER_MODEL_MISMATCH",
            }:
                unavailable.add(g.model)
            raise
        verified.add(g.model)

    def matches(m):
        return (
            m["backend"] == backend
            and m["model"] in catalog
            and catalog[m["model"]] == m["model_info"]
            and m["model"] not in unavailable
        )

    def client(ex):
        m = ex.read("manifest")
        g = Gemini(
            ex.folder,
            m["model"],
            m["model_info"],
            backend=m["backend"],
            **({"transport": transport} if transport else {}),
        )

        s = ex.read("science")
        g.token_limit = s.get("token_limit", 650000)
        g.request_limit = s.get("request_limit", 100)
        return g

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
                    "CHECKING_MODEL",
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
            and matches(m)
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
                "question": ("Revision · " if m.get("round_context") else "")
                + (m.get("pilot") or m["question"])[:72],
                "created": m["created"],
                "model": m["model"],
            }
            for m in map(read, root.glob("*/manifest.json"))
            if m["owner_id"] == user
        ]
        return {
            "model": model,
            "models": [
                {
                    "id": name,
                    "verified": name in verified,
                    "rates": pricing.rates(name),
                    "long_rates": pricing.rates(name, prompt=200_001),
                }
                for name in sorted(catalog, key=lambda k: (k != model, k))
                if name not in unavailable
            ],
            "backend": backend,
            "gateway": gateway,
            "csrf": request.state.csrf,
            "levels": DESCRIPTIONS,
            "question": evidence.QUESTION,
            "question_limit": QUESTION_LIMIT,
            "search": evidence.SEARCH,
            "runs": sorted(runs, key=lambda r: -r["created"]),
        }

    def samples(user, selected, protocol, revision):
        history = sorted(
            (
                m
                for m in map(read, root.glob("*/manifest.json"))
                if m["owner_id"] == user
                and m["model"] == selected
                and bool(m.get("round_context")) == revision
                and m["protocol"] == protocol
                and m["protocol_version"] == PROTOCOL_VERSION
                and matches(m)
            ),
            key=lambda m: m["created"],
            reverse=True,
        )
        result = []
        for m in history[:30]:
            folder = directory(root, m["run_id"])
            if (
                read(folder / "science.json")["state"] != "COMPLETED"
                or not (folder / "usage.json").is_file()
            ):
                continue
            rows = [
                r
                for r in read(folder / "usage.json")
                if r["stage"] not in {"dialogue", "probe"}
            ]
            outputs = [pricing.output_tokens(r) for r in rows]
            if rows and None not in outputs:
                result.append(
                    (
                        sum(r["prompt_tokens"] for r in rows),
                        sum(outputs),
                        m["forecast"]["brief_tokens"]
                        if revision
                        else pricing.text_tokens(m["question"], m.get("pilot")),
                    )
                )
            if len(result) == 10:
                break
        return result

    def selection(data):
        selected = data.model or model
        if selected not in catalog or selected in unavailable:
            raise HTTPException(
                422, "Model unavailable. Reload to see available models."
            )
        return selected

    def request_hash(data):
        # Default values retain the original request hash across upgrades.
        payload = data.model_dump(exclude_none=True, exclude={"confirmation"})
        if data.focus == "materials":
            payload.pop("focus")
        return fingerprint(payload)

    def prepare_round(request, data, selected):
        if not data.parent_run:
            if data.feedback or data.source_turn:
                raise HTTPException(422, "Feedback needs a parent investigation.")
            return None, None
        ex = owned(request, data.parent_run)
        m = ex.read("manifest")
        if (
            not data.feedback
            or data.protocol != "C3"
            or selected != m["model"]
            or data.focus != m.get("focus", "materials")
            or data.question != m["question"]
            or data.pilot != m.get("pilot")
            or data.search != m["search"]
        ):
            raise HTTPException(
                422,
                "Use the original model, scope and search with C3 and new feedback.",
            )
        if ex.read("science")["state"] != "COMPLETED" or not matches(m):
            raise HTTPException(
                409,
                "Reconvene requires a completed investigation with an available model.",
            )
        try:
            pack, science = verified_context(ex)
        except Exception:  # noqa: BLE001 - do not expose private run details
            raise HTTPException(
                409, "The original investigation could not be verified."
            ) from None
        dialogue = None
        if data.source_turn:
            turn = next(
                (
                    t
                    for t in ex.read("queue")["turns"]
                    if t["request_id"] == data.source_turn and t["state"] == "ANSWERED"
                ),
                None,
            )
            if not turn:
                raise HTTPException(
                    422, "Choose a completed reply from this investigation."
                )
            dialogue = {
                k: turn[k] for k in ("mode", "text", "answer", "check") if k in turn
            }
        context = {
            "parent_run": data.parent_run,
            "parent_revision": science["scientific_revision_id"],
            "evidence_sha256": science["evidence_sha256"],
            "source_turn": data.source_turn,
            "selected_dialogue": dialogue,
            "previous_synthesis": science["synthesis"],
            "feedback": data.feedback,
        }
        try:
            native.check_capacity(pack, native.revision_goal(pack, context))
        except Failure:
            raise HTTPException(
                422,
                "Too much revision text. Shorten feedback or omit the attached reply.",
            ) from None
        return pack, context

    quotes = {}

    @router.post("/estimate")
    def estimate(data: Start, request: Request):
        user = owner(request)
        selected = selection(data)
        _, context = prepare_round(request, data, selected)
        forecast = pricing.forecast(
            selected,
            data.question + (canonical(context).decode() if context else ""),
            data.pilot,
            data.protocol,
            samples(user, selected, data.protocol, bool(context)),
            probe=selected not in verified,
            fixture=backend == "test_fixture",
        )
        if forecast is None:
            raise HTTPException(
                422, "Pricing unavailable. Choose a model with published rates."
            )
        large = selected == "gemini-4-neon" or forecast["total_tokens"] > 650000
        forecast.update(
            token_limit=1500000 if large else 650000,
            request_limit=150 if large else 100,
        )
        with lock(root):
            now = time.monotonic()
            for key in list(quotes):
                if quotes[key][0] <= now:
                    del quotes[key]
            if len(quotes) >= 512:
                del quotes[next(iter(quotes))]
            key = secrets.token_hex(16)
            quotes[key] = (
                now + 600,
                user,
                request_hash(data),
                forecast,
                fingerprint(context),
            )
        return {"confirmation": key, "forecast": forecast}

    def require_idle():
        for path in root.glob("*/science.json"):
            if read(path)["state"] in {
                "QUEUED",
                "CHECKING_MODEL",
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
            and matches(m)
            and m["protocol_version"] == PROTOCOL_VERSION
        )

    def retry_quote(m, s, g):
        failed = {
            k: v.get("error") for k, v in s["native"].items() if not v["validated"]
        }
        plan = pricing.retry_plan(g.model, m["protocol"], g.calls, failed, g.budget())
        if plan is None:
            return None
        return dict(
            plan,
            confirmation=fingerprint(
                [m["run_id"], s.get("native_retries"), failed, plan, g.calls]
            ),
        )

    def community_quote(m, s, g):
        if not (
            (s["state"] == "FAILED" and s.get("error") == "RUN_BUDGET_EXHAUSTED")
            or s["state"] == "BUDGET_EXHAUSTED"
        ):
            return None
        if (
            not matches(m)
            or m["protocol_version"] != PROTOCOL_VERSION
            or not g.calls
            or set(s.get("native", {})) != set(native.RUNNERS)
            or not all(r["validated"] for r in s["native"].values())
            or not s.get("hypotheses")
        ):
            return None
        root_dir = g.folder / "community"
        steps = schedule(m["protocol"])
        try:
            header = read(root_dir / "identity.json")
            if (
                header["initial_sha256"] != fingerprint(s["hypotheses"])
                or header["evidence_sha256"] != s["evidence_sha256"]
            ):
                return None
            saved = []
            for i, step in enumerate(steps, 1):
                path = (
                    root_dir
                    / f"{i:02d}-{step['kind']}-{step['actor']}"
                    / "validated.json"
                )
                if path.exists():
                    row = read(path)
                    if (
                        i != len(saved) + 1
                        or fingerprint(row["output"]) != row["output_sha256"]
                    ):
                        return None
                    saved.append(fingerprint(row))
            if len(saved) < s.get("progress", {}).get("completed_stages", 0):
                return None
        except (OSError, ValueError, KeyError, TypeError):
            return None
        plan = pricing.community_plan(
            g.model, g.calls, len(steps), len(saved), g.budget()
        )
        if plan is None:
            return None
        return dict(
            plan,
            confirmation=fingerprint(
                [m["run_id"], s.get("community_resumes"), header, saved, plan, g.calls]
            ),
        )

    @router.post("/runs/{rid}/resume-community", status_code=202)
    def resume_community(rid: Identifier, request: Request, data: Retry):
        with lock(root):
            ex = owned(request, rid)
            m, s = ex.read("manifest"), ex.read("science")
            g = client(ex)
            plan = community_quote(m, s, g)
            if not plan or data.confirmation != plan["confirmation"]:
                raise HTTPException(
                    409, "Reload and review the remaining community cost."
                )
            require_idle()
            if fingerprint(ex.read("evidence")) != s["evidence_sha256"]:
                raise HTTPException(409, "Saved evidence changed.")
            g.token_limit = s["token_limit"] = plan["token_limit"]
            g.request_limit = s["request_limit"] = plan["request_limit"]
            s.setdefault("community_resumes", []).append(
                {"commit": commit, "started": time.time(), "forecast": plan}
            )
            s.pop("error", None)
            s["state"] = "QUEUED"
            ex.write("science", s)
            app.state.pool.submit(investigate, ex, g, resume=True)
        return {"run_id": rid}

    @router.post("/runs/{rid}/retry-native", status_code=202)
    def retry_native(rid: Identifier, request: Request, data: Retry):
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
                native.verify_partial(ex.folder, pack, previous, m["model"])
                g = client(ex)
                if not g.calls:
                    raise Failure("MISSING_USAGE")
            except Exception:  # noqa: BLE001 - redact private artifact details
                raise HTTPException(409, "Saved run could not be verified") from None
            plan = retry_quote(m, s, g)
            if backend == "live" or plan:
                if not plan or data.confirmation != plan["confirmation"]:
                    raise HTTPException(
                        409, "Reload and review the additional retry cost."
                    )
                g.token_limit = s["token_limit"] = plan["token_limit"]
                g.request_limit = s["request_limit"] = plan["request_limit"]
                if (
                    not g.budget()["remaining_requests"]
                    or not g.budget()["remaining_tokens"]
                ):
                    raise HTTPException(
                        409, "Run budget exhausted. No new requests sent."
                    )
            s.setdefault("native_retries", []).append(
                {
                    "commit": commit,
                    "started": time.time(),
                    "forecast": plan,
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
    def start(data: ConfirmedStart, request: Request):
        user = owner(request)
        request_sha = request_hash(data)
        rid = fingerprint([user, data.request_id])[:32]
        folder = directory(root, rid)
        with lock(root):
            if folder.exists():
                m = owned(request, rid).read("manifest")
                if m["request_sha256"] != request_sha:
                    raise HTTPException(409, "Request ID reused")
                return {"run_id": rid}
            selected = selection(data)
            pack, context = prepare_round(request, data, selected)
            quote = quotes.get(data.confirmation)
            if (
                not quote
                or quote[0] <= time.monotonic()
                or quote[1] != user
                or quote[2] != request_sha
                or quote[4] != fingerprint(context)
                or (
                    backend == "live"
                    and quote[3]["rates_per_million_usd"] != pricing.rates(selected)
                )
            ):
                raise HTTPException(
                    409, "Review the current cost estimate before starting."
                )
            require_idle()
            forecast = quotes.pop(data.confirmation)[3]
            private(folder)
            ex = Exchange(private(folder / "exchange"))
            target = data.pilot or data.question
            query = (
                data.search.strip()
                or " ".join(evidence.tokens(target)[:7])[:200]
                or target[:100]
            )
            if context:
                ex.write("evidence", pack)
            ex.write(
                "science",
                {
                    "state": "QUEUED",
                    "token_limit": forecast["token_limit"],
                    "request_limit": forecast["request_limit"],
                },
            )
            write(folder / "queue.json", {"turns": []})
            write(
                folder / "manifest.json",
                {
                    **({"round_context": context} if context else {}),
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
                    "model": selected,
                    "forecast": forecast,
                    "model_info": catalog[selected],
                    "backend": backend,
                    "commit": commit,
                    "created": time.time(),
                },
            )
            app.state.pool.submit(
                investigate,
                ex,
                client(ex),
                preflight=None if selected in verified else preflight,
            )
        return {"run_id": rid}

    @router.get("/runs/{rid}")
    def status(rid: Identifier, request: Request):
        ex = owned(request, rid)
        m, s = ex.read("manifest"), ex.read("science")
        turns = ex.transcript(owner(request))
        g = client(ex)
        return {
            "run_id": rid,
            "thread_id": m["thread_id"],
            "question": m["question"],
            "pilot": m.get("pilot"),
            "search": m["search"],
            "protocol": m["protocol"],
            "science": s,
            "turns": turns,
            "children": [
                child["run_id"]
                for child in map(read, root.glob("*/manifest.json"))
                if child["owner_id"] == m["owner_id"]
                and child.get("round_context", {}).get("parent_run") == rid
            ]
            if s["state"] == "COMPLETED"
            else [],
            "can_chat": available(m, s),
            "community_quote": community_quote(m, s, g),
            "can_retry_native": retryable(m, s),
            "retry_quote": retry_quote(m, s, g) if retryable(m, s) else None,
            "receipt": receipt(m, s, turns, g),
        }

    @router.post("/runs/{rid}/turns", status_code=202)
    def send(rid: Identifier, data: Turn, request: Request):
        ex = owned(request, rid)
        if not available(ex.read("manifest"), ex.read("science")):
            raise HTTPException(409, "Dialogue unavailable")
        try:
            turn = ex.enqueue(
                owner(request), data.request_id, data.text, mode=data.mode
            )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        if turn["state"] == "PENDING":
            app.state.pool.submit(reply, ex, client(ex))
        return turn

    app.include_router(router)
    return app
