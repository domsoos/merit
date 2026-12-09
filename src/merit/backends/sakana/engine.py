from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any

from merit.backends.sakana.prompts import (
    draft_messages,
    expand_messages,
    final_messages,
    score_messages,
)


ARCHITECTURE = (
    "merit-sakana-hypothesis-bfts-v1"
)

UPSTREAM_REPO = (
    "https://github.com/"
    "SakanaAI/AI-Scientist-v2.git"
)

UPSTREAM_REVISION = (
    "96bd51617cfdbb494a9fc283af00fe090edfae48"
)

DEFAULT_ROOT_DRAFTS = 3
DEFAULT_EXPANSIONS = 15
DEFAULT_MAX_DEPTH = 5
DEFAULT_MAX_CHILDREN = 3

SEED = 677


def extract_json(
    text: str,
) -> dict[str, Any]:
    text = text.strip()

    start = text.find("{")
    end = text.rfind("}")

    if start < 0 or end < start:
        raise ValueError(
            "SAKANA_RESPONSE_HAS_NO_JSON_OBJECT"
        )

    return json.loads(
        text[start : end + 1]
    )


class LocalOpenAIClient:
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        timeout: int,
    ) -> None:
        self.base_url = (
            base_url.rstrip("/")
        )

        self.model = model
        self.timeout = timeout

        self.telemetry: list[
            dict[str, Any]
        ] = []

        self.call_index = 0

    def chat(
        self,
        *,
        stage: str,
        messages: list[
            dict[str, str]
        ],
        temperature: float,
        max_tokens: int,
        node_id: str | None = None,
    ) -> dict[str, Any]:
        import os

        if os.environ.get("MERIT_SAKANA_RECOVERY") == "1":
            from .recovery import chat_with_recovery

            return chat_with_recovery(
                self,
                stage=stage,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                node_id=node_id,
                parser=extract_json,
                seed=SEED,
                api_key=os.environ.get(
                    "MERIT_SAKANA_API_KEY", "merit-local"
                ),
            )

        self.call_index += 1

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "seed": (
                SEED
                + self.call_index
            ),
        }

        body = json.dumps(
            payload
        ).encode("utf-8")

        req = urllib.request.Request(
            (
                self.base_url
                + "/chat/completions"
            ),
            data=body,
            headers={
                "Content-Type": (
                    "application/json"
                ),
                "Authorization": (
                    "Bearer merit-local"
                ),
            },
            method="POST",
        )

        started = time.perf_counter()

        try:
            with urllib.request.urlopen(
                req,
                timeout=self.timeout,
            ) as response:
                raw = response.read()

        except urllib.error.HTTPError as exc:
            error_body = (
                exc.read()
                .decode(
                    "utf-8",
                    errors="replace",
                )
            )

            raise RuntimeError(
                "SAKANA_LLM_HTTP_ERROR "
                f"{exc.code}: "
                f"{error_body[:4000]}"
            ) from exc

        elapsed = (
            time.perf_counter()
            - started
        )

        obj = json.loads(
            raw.decode("utf-8")
        )

        choices = (
            obj.get("choices")
            or []
        )

        if not choices:
            raise RuntimeError(
                "SAKANA_LLM_NO_CHOICES"
            )

        message = (
            choices[0].get("message")
            or {}
        )

        content = str(
            message.get("content")
            or ""
        ).strip()

        if not content:
            raise RuntimeError(
                "SAKANA_LLM_EMPTY_CONTENT"
            )

        usage = (
            obj.get("usage")
            or {}
        )

        row = {
            "call_index": (
                self.call_index
            ),
            "stage": stage,
            "node_id": node_id,
            "model": self.model,
            "prompt_tokens": (
                usage.get(
                    "prompt_tokens"
                )
            ),
            "completion_tokens": (
                usage.get(
                    "completion_tokens"
                )
            ),
            "total_tokens": (
                usage.get(
                    "total_tokens"
                )
            ),
            "elapsed_seconds": (
                elapsed
            ),
            "finish_reason": (
                choices[0].get(
                    "finish_reason"
                )
            ),
        }

        completion_details = (
            usage.get(
                "completion_tokens_details"
            )
            or {}
        )

        if completion_details:
            row["reasoning_tokens"] = (
                completion_details.get(
                    "reasoning_tokens"
                )
            )

        self.telemetry.append(
            row
        )

        return extract_json(
            content
        )


def validate_hypothesis(
    payload: dict[str, Any],
) -> dict[str, str]:
    fields = [
        "title",
        "hypothesis",
        "mechanism",
        "predicted_outcome",
        "falsification_test",
        "rationale",
    ]

    result: dict[str, str] = {}

    for field in fields:
        value = str(
            payload.get(field)
            or ""
        ).strip()

        if not value:
            raise ValueError(
                "SAKANA_HYPOTHESIS_"
                f"MISSING_{field.upper()}"
            )

        result[field] = value

    if payload.get(
        "change_summary"
    ):
        result[
            "change_summary"
        ] = str(
            payload[
                "change_summary"
            ]
        ).strip()

    return result


def validate_score(
    payload: dict[str, Any],
) -> dict[str, Any]:
    fields = [
        "grounding",
        "plausibility",
        "mechanism",
        "specificity",
        "falsifiability",
        "novelty",
        "experimental_value",
        "overall",
    ]

    result: dict[str, Any] = {}

    for field in fields:
        try:
            value = float(
                payload[field]
            )
        except Exception as exc:
            raise ValueError(
                "SAKANA_SCORE_INVALID_"
                f"{field.upper()}"
            ) from exc

        if not (
            0.0 <= value <= 10.0
        ):
            raise ValueError(
                "SAKANA_SCORE_OUT_OF_RANGE_"
                f"{field.upper()}"
            )

        result[field] = value

    critique = str(
        payload.get("critique")
        or ""
    ).strip()

    if not critique:
        raise ValueError(
            "SAKANA_SCORE_MISSING_CRITIQUE"
        )

    result["critique"] = (
        critique
    )

    return result


def usage_summary(
    rows: list[
        dict[str, Any]
    ],
) -> dict[str, Any]:
    stage_counts = Counter(
        row["stage"]
        for row in rows
    )

    complete = all(
        row.get(
            "prompt_tokens"
        )
        is not None
        and row.get(
            "completion_tokens"
        )
        is not None
        for row in rows
    )

    prompt_tokens = sum(
        int(
            row.get(
                "prompt_tokens"
            )
            or 0
        )
        for row in rows
    )

    completion_tokens = sum(
        int(
            row.get(
                "completion_tokens"
            )
            or 0
        )
        for row in rows
    )

    accepted = sum(
        row.get("response_accepted") is True
        for row in rows
    )

    rejected = sum(
        row.get("response_accepted") is False
        for row in rows
    )

    unknown = len(rows) - accepted - rejected

    return {
        "successful_calls": accepted,
        "retry_calls": rejected,
        "acceptance_unknown_calls": unknown,
        "acceptance_counts_complete": unknown == 0,
        "llm_calls": len(rows),
        "stage_counts": dict(
            stage_counts
        ),
        "prompt_tokens": (
            prompt_tokens
        ),
        "completion_tokens": (
            completion_tokens
        ),
        "total_tokens": (
            prompt_tokens
            + completion_tokens
        ),
        "token_counts_complete": (
            complete
        ),
    }


def make_node(
    *,
    node_id: str,
    parent_id: (
        str | None
    ),
    depth: int,
    payload: dict[str, Any],
) -> dict[str, Any]:
    hyp = validate_hypothesis(
        payload
    )

    return {
        "node_id": node_id,
        "parent_id": parent_id,
        "depth": depth,
        **hyp,
        "score": None,
        "children": [],
    }


def node_priority(
    node: dict[str, Any],
) -> float:
    score = node.get(
        "score"
    )

    if not score:
        return -math.inf

    child_count = len(
        node.get(
            "children"
        )
        or []
    )

    overall = float(
        score["overall"]
    )

    exploration_bonus = (
        0.50
        / (1.0 + child_count)
    )

    depth_penalty = (
        0.05
        * float(
            node["depth"]
        )
    )

    return (
        overall
        + exploration_bonus
        - depth_penalty
    )


def serialize_tree(
    nodes: list[
        dict[str, Any]
    ],
) -> dict[str, Any]:
    roots = [
        node["node_id"]
        for node in nodes
        if node["parent_id"]
        is None
    ]

    return {
        "roots": roots,
        "nodes": nodes,
    }


def run_sakana(
    *,
    request: dict[str, Any],
    output_dir: Path,
    base_url: str,
    model: str,
    timeout: int = 1800,
    root_drafts: int = (
        DEFAULT_ROOT_DRAFTS
    ),
    expansions: int = (
        DEFAULT_EXPANSIONS
    ),
    max_depth: int = (
        DEFAULT_MAX_DEPTH
    ),
    max_children: int = (
        DEFAULT_MAX_CHILDREN
    ),
) -> dict[str, Any]:
    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    if root_drafts < 2:
        raise ValueError(
            "SAKANA_ROOT_DRAFTS_MUST_BE_AT_LEAST_2"
        )

    if expansions < 1:
        raise ValueError(
            "SAKANA_EXPANSIONS_MUST_BE_POSITIVE"
        )

    started_unix = time.time()
    started_perf = time.perf_counter()

    client = LocalOpenAIClient(
        base_url=base_url,
        model=model,
        timeout=timeout,
    )

    nodes: list[
        dict[str, Any]
    ] = []

    node_by_id: dict[
        str,
        dict[str, Any],
    ] = {}

    node_counter = 0

    def next_node_id() -> str:
        nonlocal node_counter

        result = (
            f"n{node_counter:03d}"
        )

        node_counter += 1

        return result

    # -------------------------------------------------
    # Stage 1: diverse root hypotheses
    # -------------------------------------------------

    roots_obj = client.chat(
        stage="draft_roots",
        messages=draft_messages(
            request,
            root_drafts,
        ),
        temperature=0.8,
        max_tokens=8192,
    )

    drafts = roots_obj.get(
        "drafts"
    )

    if not isinstance(
        drafts,
        list,
    ):
        raise ValueError(
            "SAKANA_ROOT_RESPONSE_MISSING_DRAFTS"
        )

    if len(drafts) != root_drafts:
        raise ValueError(
            "SAKANA_EXPECTED_"
            f"{root_drafts}_ROOTS"
            f"_GOT_{len(drafts)}"
        )

    for payload in drafts:
        node = make_node(
            node_id=next_node_id(),
            parent_id=None,
            depth=0,
            payload=payload,
        )

        nodes.append(node)

        node_by_id[
            node["node_id"]
        ] = node

    # -------------------------------------------------
    # Stage 2: score roots independently
    # -------------------------------------------------

    for node in list(nodes):
        score_obj = client.chat(
            stage="score_root",
            messages=score_messages(
                request,
                node,
            ),
            temperature=0.2,
            max_tokens=4096,
            node_id=node[
                "node_id"
            ],
        )

        node["score"] = (
            validate_score(
                score_obj
            )
        )

    # -------------------------------------------------
    # Stage 3: best-first expansion
    # -------------------------------------------------

    expansion_trace = []

    for expansion_idx in range(
        expansions
    ):
        eligible = [
            node
            for node in nodes
            if (
                node["depth"]
                < max_depth
            )
            and (
                len(
                    node[
                        "children"
                    ]
                )
                < max_children
            )
            and (
                node.get(
                    "score"
                )
                is not None
            )
        ]

        if not eligible:
            raise RuntimeError(
                "SAKANA_SEARCH_EXHAUSTED"
                f"_AT_EXPANSION_{expansion_idx}"
            )

        parent = max(
            eligible,
            key=lambda node: (
                node_priority(
                    node
                ),
                -int(
                    node[
                        "node_id"
                    ][1:]
                ),
            ),
        )

        alternatives = [
            node
            for node in sorted(
                nodes,
                key=lambda item: (
                    float(
                        (
                            item.get(
                                "score"
                            )
                            or {}
                        ).get(
                            "overall",
                            -1.0,
                        )
                    )
                ),
                reverse=True,
            )
            if (
                node["node_id"]
                != parent[
                    "node_id"
                ]
            )
        ][:3]

        child_obj = client.chat(
            stage="expand",
            messages=expand_messages(
                request,
                parent,
                alternatives,
            ),
            temperature=0.7,
            max_tokens=6144,
            node_id=parent[
                "node_id"
            ],
        )

        child = make_node(
            node_id=next_node_id(),
            parent_id=parent[
                "node_id"
            ],
            depth=(
                parent["depth"]
                + 1
            ),
            payload=child_obj,
        )

        nodes.append(child)

        node_by_id[
            child["node_id"]
        ] = child

        parent[
            "children"
        ].append(
            child["node_id"]
        )

        score_obj = client.chat(
            stage="score_child",
            messages=score_messages(
                request,
                child,
            ),
            temperature=0.2,
            max_tokens=4096,
            node_id=child[
                "node_id"
            ],
        )

        child["score"] = (
            validate_score(
                score_obj
            )
        )

        expansion_trace.append(
            {
                "expansion_index": (
                    expansion_idx
                ),
                "parent_id": (
                    parent[
                        "node_id"
                    ]
                ),
                "child_id": (
                    child[
                        "node_id"
                    ]
                ),
                "parent_priority": (
                    node_priority(
                        parent
                    )
                ),
                "child_score": (
                    child[
                        "score"
                    ][
                        "overall"
                    ]
                ),
            }
        )

        (
            output_dir
            / "tree.partial.json"
        ).write_text(
            json.dumps(
                serialize_tree(
                    nodes
                ),
                indent=2,
            )
            + "\n"
        )

    # -------------------------------------------------
    # Stage 4: final Sakana-style selection
    # -------------------------------------------------

    finalists = sorted(
        nodes,
        key=lambda node: (
            float(
                node[
                    "score"
                ][
                    "overall"
                ]
            ),
            -node["depth"],
        ),
        reverse=True,
    )[:5]

    final_obj = client.chat(
        stage="final_select",
        messages=final_messages(
            request,
            finalists,
        ),
        temperature=0.2,
        max_tokens=4096,
    )

    winner_id = str(
        final_obj.get(
            "winner_id"
        )
        or ""
    ).strip()

    finalist_ids = {
        node["node_id"]
        for node in finalists
    }

    if winner_id not in finalist_ids:
        raise ValueError(
            "SAKANA_FINAL_SELECTOR_"
            "RETURNED_UNKNOWN_NODE="
            f"{winner_id}"
        )

    winner = node_by_id[
        winner_id
    ]

    final_reasoning = str(
        final_obj.get(
            "reasoning"
        )
        or ""
    ).strip()

    if not final_reasoning:
        raise ValueError(
            "SAKANA_FINAL_SELECTOR_"
            "MISSING_REASONING"
        )

    elapsed = (
        time.perf_counter()
        - started_perf
    )

    usage = usage_summary(
        client.telemetry
    )

    nominal_calls = (
        1
        + root_drafts
        + (2 * expansions)
        + 1
    )

    if (
        not usage["acceptance_counts_complete"]
        and usage["acceptance_unknown_calls"] != usage["llm_calls"]
    ):
        raise RuntimeError("SAKANA_MIXED_ACCEPTANCE_METADATA")

    if (
        (
            usage["successful_calls"]
            if usage["acceptance_counts_complete"]
            else usage["llm_calls"]
        )
        != nominal_calls
    ):
        raise RuntimeError(
            "SAKANA_LLM_CALL_GATE_"
            f"EXPECTED_{nominal_calls}"
            f"_GOT_{usage['llm_calls']}"
        )

    if not usage[
        "token_counts_complete"
    ]:
        raise RuntimeError(
            "SAKANA_INCOMPLETE_NATIVE_TOKEN_COUNTS"
        )

    tree_payload = (
        serialize_tree(
            nodes
        )
    )

    (
        output_dir
        / "tree.json"
    ).write_text(
        json.dumps(
            tree_payload,
            indent=2,
        )
        + "\n"
    )

    (
        output_dir
        / "search_trace.json"
    ).write_text(
        json.dumps(
            expansion_trace,
            indent=2,
        )
        + "\n"
    )

    with (
        output_dir
        / "telemetry.jsonl"
    ).open("w") as handle:
        for row in client.telemetry:
            handle.write(
                json.dumps(
                    row
                )
                + "\n"
            )

    structured_hypothesis = {
        "hypothesis_text": (
            winner[
                "hypothesis"
            ]
        ),
        "mechanism": (
            winner[
                "mechanism"
            ]
        ),
        "predicted_outcome": (
            winner[
                "predicted_outcome"
            ]
        ),
        "falsification_test": (
            winner[
                "falsification_test"
            ]
        ),
        "native_citations": [],
        "verified_evidence": [],
        "agent_provenance": [
            {
                "system": (
                    "sakana"
                ),
                "architecture": (
                    ARCHITECTURE
                ),
                "winner_node": (
                    winner_id
                ),
            }
        ],
    }

    result = {
        "system": "sakana",
        "status": "completed",
        "architecture": (
            ARCHITECTURE
        ),
        "backend": (
            "openai_compatible"
        ),
        "model": model,
        "base_url": base_url,
        "mode": request.get(
            "mode"
        ),
        "goal": request.get(
            "goal"
        ),
        "final_hypothesis": (
            winner[
                "hypothesis"
            ]
        ),
        "hypotheses": [
            structured_hypothesis
        ],
        "winner": winner,
        "final_selection_reasoning": (
            final_reasoning
        ),
        "search": {
            "root_drafts": (
                root_drafts
            ),
            "expansions": (
                expansions
            ),
            "nodes_total": (
                len(nodes)
            ),
            "max_depth": (
                max(
                    node["depth"]
                    for node in nodes
                )
            ),
            "finalists": [
                node[
                    "node_id"
                ]
                for node in finalists
            ],
            "winner_id": (
                winner_id
            ),
        },
        "usage": usage,
        "started_unix": (
            started_unix
        ),
        "ended_unix": (
            time.time()
        ),
        "elapsed_seconds": (
            elapsed
        ),
        "provenance": {
            "upstream_repo": (
                UPSTREAM_REPO
            ),
            "upstream_revision": (
                UPSTREAM_REVISION
            ),
            "adaptation": (
                "hypothesis_only_best_first_tree_search"
            ),
            "upstream_runtime_import": (
                False
            ),
            "arbitrary_code_execution": (
                "disabled"
            ),
            "experiment_subprocess_execution": (
                "disabled"
            ),
            "autonomous_package_installation": (
                "disabled"
            ),
            "external_retrieval": (
                "disabled"
                if request.get(
                    "mode"
                )
                == "baseline"
                else "request_supplied_evidence_only"
            ),
            "paper_writeup": (
                "disabled"
            ),
            "citation_gathering": (
                "disabled"
            ),
            "root_drafts": (
                root_drafts
            ),
            "expansion_steps": (
                expansions
            ),
            "nominal_llm_calls": (
                nominal_calls
            ),
            "generation_seed": (
                SEED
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


def dry_run_contract(
    *,
    root_drafts: int = (
        DEFAULT_ROOT_DRAFTS
    ),
    expansions: int = (
        DEFAULT_EXPANSIONS
    ),
    max_depth: int = (
        DEFAULT_MAX_DEPTH
    ),
    max_children: int = (
        DEFAULT_MAX_CHILDREN
    ),
) -> dict[str, Any]:
    nominal_calls = (
        1
        + root_drafts
        + (2 * expansions)
        + 1
    )

    return {
        "architecture": (
            ARCHITECTURE
        ),
        "upstream_revision": (
            UPSTREAM_REVISION
        ),
        "root_drafts": (
            root_drafts
        ),
        "expansions": (
            expansions
        ),
        "max_depth": (
            max_depth
        ),
        "max_children": (
            max_children
        ),
        "nominal_llm_calls": (
            nominal_calls
        ),
        "stages": {
            "draft_roots": 1,
            "score_roots": (
                root_drafts
            ),
            "expand": (
                expansions
            ),
            "score_children": (
                expansions
            ),
            "final_select": 1,
        },
        "code_execution": False,
        "external_retrieval": False,
        "upstream_runtime_import": (
            False
        ),
    }
