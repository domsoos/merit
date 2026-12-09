#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import tarfile
import time
from typing import Any


MODEL_ROLES = (
    "parse_goal",
    "generation",
    "reflection",
    "evolution",
    "ranking_pairwise",
    "ranking_debate",
    "ranking_priority",
    "metareview_feedback",
    "metareview_final",
    "classifier",
    "judge",
)


def toml_string(value: str) -> str:
    return json.dumps(str(value))


def choose_text(row: dict[str, Any]) -> str:
    for key in (
        "full_text",
        "hypothesis",
        "text",
        "content",
        "summary",
        "description",
    ):
        value = row.get(key)
        if isinstance(value, str) and value.strip():
            title = row.get("title", "")
            value = value.strip()

            if (
                isinstance(title, str)
                and title.strip()
                and title.strip() not in value
            ):
                return f"{title.strip()}\n\n{value}"

            return value

    return ""


def extract_overview(
    data_dir: pathlib.Path,
) -> tuple[str, dict[str, Any]]:
    candidates = list(
        data_dir.glob("artifacts/*/final/overview.md")
    )

    if not candidates:
        return "", {}

    path = max(
        candidates,
        key=lambda p: p.stat().st_mtime,
    )

    try:
        text = path.read_text().strip()
    except Exception:
        return "", {}

    return text, {
        "source": "overview",
        "path": str(path),
    }


def extract_sqlite(
    data_dir: pathlib.Path,
) -> tuple[str, dict[str, Any]]:
    db_path = data_dir / "co_scientist.db"

    if not db_path.exists():
        return "", {}

    try:
        con = sqlite3.connect(str(db_path))
        con.row_factory = sqlite3.Row

        tables = {
            row[0]
            for row in con.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table'"
            )
        }

        if "hypotheses" not in tables:
            con.close()
            return "", {}

        cols = [
            row["name"]
            for row in con.execute(
                "PRAGMA table_info(hypotheses)"
            )
        ]

        score_candidates = (
            "elo",
            "elo_score",
            "elo_rating",
            "rating",
            "score",
        )

        score_col = next(
            (
                name
                for name in score_candidates
                if name in cols
            ),
            None,
        )

        if score_col:
            sql = (
                'SELECT * FROM hypotheses '
                f'ORDER BY "{score_col}" DESC LIMIT 1'
            )
        else:
            sql = (
                "SELECT * FROM hypotheses "
                "ORDER BY rowid DESC LIMIT 1"
            )

        row = con.execute(sql).fetchone()
        con.close()

        if row is None:
            return "", {}

        obj = dict(row)
        text = choose_text(obj)

        if not text:
            return "", {}

        return text, {
            "source": "sqlite",
            "database": str(db_path),
            "record": obj,
        }

    except Exception as exc:
        return "", {
            "source": "sqlite",
            "error": repr(exc),
        }


def extract_json(
    data_dir: pathlib.Path,
) -> tuple[str, dict[str, Any]]:
    files = list(
        data_dir.glob("artifacts/*/hypotheses/*.json")
    )

    candidates: list[
        tuple[float, str, dict[str, Any], pathlib.Path]
    ] = []

    for path in files:
        try:
            obj = json.loads(path.read_text())
        except Exception:
            continue

        if not isinstance(obj, dict):
            continue

        text = choose_text(obj)

        if not text:
            continue

        score = -1.0e30

        for key in (
            "elo",
            "elo_score",
            "elo_rating",
            "rating",
            "score",
        ):
            value = obj.get(key)

            if isinstance(value, (int, float)):
                score = float(value)
                break

        candidates.append(
            (score, text, obj, path)
        )

    if not candidates:
        return "", {}

    candidates.sort(
        key=lambda x: x[0],
        reverse=True,
    )

    score, text, obj, path = candidates[0]

    return text, {
        "source": "hypothesis_json",
        "path": str(path),
        "score": score,
        "record": obj,
    }


def extract_result(
    data_dir: pathlib.Path,
) -> tuple[str, dict[str, Any]]:
    # Prefer the native final meta-review if available.
    text, metadata = extract_overview(data_dir)

    if text:
        return text, metadata

    text, metadata = extract_sqlite(data_dir)

    if text:
        return text, metadata

    return extract_json(data_dir)


def write_config(
    path: pathlib.Path,
    data_dir: pathlib.Path,
    base_url: str,
    model: str,
    wall_clock: int,
    concurrency: int,
    max_ideas: int,
) -> None:
    models = "\n".join(
        f"{role} = {toml_string(model)}"
        for role in MODEL_ROLES
    )

    text = f"""
[run]
concurrency = {concurrency}
max_ideas = {max_ideas}
max_matches_per_idea = 12
wall_clock_seconds = {wall_clock}
budget_tokens = 300000
budget_usd = 1000000.0

[storage]
data_dir = {toml_string(str(data_dir))}

[embeddings]
provider = "hash"
model = "hash"
dim = 1024

[models]
{models}

[tool_loop]
generation_max_iters = 8
reflection_max_iters = 8
ranking_max_iters = 3
evolution_max_iters = 6
metareview_max_iters = 12
parallel_cap = {concurrency}
tool_timeout_seconds = 60

[retry]
max_attempts_429 = 6
max_attempts_529 = 8
max_attempts_5xx = 5
max_attempts_timeout = 3
base_ms = 1000
cap_ms = 60000
per_call_timeout_seconds = 600
per_call_timeout_thinking_seconds = 600

[llm]
provider = "openai_compatible"

[llm.openai]
base_url = {toml_string(base_url)}
""".strip() + "\n"

    path.write_text(text)


def run_command(
    command: list[str],
    stdout_path: pathlib.Path,
    stderr_path: pathlib.Path,
    env: dict[str, str],
) -> int:
    with (
        stdout_path.open("w") as out,
        stderr_path.open("w") as err,
    ):
        proc = subprocess.run(
            command,
            stdout=out,
            stderr=err,
            text=True,
            env=env,
            check=False,
        )

    return proc.returncode


def main() -> int:
    ap = argparse.ArgumentParser()

    ap.add_argument("--request", required=True)
    ap.add_argument("--output-dir", required=True)

    ap.add_argument(
        "--cosci-bin",
        default=os.environ.get(
            "MERIT_COSCI_BIN",
            "",
        ),
    )

    ap.add_argument(
        "--base-url",
        default=os.environ.get(
            "MERIT_OPENAI_BASE_URL",
            "http://127.0.0.1:8000/v1",
        ),
    )

    ap.add_argument(
        "--model",
        default=os.environ.get(
            "MERIT_SERVED_MODEL",
            "muse-glimmer",
        ),
    )

    ap.add_argument(
        "--wall-clock",
        type=int,
        default=600,
    )

    ap.add_argument(
        "--concurrency",
        type=int,
        default=1,
    )

    ap.add_argument(
        "--max-ideas",
        type=int,
        default=4,
    )

    args = ap.parse_args()

    request_path = pathlib.Path(args.request)
    output_dir = pathlib.Path(args.output_dir)

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    (output_dir / "SUCCESS").unlink(missing_ok=True)
    request = json.loads(
        request_path.read_text()
    )

    original_goal = str(
        request.get("goal")
        or ""
    ).strip()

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
        request = dict(
            request
        )

        request["goal"] = (
            original_goal
            + "\n\n"
            + "SUPPLIED MESH GROUNDING CONTEXT\n"
            + "Verified supplied papers are preloaded through merit_mesh_evidence. Cite those source records and their actual passages."
            + "\n\n"
            + (
                "Use this supplied context as scientific grounding. "
                "Do not claim literature search beyond the supplied "
                "MESH context."
            )
        )

    run_id = str(
        request.get(
            "run_id",
            f"unknown-{os.getpid()}",
        )
    )

    goal = str(
        request.get("goal", "")
    ).strip()

    if not goal:
        raise SystemExit(
            "COSCI_REQUEST_GOAL_IS_EMPTY"
        )

    cosci_bin = pathlib.Path(args.cosci_bin)

    if not cosci_bin.is_file():
        raise SystemExit(
            f"COSCI_BIN_NOT_FOUND={cosci_bin}"
        )

    local_root = pathlib.Path(
        f"/tmp/merit-cosci-{run_id}-{os.getpid()}"
    )

    data_dir = local_root / "data"

    data_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    config_path = (
        output_dir
        / "cosci-runtime.toml"
    )

    write_config(
        path=config_path,
        data_dir=data_dir,
        base_url=args.base_url,
        model=args.model,
        wall_clock=args.wall_clock,
        concurrency=args.concurrency,
        max_ideas=args.max_ideas,
    )

    env = os.environ.copy()

    env["OPENAI_API_KEY"] = (
        env.get("OPENAI_API_KEY")
        or "local"
    )

    # Initial MERIT smoke is deliberately local-model-only.
    # This prevents accidental hosted API use.
    env["NO_PROXY"] = "127.0.0.1,localhost"
    env["no_proxy"] = env["NO_PROXY"]

    for key in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        env[key] = "http://127.0.0.1:9"

    started = time.time()

    init_command = [
        str(cosci_bin),
        "--config",
        str(config_path),
        "init",
    ]

    (
        output_dir
        / "init-command.json"
    ).write_text(
        json.dumps(
            init_command,
            indent=2,
        )
        + "\n"
    )

    init_rc = run_command(
        init_command,
        output_dir / "cosci-init.stdout",
        output_dir / "cosci-init.stderr",
        env,
    )

    if init_rc != 0:
        payload = {
            "system": "cosci",
            "status": "failed",
            "stage": "init",
            "return_code": init_rc,
        }

        (
            output_dir
            / "result.json"
        ).write_text(
            json.dumps(
                payload,
                indent=2,
            )
            + "\n"
        )

        return init_rc or 1

    run_command_args = [
        str(cosci_bin),
        "--config",
        str(config_path),
        "run",
        goal,
        "--n",
        "1",
        "--wall-clock",
        str(args.wall_clock),
        "--concurrency",
        str(args.concurrency),
    ]

    (
        output_dir
        / "run-command.json"
    ).write_text(
        json.dumps(
            run_command_args,
            indent=2,
        )
        + "\n"
    )

    run_rc = run_command(
        run_command_args,
        output_dir / "cosci-run.stdout",
        output_dir / "cosci-run.stderr",
        env,
    )

    ended = time.time()

    # Preserve native CoSci state before the compute node disappears.
    archive_path = (
        output_dir
        / "cosci-native.tar.gz"
    )

    try:
        with tarfile.open(
            archive_path,
            "w:gz",
        ) as tf:
            tf.add(
                data_dir,
                arcname="data",
            )
    except Exception as exc:
        (
            output_dir
            / "archive-error.txt"
        ).write_text(
            repr(exc) + "\n"
        )

    db_path = (
        data_dir
        / "co_scientist.db"
    )

    if db_path.exists():
        shutil.copy2(
            db_path,
            output_dir
            / "co_scientist.db",
        )

    final_text, extraction = (
        extract_result(data_dir)
    )

    if final_text:
        (
            output_dir
            / "final-hypothesis.txt"
        ).write_text(
            final_text + "\n"
        )

    result = {
        "system": "cosci",
        "status": (
            "completed"
            if run_rc == 0 and final_text
            else "failed"
        ),
        "architecture": "co_scientist",
        "backend": "openai_compatible",
        "model": args.model,
        "base_url": args.base_url,
        "mode": request.get("mode"),
        "goal": goal,
        "final_hypothesis": (
            final_text
            if final_text
            else None
        ),
        "native_return_code": run_rc,
        "extraction": extraction,
        "started_unix": started,
        "ended_unix": ended,
        "elapsed_seconds": ended - started,
        "run": {
            "max_ideas": args.max_ideas,
            "concurrency": args.concurrency,
            "wall_clock_seconds": (
                args.wall_clock
            ),
        },
        "provenance": {
            "cosci_version": "0.1.0",
            "cosci_revision": (
                "cef5bcfec8820865855593b437a941005a9f961a"
            ),
            "network_policy": (
                "localhost_model_only"
            ),
            "native_archive": (
                str(archive_path)
                if archive_path.exists()
                else None
            ),
        },
    }

    (
        output_dir
        / "result.json"
    ).write_text(
        json.dumps(
            result,
            indent=2,
            default=str,
        )
        + "\n"
    )

    if run_rc != 0:
        return run_rc or 1

    if not final_text:
        return 3

    (output_dir / "SUCCESS").touch()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
