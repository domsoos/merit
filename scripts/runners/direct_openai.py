#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


SYSTEM_PROMPT = """You are an expert scientific researcher.

Given a scientist's research goal, generate ONE specific, scientifically
grounded, physically testable hypothesis.

Requirements:
- Address the stated research goal directly.
- State a concrete proposed mechanism or causal relationship.
- Make the hypothesis experimentally or computationally falsifiable.
- Give a predicted observable outcome.
- Do not invent citations.
- Do not claim to have searched external literature.
- Do not mention benchmarks, hidden answers, or evaluation datasets.
- Return concise final hypothesis prose, not a long brainstorming list.
"""


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()

    p.add_argument("--request", required=True)
    p.add_argument("--output-dir", required=True)

    p.add_argument(
        "--base-url",
        default=os.environ.get(
            "MERIT_OPENAI_BASE_URL",
            "http://127.0.0.1:8000/v1",
        ),
    )

    p.add_argument(
        "--model",
        default=os.environ.get(
            "MERIT_SERVED_MODEL",
            "muse-glimmer",
        ),
    )

    p.add_argument("--temperature", type=float, default=0.7)
    p.add_argument("--max-tokens", type=int, default=4096)
    p.add_argument("--timeout", type=int, default=1800)
    p.add_argument("--seed", type=int, default=677)

    return p.parse_args()


def build_user_prompt(request: dict) -> str:
    goal = str(request.get("goal") or "").strip()

    if not goal:
        raise ValueError("REQUEST_GOAL_IS_EMPTY")

    parts = [
        "RESEARCH GOAL",
        goal,
    ]

    constraints = request.get("constraints") or []
    if constraints:
        parts.extend(
            [
                "",
                "CONSTRAINTS",
                *[f"- {x}" for x in constraints],
            ]
        )

    cutoff_year = request.get("cutoff_year")
    if cutoff_year is not None:
        parts.extend(
            [
                "",
                "EVIDENCE CUTOFF",
                str(cutoff_year),
            ]
        )

    metadata = (
        request.get("metadata")
        or {}
    )

    evidence = str(
        metadata.get(
            "evidence_pack"
        )
        or ""
    ).strip()

    if evidence:
        parts.extend(
            [
                "",
                "SUPPLIED MESH GROUNDING CONTEXT",
                evidence,
                "",
                (
                    "Use this supplied context as scientific grounding. "
                    "Do not claim any literature search beyond the "
                    "context explicitly supplied here."
                ),
            ]
        )

    parts.extend(
        [
            "",
            "TASK",
            (
                "Produce one concrete final hypothesis with a clear "
                "mechanism, predicted outcome, and falsification test."
            ),
        ]
    )

    return "\n".join(parts)


def request_chat(
    *,
    base_url: str,
    model: str,
    user_prompt: str,
    temperature: float,
    max_tokens: int,
    timeout: int,
    seed: int,
) -> tuple[dict, dict]:
    url = base_url.rstrip("/") + "/chat/completions"

    body = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": SYSTEM_PROMPT,
            },
            {
                "role": "user",
                "content": user_prompt,
            },
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "seed": seed,
    }

    payload = json.dumps(body).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer merit-local",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(
            req,
            timeout=timeout,
        ) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(
            "utf-8",
            errors="replace",
        )
        raise RuntimeError(
            f"HTTP_{exc.code}: {detail[:8000]}"
        ) from exc

    return body, json.loads(raw)


def main() -> int:
    args = parse_args()

    request_path = Path(args.request)
    output_dir = Path(args.output_dir)

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    started_unix = time.time()
    started_perf = time.perf_counter()

    try:
        request = json.loads(
            request_path.read_text()
        )

        user_prompt = build_user_prompt(
            request
        )

        (
            request_payload,
            response,
        ) = request_chat(
            base_url=args.base_url,
            model=args.model,
            user_prompt=user_prompt,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
            timeout=args.timeout,
            seed=args.seed,
        )

        elapsed = (
            time.perf_counter()
            - started_perf
        )

        choices = response.get(
            "choices"
        ) or []

        if not choices:
            raise RuntimeError(
                "MODEL_RETURNED_NO_CHOICES"
            )

        message = (
            choices[0].get("message")
            or {}
        )

        text = str(
            message.get("content")
            or ""
        ).strip()

        if not text:
            raise RuntimeError(
                "MODEL_RETURNED_EMPTY_CONTENT"
            )

        usage = response.get(
            "usage"
        ) or {}

        prompt_tokens = int(
            usage.get("prompt_tokens")
            or 0
        )

        completion_tokens = int(
            usage.get("completion_tokens")
            or 0
        )

        total_tokens = int(
            usage.get("total_tokens")
            or (
                prompt_tokens
                + completion_tokens
            )
        )

        result = {
            "system": "direct",
            "status": "completed",
            "architecture": "direct",
            "backend": "openai_compatible",
            "model": args.model,
            "base_url": args.base_url,
            "mode": request.get("mode"),
            "goal": request.get("goal"),
            "final_hypothesis": text,
            "started_unix": started_unix,
            "ended_unix": time.time(),
            "elapsed_seconds": elapsed,
            "generation": {
                "temperature": args.temperature,
                "max_tokens": args.max_tokens,
                "seed": args.seed,
            },
            "usage": {
                "prompt_tokens": (
                    prompt_tokens
                ),
                "completion_tokens": (
                    completion_tokens
                ),
                "total_tokens": (
                    total_tokens
                ),
                "llm_calls": 1,
            },
        }

        (
            output_dir
            / "model-request.json"
        ).write_text(
            json.dumps(
                request_payload,
                indent=2,
            )
            + "\n"
        )

        (
            output_dir
            / "raw-response.json"
        ).write_text(
            json.dumps(
                response,
                indent=2,
            )
            + "\n"
        )

        (
            output_dir
            / "result.json"
        ).write_text(
            json.dumps(
                result,
                indent=2,
            )
            + "\n"
        )

        print(
            json.dumps(
                result,
                indent=2,
            )
        )

        (
            output_dir
            / "SUCCESS"
        ).touch()

        return 0

    except Exception as exc:
        error = {
            "system": "direct",
            "status": "failed",
            "error_type": (
                type(exc).__name__
            ),
            "error": str(exc),
            "started_unix": (
                started_unix
            ),
            "ended_unix": time.time(),
        }

        (
            output_dir
            / "error.json"
        ).write_text(
            json.dumps(
                error,
                indent=2,
            )
            + "\n"
        )

        (
            output_dir
            / "SUCCESS"
        ).unlink(
            missing_ok=True
        )

        (
            output_dir
            / "FAILED"
        ).write_text(
            json.dumps(
                error,
                indent=2,
            )
            + "\n"
        )

        print(
            json.dumps(
                error,
                indent=2,
            ),
            file=sys.stderr,
        )

        return 1


if __name__ == "__main__":
    raise SystemExit(main())
