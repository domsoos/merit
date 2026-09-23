from __future__ import annotations

import hmac
import json
import os
from pathlib import Path

from fastapi import (
    Header,
    HTTPException,
    status,
)


def auth_disabled() -> bool:
    value = str(
        os.environ.get(
            "MERIT_GATEWAY_AUTH_DISABLED",
            "",
        )
    ).strip().lower()

    return value in {
        "1",
        "true",
        "yes",
    }


def token_file() -> Path | None:
    value = str(
        os.environ.get(
            "MERIT_GATEWAY_TOKEN_FILE",
            "",
        )
    ).strip()

    if not value:
        return None

    return Path(
        value
    ).expanduser()


def load_tokens() -> dict[str, str]:
    path = token_file()

    if path is None:
        return {}

    if not path.is_file():
        raise RuntimeError(
            "GATEWAY_TOKEN_FILE_MISSING"
        )

    obj = json.loads(
        path.read_text(
            encoding="utf-8"
        )
    )

    if not isinstance(obj, dict):
        raise RuntimeError(
            "GATEWAY_TOKEN_FILE_MUST_BE_OBJECT"
        )

    result: dict[str, str] = {}

    for token, user in obj.items():
        token = str(token).strip()
        user = str(user).strip()

        if token and user:
            result[token] = user

    return result


def require_user(
    authorization: str | None = Header(
        default=None,
    ),
) -> str:
    if auth_disabled():
        return "development-user"

    try:
        tokens = load_tokens()
    except Exception as exc:
        raise HTTPException(
            status_code=(
                status.HTTP_503_SERVICE_UNAVAILABLE
            ),
            detail=(
                "Gateway authentication "
                "is unavailable"
            ),
        ) from exc

    if not tokens:
        raise HTTPException(
            status_code=(
                status.HTTP_503_SERVICE_UNAVAILABLE
            ),
            detail=(
                "Gateway authentication "
                "is not configured"
            ),
        )

    prefix = "Bearer "

    if (
        not authorization
        or not authorization.startswith(
            prefix
        )
    ):
        raise HTTPException(
            status_code=(
                status.HTTP_401_UNAUTHORIZED
            ),
            detail="Authentication required",
        )

    supplied = (
        authorization[
            len(prefix):
        ]
        .strip()
    )

    for expected, user in tokens.items():
        if hmac.compare_digest(
            supplied,
            expected,
        ):
            return user

    raise HTTPException(
        status_code=(
            status.HTTP_401_UNAUTHORIZED
        ),
        detail="Invalid credentials",
    )
