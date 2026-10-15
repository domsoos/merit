"""Blinded scientist review API; shares the gateway's existing authentication.

Integration: app.include_router(make_review_router())
A separate per-reviewer token file and HMAC secret are mandatory.
Review-only tokens MUST NOT be accepted by the SFAPI/job-submission auth guard.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from pathlib import Path
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parent
BEARER = HTTPBearer(auto_error=False)
IDENT = re.compile(r"^[A-Za-z0-9_-]{1,100}$")
METRICS = ("novelty", "soundness", "mechanism_support", "specificity", "falsifiability", "feasibility", "evidence_support")

class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trial_id: str = Field(min_length=1, max_length=100)
    answers: dict


def require_reviewer(credentials: HTTPAuthorizationCredentials | None = Depends(BEARER)) -> str:
    path = os.environ.get("MERIT_REVIEW_TOKENS_FILE", "")
    if not path or not Path(path).is_file():
        raise HTTPException(503, "Review authentication not configured")
    if credentials is None or not credentials.credentials:
        raise HTTPException(401, "Reviewer authentication required")
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    reviewers = raw.get("reviewers", {})
    digest = hashlib.sha256(credentials.credentials.encode()).hexdigest()
    found = None
    # Separate reviewer credentials: NEVER add these digests to gateway run-submission auth.
    for reviewer, expected in reviewers.items():
        if isinstance(expected, str) and hmac.compare_digest(digest, expected):
            found = reviewer
    if found is None:
        raise HTTPException(401, "Invalid reviewer credentials")
    return found


def secure_root(user: str) -> tuple[Path, str]:
    secret_path = os.environ.get("MERIT_REVIEW_HMAC_SECRET_FILE", "")
    secret = Path(secret_path).read_text(encoding="utf-8").strip() if secret_path and Path(secret_path).is_file() else ""
    root = os.environ.get("MERIT_REVIEW_ROOT", "")
    if len(secret) < 32 or not root or not str(user).strip():
        raise HTTPException(503, "Review portal not configured")
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise HTTPException(503, "Review storage unavailable")
    reviewer = hmac.new(secret.encode(), str(user).encode(), hashlib.sha256).hexdigest()
    return root_path, reviewer


def read_trials(root: Path, reviewer: str) -> list[dict]:
    path = root / "assignments" / (reviewer + ".json")
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    trials = data["trials"]
    if len(trials) > 300:
        raise HTTPException(503, "Review assignment too large")
    for t in trials:
        if not IDENT.fullmatch(t["trial_id"]) or t["kind"] not in ("pair", "single", "attribution"):
            raise HTTPException(503, "Invalid trial assignment")
    if len({t["trial_id"] for t in trials}) != len(trials):
        raise HTTPException(503, "Repeated trial identifiers")
    return trials


def public_trial(t: dict) -> dict:
    # Never return stored system identities, gold data or sealed references.
    item = {"trial_id": t["trial_id"], "kind": t["kind"], "task_id": t["task_id"], "research_question": t.get("research_question", "")}
    def card(v):
        return {"id": str(v["id"]), "text": str(v["text"])}
    if t["kind"] == "pair":
        item["left"] = card(t["left"])
        item["right"] = card(t["right"])
    elif t["kind"] == "single":
        item["hypothesis"] = card(t["hypothesis"])
    else:
        item["synthesis"] = card(t["synthesis"])
        item["sources"] = [card(x) for x in t["sources"]]
    return item


def validate_answers(t: dict, a: dict) -> dict:
    if t["kind"] == "pair":
        allowed = {"preferred", "similarity", "reason"}
        if set(a) != allowed or a["preferred"] not in ("left", "right", "tie", "neither"):
            raise ValueError("Invalid pairwise preference")
        rating = a["similarity"]
        if type(rating) is not int or not 1 <= rating <= 5:
            raise ValueError("Theme similarity must be 1–5")
    elif t["kind"] == "single":
        allowed = set(METRICS) | {"computationally_tractable", "reason"}
        if set(a) != allowed:
            raise ValueError("Single-hypothesis ratings incomplete")
        for key in METRICS:
            rating = a[key]
            if type(rating) is not int or not 1 <= rating <= 5:
                raise ValueError("Likert ratings must be 1–5")
        if a["computationally_tractable"] not in ("yes", "no", "uncertain"):
            raise ValueError("Invalid tractability response")
    else:
        allowed = {"contributing_sources", "reason"}
        if set(a) != allowed or not isinstance(a["contributing_sources"], list):
            raise ValueError("Invalid attribution")
        assigned = {str(x["id"]) for x in t["sources"]}
        chosen = a["contributing_sources"]
        if len(chosen) != len(set(chosen)) or not set(chosen).issubset(assigned):
            raise ValueError("Invalid source IDs")
    if not isinstance(a["reason"], str) or len(a["reason"]) > 1500:
        raise ValueError("Comment must be 0–1500 characters")
    return a


def make_review_router() -> APIRouter:
    router = APIRouter()

    @router.get("/review", include_in_schema=False)
    def review_page():
        return FileResponse(ROOT / "index.html", headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"})

    @router.get("/review/app.js", include_in_schema=False)
    def review_js():
        return FileResponse(ROOT / "app.js", media_type="application/javascript", headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @router.get("/review/style.css", include_in_schema=False)
    def review_css():
        return FileResponse(ROOT / "style.css", media_type="text/css", headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})

    @router.get("/api/review/v1/trials")
    def assigned_trials(user: str = Depends(require_reviewer)):
        root, reviewer = secure_root(user)
        trials = read_trials(root, reviewer)
        response_dir = root / "responses" / reviewer
        completed = {p.stem for p in response_dir.glob("*.json")} if response_dir.is_dir() else set()
        return {"schema": "merit-human-review-v1", "assigned": len(trials), "completed": len(completed), "pending": [public_trial(t) for t in trials if t["trial_id"] not in completed]}

    @router.post("/api/review/v1/submissions", status_code=201)
    def submit(item: Submission, user: str = Depends(require_reviewer)):
        root, reviewer = secure_root(user)
        if not IDENT.fullmatch(item.trial_id):
            raise HTTPException(422, "Invalid trial ID")
        trials = read_trials(root, reviewer)
        trial = next((t for t in trials if t["trial_id"] == item.trial_id), None)
        if trial is None:
            raise HTTPException(404, "Trial not assigned")
        try:
            answers = validate_answers(trial, item.answers)
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        folder = root / "responses" / reviewer
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        file = folder / (item.trial_id + ".json")
        data = {"schema": "merit-human-review-v1", "reviewer_key": reviewer, "trial_id": item.trial_id, "kind": trial["kind"], "task_id": trial["task_id"], "answers": answers, "created_at_utc": datetime.now(timezone.utc).isoformat()}
        try:
            with file.open("x", encoding="utf-8") as f:
                os.chmod(file, 0o600)
                json.dump(data, f, ensure_ascii=False, sort_keys=True)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
        except FileExistsError:
            raise HTTPException(409, "Trial already submitted")
        return {"status": "saved", "trial_id": item.trial_id}

    return router
