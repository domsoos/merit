from __future__ import annotations
from merit.backends.native_auth import model_config as _merit_robin_model_config_v29

import asyncio
import contextvars
import csv
import json
import time
from pathlib import Path
from typing import Any

import choix
import pandas as pd

from aviary.message import Message
from lmi import LiteLLMModel
from lmi.types import LLMResult

from robin.utils import (
    process_comparison_pair,
    processing_ranking_output,
    uniformly_random_pairs,
)

from merit.backends.robin.prompts import (
    GENERATION_SYSTEM,
    RANKING_FORMAT,
    RANKING_SYSTEM,
    build_generation_prompt,
)


ARCHITECTURE = "merit-robin-v1"

ROBIN_REPO = "https://github.com/Future-House/robin.git"
ROBIN_REVISION = "4a5cce310f3bc7663a67117db88af43b84733ffe"

SEED = 677
PAIR_SEED = 621
N_CANDIDATES = 5
N_PAIRWISE = 10
CHOIX_ALPHA = 0.1


_current_stage = contextvars.ContextVar(
    "merit_robin_stage",
    default="",
)

_current_pair = contextvars.ContextVar(
    "merit_robin_pair",
    default="",
)


class Telemetry:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def callback(self, result: LLMResult) -> None:
        self.rows.append(
            {
                "stage": _current_stage.get(),
                "pair": _current_pair.get(),
                "model": result.model,
                "prompt_tokens": result.prompt_count,
                "completion_tokens": result.completion_count,
                "cache_read_tokens": result.cache_read_tokens,
                "cache_creation_tokens": result.cache_creation_tokens,
                "cost_usd": result.cost,
                "seconds_to_first_token": (
                    result.seconds_to_first_token
                ),
                "seconds_to_last_token": (
                    result.seconds_to_last_token
                ),
                "finish_reason": result.finish_reason,
                "date": result.date,
            }
        )

    def summary(self) -> dict[str, Any]:
        incomplete = [
            row
            for row in self.rows
            if row["prompt_tokens"] is None
            or row["completion_tokens"] is None
        ]

        prompt_tokens = sum(
            int(row["prompt_tokens"] or 0)
            for row in self.rows
        )

        completion_tokens = sum(
            int(row["completion_tokens"] or 0)
            for row in self.rows
        )

        generation_calls = sum(
            row["stage"] == "generation"
            for row in self.rows
        )

        ranking_calls = sum(
            row["stage"] == "ranking"
            for row in self.rows
        )

        return {
            "llm_calls": len(self.rows),
            "generation_calls": generation_calls,
            "ranking_calls": ranking_calls,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": (
                prompt_tokens + completion_tokens
            ),
            "token_counts_complete": not incomplete,
        }


def build_client(
    *,
    base_url: str,
    model: str,
    timeout: int,
    telemetry: Telemetry,
) -> LiteLLMModel:
    config = {
        "model_list": [
            {
                "model_name": model,
                "litellm_params": _merit_robin_model_config_v29({
                    "model": f"openai/{model}",
                    "api_key": "merit-local",
                    "api_base": base_url.rstrip("/"),
                    "timeout": timeout,
                    "temperature": 0.2,
                    "max_tokens": 4096,
                    "seed": SEED,
                }),
            }
        ]
    }

    return LiteLLMModel(
        name=model,
        config=config,
        llm_result_callback=telemetry.callback,
    )


def parse_json_object(text: str) -> dict[str, Any]:
    start = text.find("{")
    end = text.rfind("}")

    if start < 0 or end < start:
        raise ValueError(
            "ROBIN_GENERATION_NO_JSON_OBJECT"
        )

    return json.loads(
        text[start : end + 1]
    )


def validate_candidates(
    obj: dict[str, Any],
) -> list[dict[str, Any]]:
    raw = obj.get("candidates")

    if not isinstance(raw, list):
        raise ValueError(
            "ROBIN_GENERATION_MISSING_CANDIDATES"
        )

    if len(raw) != N_CANDIDATES:
        raise ValueError(
            f"ROBIN_EXPECTED_{N_CANDIDATES}_CANDIDATES"
            f"_GOT_{len(raw)}"
        )

    candidates = []

    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(
                f"ROBIN_CANDIDATE_{idx}_NOT_OBJECT"
            )

        title = str(
            item.get("title") or ""
        ).strip()

        hypothesis = str(
            item.get("hypothesis") or ""
        ).strip()

        reasoning = str(
            item.get("reasoning") or ""
        ).strip()

        if not title or not hypothesis or not reasoning:
            raise ValueError(
                f"ROBIN_CANDIDATE_{idx}_INCOMPLETE"
            )

        candidates.append(
            {
                "index": idx,
                "title": title,
                "hypothesis": hypothesis,
                "reasoning": reasoning,
            }
        )

    return candidates


async def generate_candidates(
    *,
    client: LiteLLMModel,
    request: dict[str, Any],
) -> list[dict[str, Any]]:
    prompt = build_generation_prompt(request)

    stage_token = _current_stage.set(
        "generation"
    )
    pair_token = _current_pair.set("")

    try:
        result = await client.call_single(
            [
                Message(
                    role="system",
                    content=GENERATION_SYSTEM,
                ),
                Message(
                    role="user",
                    content=prompt,
                ),
            ],
            name="merit_robin_candidate_generation",
            tool_choice=None,
            temperature=0.7,
            max_tokens=8192,
            seed=SEED,
        )
    finally:
        _current_stage.reset(stage_token)
        _current_pair.reset(pair_token)

    text = str(
        result.text or ""
    ).strip()

    if not text:
        raise RuntimeError(
            "ROBIN_EMPTY_GENERATION_RESPONSE"
        )

    return validate_candidates(
        parse_json_object(text)
    )


async def _rank_pair(
    *,
    pair: tuple[int, int],
    idx: int,
    semaphore: asyncio.Semaphore,
    client: LiteLLMModel,
    candidate_df: pd.DataFrame,
):
    stage_token = _current_stage.set(
        "ranking"
    )

    pair_token = _current_pair.set(
        f"{pair[0]}-{pair[1]}"
    )

    try:
        return await process_comparison_pair(
            pair,
            idx,
            semaphore,
            client,
            RANKING_SYSTEM,
            RANKING_FORMAT,
            candidate_df,
        )
    finally:
        _current_stage.reset(stage_token)
        _current_pair.reset(pair_token)


def recover_pairwise_games(ranking_csv, candidates, processed):
    """Validate and recover complete pairwise judgments."""
    import re as _re
    games = []
    seen_indices = set()
    seen_pairs = set()
    with ranking_csv.open(newline='') as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != N_PAIRWISE:
        raise RuntimeError('ROBIN_RECOVERY_ROW_COUNT_MISMATCH')

    def parse_label(value):
        match = _re.fullmatch('\\((.*),\\s*(\\d+)\\)', value.strip(), flags=_re.S)
        if not match:
            raise RuntimeError('ROBIN_INVALID_CANDIDATE_LABEL')
        return (match.group(1).strip(), int(match.group(2)))
    for row in rows:
        import ast as _ast
        pair = _ast.literal_eval(row['pair_ids'])
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise RuntimeError('ROBIN_INVALID_PAIR')
        pair = tuple((int(x) for x in pair))
        idx = int(row['pair_index'])
        wtitle, winner = parse_label(row['Winner'])
        ltitle, loser = parse_label(row['Loser'])
        if not 0 <= winner < len(candidates):
            raise RuntimeError('ROBIN_INVALID_WINNER_ID')
        if not 0 <= loser < len(candidates):
            raise RuntimeError('ROBIN_INVALID_LOSER_ID')
        if wtitle != str(candidates[winner]['title']).strip() or ltitle != str(candidates[loser]['title']).strip():
            raise RuntimeError('ROBIN_CANDIDATE_TITLE_MISMATCH')
        pair_key = tuple(sorted(pair))
        if winner == loser or set((winner, loser)) != set(pair) or idx in seen_indices or (pair_key in seen_pairs) or (not row['Analysis'].strip()) or (not row['Reasoning'].strip()):
            raise RuntimeError('ROBIN_INVALID_PAIRWISE_JUDGMENT')
        seen_indices.add(idx)
        seen_pairs.add(pair_key)
        games.append((winner, loser))
    if len(games) != N_PAIRWISE:
        raise RuntimeError('ROBIN_RECOVERY_INCOMPLETE')
    accepted_games = {tuple(g) for g in processed['Game Score'].tolist()}
    if not accepted_games.issubset(set(games)):
        raise RuntimeError('ROBIN_RECOVERY_DISAGREES_WITH_PROCESSOR')
    return games


async def rank_candidates(
    *,
    client: LiteLLMModel,
    candidates: list[dict[str, Any]],
    output_dir: Path,
    ranking_concurrency: int,
) -> tuple[int, dict[str, Any]]:
    candidate_df = pd.DataFrame(
        [
            {
                "index": c["index"],
                "hypothesis": c["title"],
                "answer": (
                    f"Hypothesis: {c['hypothesis']}\n\n"
                    f"Reasoning: {c['reasoning']}"
                ),
            }
            for c in candidates
        ]
    )

    pairs = uniformly_random_pairs(
        len(candidates),
        seed=PAIR_SEED,
        n_games=None,
    )

    if len(pairs) != N_PAIRWISE:
        raise RuntimeError(
            f"ROBIN_EXPECTED_{N_PAIRWISE}_PAIRS"
            f"_GOT_{len(pairs)}"
        )

    semaphore = asyncio.Semaphore(
        ranking_concurrency
    )

    results = await asyncio.gather(
        *[
            _rank_pair(
                pair=pair,
                idx=idx,
                semaphore=semaphore,
                client=client,
                candidate_df=candidate_df,
            )
            for idx, pair in enumerate(pairs)
        ]
    )

    errors = [
        result
        for result in results
        if not result
        or result.get("status") != "success"
    ]

    if errors:
        (
            output_dir
            / "ranking-errors.json"
        ).write_text(
            json.dumps(
                errors,
                indent=2,
                default=str,
            )
            + "\n"
        )

        raise RuntimeError(
            f"ROBIN_RANKING_FAILURES={len(errors)}"
        )

    ranking_csv = (
        output_dir
        / "ranking.csv"
    )

    with ranking_csv.open(
        "w",
        newline="",
    ) as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "Winner",
                "Loser",
                "Analysis",
                "Reasoning",
                "pair_index",
                "pair_ids",
            ],
        )

        writer.writeheader()

        for result in results:
            data = result["data"]
            evaluation = data["llm_evaluation"]

            writer.writerow(
                {
                    "Winner": evaluation["Winner"],
                    "Loser": evaluation["Loser"],
                    "Analysis": evaluation["Analysis"],
                    "Reasoning": evaluation["Reasoning"],
                    "pair_index": data["pair_index"],
                    "pair_ids": str(
                        data["pair_ids"]
                    ),
                }
            )

    processed = processing_ranking_output(str(ranking_csv))
    if len(processed) == N_PAIRWISE:
        games = processed['Game Score'].tolist()
    else:
        games = recover_pairwise_games(
            ranking_csv, candidates, processed
        )
    params = choix.ilsr_pairwise(len(candidates), games, alpha=CHOIX_ALPHA)
    ordering = sorted(range(len(candidates)), key=lambda i: params[i], reverse=True)
    ranking = {'pairs': pairs, 'games': games, 'choix_alpha': CHOIX_ALPHA, 'choix_params': {str(i): float(params[i]) for i in range(len(candidates))}, 'ordering': ordering, 'winner_id': ordering[0]}
    (output_dir / 'ranking.json').write_text(json.dumps(ranking, indent=2) + '\n')
    return (ordering[0], ranking)


async def run_robin(
    *,
    request: dict[str, Any],
    output_dir: Path,
    base_url: str,
    model: str,
    timeout: int = 1800,
    ranking_concurrency: int = 8,
) -> dict[str, Any]:
    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    started_unix = time.time()
    started_perf = time.perf_counter()

    telemetry = Telemetry()

    client = build_client(
        base_url=base_url,
        model=model,
        timeout=timeout,
        telemetry=telemetry,
    )

    candidates = await generate_candidates(
        client=client,
        request=request,
    )

    (
        output_dir
        / "candidates.json"
    ).write_text(
        json.dumps(
            candidates,
            indent=2,
        )
        + "\n"
    )

    winner_id, ranking = (
        await rank_candidates(
            client=client,
            candidates=candidates,
            output_dir=output_dir,
            ranking_concurrency=(
                ranking_concurrency
            ),
        )
    )

    with (
        output_dir
        / "telemetry.jsonl"
    ).open("w") as handle:
        for row in telemetry.rows:
            handle.write(
                json.dumps(
                    row,
                    default=str,
                )
                + "\n"
            )

    usage = telemetry.summary()

    if usage["llm_calls"] != 11:
        raise RuntimeError(
            "ROBIN_EXPECTED_11_LLM_CALLS"
            f"_GOT_{usage['llm_calls']}"
        )

    if usage["generation_calls"] != 1:
        raise RuntimeError(
            "ROBIN_EXPECTED_1_GENERATION_CALL"
        )

    if usage["ranking_calls"] != 10:
        raise RuntimeError(
            "ROBIN_EXPECTED_10_RANKING_CALLS"
        )

    if not usage["token_counts_complete"]:
        raise RuntimeError(
            "ROBIN_INCOMPLETE_NATIVE_TOKEN_COUNTS"
        )

    winner = candidates[
        winner_id
    ]

    elapsed = (
        time.perf_counter()
        - started_perf
    )

    result = {
        "system": "robin",
        "status": "completed",
        "architecture": ARCHITECTURE,
        "backend": "openai_compatible",
        "model": model,
        "base_url": base_url,
        "mode": request.get("mode"),
        "goal": request.get("goal"),
        "final_hypothesis": (
            winner["hypothesis"]
        ),
        "winner": winner,
        "ranking": ranking,
        "usage": usage,
        "started_unix": started_unix,
        "ended_unix": time.time(),
        "elapsed_seconds": elapsed,
        "provenance": {
            "upstream_repo": ROBIN_REPO,
            "upstream_revision": (
                ROBIN_REVISION
            ),
            "edison": "disabled",
            "external_retrieval": (
                "disabled"
            ),
            "candidate_count": (
                N_CANDIDATES
            ),
            "pairwise_comparisons": (
                N_PAIRWISE
            ),
            "selection": (
                "choix.ilsr_pairwise"
            ),
            "choix_alpha": (
                CHOIX_ALPHA
            ),
            "generation_seed": SEED,
            "pair_seed": PAIR_SEED,
        },
    }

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

    (
        output_dir
        / "FAILED"
    ).unlink(
        missing_ok=True
    )

    (
        output_dir
        / "SUCCESS"
    ).touch()

    return result


def dry_run_contract() -> dict[str, Any]:
    pairs = uniformly_random_pairs(
        N_CANDIDATES,
        seed=PAIR_SEED,
        n_games=None,
    )

    return {
        "architecture": ARCHITECTURE,
        "n_candidates": N_CANDIDATES,
        "pairs": pairs,
        "n_pairs": len(pairs),
        "expected_llm_calls": 11,
        "upstream_revision": (
            ROBIN_REVISION
        ),
    }
