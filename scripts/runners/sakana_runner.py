#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path


MERIT_ROOT = (
    Path(__file__)
    .resolve()
    .parents[2]
)

sys.path.insert(
    0,
    str(
        MERIT_ROOT
        / "src"
    ),
)

from merit.backends.sakana.engine import (  # noqa: E402
    dry_run_contract,
    run_sakana,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--request",
        required=True,
    )

    parser.add_argument(
        "--output-dir",
        required=True,
    )

    parser.add_argument(
        "--base-url",
        default=os.environ.get(
            "MERIT_OPENAI_BASE_URL",
            "http://127.0.0.1:8000/v1",
        ),
    )

    parser.add_argument(
        "--model",
        default=os.environ.get(
            "MERIT_SERVED_MODEL",
            "muse-glimmer",
        ),
    )

    parser.add_argument(
        "--timeout",
        type=int,
        default=1800,
    )

    parser.add_argument(
        "--root-drafts",
        type=int,
        default=3,
    )

    parser.add_argument(
        "--expansions",
        type=int,
        default=15,
    )

    parser.add_argument(
        "--max-depth",
        type=int,
        default=5,
    )

    parser.add_argument(
        "--max-children",
        type=int,
        default=3,
    )

    parser.add_argument(
        "--dry-run",
        action="store_true",
    )

    return parser.parse_args()


def main() -> int:
    args = parse_args()

    request_path = Path(
        args.request
    )

    output_dir = Path(
        args.output_dir
    )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    try:
        request = json.loads(
            request_path.read_text()
        )

        if args.dry_run:
            payload = {
                "system": "sakana",
                "status": "dry_run",
                "goal": request.get(
                    "goal"
                ),
                **dry_run_contract(
                    root_drafts=(
                        args.root_drafts
                    ),
                    expansions=(
                        args.expansions
                    ),
                    max_depth=(
                        args.max_depth
                    ),
                    max_children=(
                        args.max_children
                    ),
                ),
            }

            (
                output_dir
                / "dry_run.json"
            ).write_text(
                json.dumps(
                    payload,
                    indent=2,
                )
                + "\n"
            )

            print(
                json.dumps(
                    payload,
                    indent=2,
                )
            )

            return 0

        result = run_sakana(
            request=request,
            output_dir=(
                output_dir
            ),
            base_url=(
                args.base_url
            ),
            model=args.model,
            timeout=args.timeout,
            root_drafts=(
                args.root_drafts
            ),
            expansions=(
                args.expansions
            ),
            max_depth=(
                args.max_depth
            ),
            max_children=(
                args.max_children
            ),
        )

        print(
            json.dumps(
                result,
                indent=2,
            )
        )

        return 0

    except Exception as exc:
        failure = {
            "system": "sakana",
            "status": "failed",
            "error": repr(exc),
            "ended_unix": (
                time.time()
            ),
        }

        (
            output_dir
            / "result.json"
        ).write_text(
            json.dumps(
                failure,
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
        ).touch()

        print(
            json.dumps(
                failure,
                indent=2,
            ),
            file=sys.stderr,
        )

        return 2


if __name__ == "__main__":
    raise SystemExit(
        main()
    )
