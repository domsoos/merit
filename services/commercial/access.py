"""Resolve the existing browser session at the pinned MERIT origin, never from user-supplied identity headers."""

import json
import secrets
import urllib.error
import urllib.request

from fastapi import HTTPException

from merit.community.protocols.community_model import NoRedirect

ORIGIN = "https://merit-api.lbl.gov"
PREFIX = "/api/workspace/v1/gemini"
SESSION_URL = ORIGIN + "/api/workspace/v1/auth/session"


def resolve(cookie):
    if not cookie or len(cookie) > 8192:
        return None
    try:
        request = urllib.request.Request(
            SESSION_URL,
            headers={
                "Accept": "application/json",
                "Cookie": cookie,
                "Cache-Control": "no-store",
            },
        )
        with urllib.request.build_opener(NoRedirect()).open(
            request, timeout=5
        ) as response:
            data = json.loads(response.read(8193))
        if data.get("authenticated") is True and all(
            isinstance(data.get(k), str) and data[k].strip() for k in ("user", "csrf")
        ):
            return data["user"], data["csrf"]
        return None
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in (401, 403):
            return None
    except (OSError, ValueError, AttributeError):
        pass
    raise HTTPException(503, "MERIT session verification unavailable")


def csrf(request, expected):
    supplied = request.headers.get("x-merit-csrf", "")
    if (
        request.headers.get("origin") != ORIGIN
        or not supplied
        or not secrets.compare_digest(supplied.encode(), expected.encode())
    ):
        raise HTTPException(403, "Invalid MERIT session or CSRF token")
