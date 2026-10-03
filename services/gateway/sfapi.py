from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


DEFAULT_BASE_URL = (
    "https://api.nersc.gov/api/v1.2"
)

DEFAULT_TOKEN_URL = (
    "https://oidc.nersc.gov/c2id/token"
)

DEFAULT_SYSTEM = "perlmutter"


class SfapiError(RuntimeError):
    pass


class SfapiConfigurationError(SfapiError):
    pass


class SfapiTaskNotComplete(SfapiError):
    pass


def _required_env(
    name: str,
) -> str:
    value = str(
        os.environ.get(name)
        or ""
    ).strip()

    if not value:
        raise SfapiConfigurationError(
            f"MISSING_ENV={name}"
        )

    return value


def decode_task_result(
    task: dict[str, Any],
) -> dict[str, Any] | None:
    raw = task.get("result")

    if raw is None:
        return None

    if isinstance(raw, dict):
        return raw

    if isinstance(raw, str):
        raw = raw.strip()

        if not raw:
            return None

        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SfapiError(
                "SFAPI_TASK_RESULT_INVALID_JSON"
            ) from exc

        if not isinstance(parsed, dict):
            raise SfapiError(
                "SFAPI_TASK_RESULT_NOT_OBJECT"
            )

        return parsed

    raise SfapiError(
        "SFAPI_TASK_RESULT_UNSUPPORTED_TYPE"
    )


def extract_slurm_job_id(
    task: dict[str, Any],
) -> str:
    status = str(
        task.get("status")
        or ""
    ).strip().lower()

    if status not in {
        "completed",
        "complete",
    }:
        raise SfapiTaskNotComplete(
            f"SFAPI_TASK_STATUS={status}"
        )

    result = decode_task_result(task)

    if not result:
        raise SfapiError(
            "SFAPI_TASK_HAS_NO_RESULT"
        )

    error = result.get("error")

    if error:
        raise SfapiError(
            f"SFAPI_SUBMISSION_ERROR={error}"
        )

    job_id = str(
        result.get("jobid")
        or result.get("job_id")
        or ""
    ).strip()

    if not job_id:
        raise SfapiError(
            "SFAPI_RESULT_HAS_NO_JOB_ID"
        )

    return job_id


class SfapiClient:
    def __init__(
        self,
        *,
        client_id: str,
        private_key_file: str | Path,
        base_url: str = DEFAULT_BASE_URL,
        token_url: str = DEFAULT_TOKEN_URL,
        system: str = DEFAULT_SYSTEM,
    ) -> None:
        self.client_id = str(
            client_id
        ).strip()

        self.private_key_file = Path(
            private_key_file
        ).expanduser()

        self.base_url = (
            str(base_url)
            .rstrip("/")
        )

        self.token_url = str(
            token_url
        )

        self.system = str(
            system
        ).strip()

        self._session = None

        if not self.client_id:
            raise SfapiConfigurationError(
                "SFAPI_CLIENT_ID_EMPTY"
            )

        if not self.private_key_file.is_file():
            raise SfapiConfigurationError(
                "SFAPI_PRIVATE_KEY_FILE_MISSING="
                + str(
                    self.private_key_file
                )
            )

    @classmethod
    def from_env(
        cls,
    ) -> "SfapiClient":
        return cls(
            client_id=_required_env(
                "NERSC_SFAPI_CLIENT_ID"
            ),
            private_key_file=_required_env(
                "NERSC_SFAPI_PRIVATE_KEY_FILE"
            ),
            base_url=os.environ.get(
                "NERSC_SFAPI_BASE_URL",
                DEFAULT_BASE_URL,
            ),
            token_url=os.environ.get(
                "NERSC_SFAPI_TOKEN_URL",
                DEFAULT_TOKEN_URL,
            ),
            system=os.environ.get(
                "NERSC_SFAPI_SYSTEM",
                DEFAULT_SYSTEM,
            ),
        )

    def _get_session(self):
        if self._session is not None:
            return self._session

        try:
            from authlib.integrations.requests_client import (
                OAuth2Session,
            )
            from authlib.oauth2.rfc7523 import (
                PrivateKeyJWT,
            )
        except ImportError as exc:
            raise SfapiConfigurationError(
                "AUTHLIB_NOT_INSTALLED"
            ) from exc

        private_key = (
            self.private_key_file
            .read_text(
                encoding="utf-8"
            )
        )

        session = OAuth2Session(
            self.client_id,
            private_key,
            PrivateKeyJWT(
                self.token_url
            ),
            grant_type=(
                "client_credentials"
            ),
            token_endpoint=(
                self.token_url
            ),
        )

        session.fetch_token()

        self._session = session

        return session

    def system_status(
        self,
    ) -> dict[str, Any]:
        session = self._get_session()

        response = session.get(
            f"{self.base_url}/status/"
            f"{self.system}",
            timeout=30,
        )

        response.raise_for_status()

        value = response.json()

        if not isinstance(value, dict):
            raise SfapiError(
                "SFAPI_STATUS_NOT_OBJECT"
            )

        return value

    def submit_job(
        self,
        job_script_path: str | Path,
    ) -> str:
        path = str(
            Path(
                job_script_path
            )
        )

        if not path.startswith("/"):
            raise ValueError(
                "SFAPI_JOB_PATH_MUST_BE_ABSOLUTE"
            )

        session = self._get_session()

        response = session.post(
            f"{self.base_url}"
            f"/compute/jobs/"
            f"{self.system}",
            data={
                "job": path,
                "isPath": True,
            },
            timeout=60,
        )

        response.raise_for_status()

        value = response.json()

        if not isinstance(value, dict):
            raise SfapiError(
                "SFAPI_SUBMIT_RESPONSE_NOT_OBJECT"
            )

        error = value.get("error")

        if error:
            raise SfapiError(
                f"SFAPI_SUBMIT_ERROR={error}"
            )

        task_id = str(
            value.get("task_id")
            or value.get("id")
            or ""
        ).strip()

        if not task_id:
            raise SfapiError(
                "SFAPI_SUBMIT_HAS_NO_TASK_ID"
            )

        return task_id

    def get_task(
        self,
        task_id: str,
    ) -> dict[str, Any]:
        task_id = str(
            task_id
        ).strip()

        if not task_id:
            raise ValueError(
                "SFAPI_TASK_ID_EMPTY"
            )

        session = self._get_session()

        response = session.get(
            f"{self.base_url}/tasks/"
            f"{task_id}",
            timeout=30,
        )

        response.raise_for_status()

        value = response.json()

        if not isinstance(value, dict):
            raise SfapiError(
                "SFAPI_TASK_RESPONSE_NOT_OBJECT"
            )

        return value

    def get_slurm_job_id(
        self,
        task_id: str,
    ) -> str:
        return extract_slurm_job_id(
            self.get_task(
                task_id
            )
        )
