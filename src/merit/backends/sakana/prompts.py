from __future__ import annotations

import json
from typing import Any


DRAFT_SYSTEM = """You are an expert scientific researcher participating in a
best-first scientific hypothesis search.

Generate distinct research hypotheses that directly address the scientist's
goal.

Each hypothesis must be:
- scientifically plausible,
- mechanistically explicit where appropriate,
- specific,
- falsifiable,
- experimentally or computationally testable,
- meaningfully different from the other hypotheses,
- grounded only in information supplied in the prompt.

Do not claim to have searched external literature unless evidence was
explicitly supplied.
Do not invent citations.
Return JSON only.
"""


SCORE_SYSTEM = """You are the scientific evaluation component of a best-first
hypothesis search.

Evaluate ONE scientific hypothesis against the supplied research goal.

Score scientific merit rather than writing style.

Assess:
- grounding
- plausibility
- mechanism quality
- specificity
- falsifiability
- novelty balanced with plausibility
- experimental value

Return JSON only.
"""


EXPAND_SYSTEM = """You are the hypothesis-refinement component of a best-first
scientific search.

Given one selected parent hypothesis, improve it into ONE child hypothesis.

The child must:
- preserve scientifically useful parts of the parent,
- directly address the evaluator critique,
- become more specific or mechanistically informative,
- remain falsifiable,
- remain scientifically plausible,
- differ materially from both its parent and competing hypotheses.

Do not merely rewrite the wording.
Do not introduce external citations or claim external retrieval.
Return JSON only.
"""


FINAL_SYSTEM = """You are the final scientific selector in a hypothesis
best-first tree search.

Select exactly ONE existing node from the supplied finalists.

Do not create a new hypothesis.
Judge scientific merit, plausibility, specificity, falsifiability,
mechanistic value, and experimental usefulness.

Return JSON only.
"""


def context_block(
    request: dict[str, Any],
) -> str:
    goal = str(
        request.get("goal") or ""
    ).strip()

    if not goal:
        raise ValueError(
            "REQUEST_GOAL_IS_EMPTY"
        )

    mode = str(
        request.get("mode") or "baseline"
    )

    use_mesh = bool(
        request.get("use_mesh")
    )

    metadata = (
        request.get("metadata")
        or {}
    )

    evidence = metadata.get(
        "evidence_pack"
    )

    if mode == "baseline":
        if use_mesh:
            raise ValueError(
                "BASELINE_MODE_CANNOT_USE_MESH"
            )

        if evidence:
            raise ValueError(
                "BASELINE_MODE_CANNOT_RECEIVE_EVIDENCE_PACK"
            )

    parts = [
        "RESEARCH GOAL",
        goal,
    ]

    constraints = (
        request.get("constraints")
        or []
    )

    if constraints:
        parts.extend(
            [
                "",
                "CONSTRAINTS",
                *[
                    f"- {item}"
                    for item in constraints
                ],
            ]
        )

    cutoff = request.get(
        "cutoff_year"
    )

    if cutoff is not None:
        parts.extend(
            [
                "",
                "EVIDENCE CUTOFF",
                str(cutoff),
            ]
        )

    parts.extend(
        [
            "",
            "MODE",
            mode,
        ]
    )

    if evidence:
        parts.extend(
            [
                "",
                "SUPPLIED EVIDENCE PACK",
                json.dumps(
                    evidence,
                    indent=2,
                    ensure_ascii=False,
                ),
            ]
        )
    else:
        parts.extend(
            [
                "",
                "SUPPLIED EVIDENCE PACK",
                "None.",
            ]
        )

    return "\n".join(parts)


def draft_messages(
    request: dict[str, Any],
    n_drafts: int,
) -> list[dict[str, str]]:
    context = context_block(
        request
    )

    prompt = f"""{context}

Generate exactly {n_drafts} substantially different root hypotheses.

Return exactly:

{{
  "drafts": [
    {{
      "title": "short descriptive title",
      "hypothesis": "specific scientific hypothesis",
      "mechanism": "proposed mechanism or causal explanation",
      "predicted_outcome": "observable prediction",
      "falsification_test": "what observation would falsify it",
      "rationale": "why this hypothesis is worth testing"
    }}
  ]
}}
"""

    return [
        {
            "role": "system",
            "content": DRAFT_SYSTEM,
        },
        {
            "role": "user",
            "content": prompt,
        },
    ]


def score_messages(
    request: dict[str, Any],
    node: dict[str, Any],
) -> list[dict[str, str]]:
    context = context_block(
        request
    )

    hypothesis = json.dumps(
        {
            "title": node["title"],
            "hypothesis": node["hypothesis"],
            "mechanism": node["mechanism"],
            "predicted_outcome": (
                node["predicted_outcome"]
            ),
            "falsification_test": (
                node["falsification_test"]
            ),
            "rationale": node["rationale"],
        },
        indent=2,
        ensure_ascii=False,
    )

    prompt = f"""{context}

CANDIDATE HYPOTHESIS
{hypothesis}

Return exactly:

{{
  "grounding": 0.0,
  "plausibility": 0.0,
  "mechanism": 0.0,
  "specificity": 0.0,
  "falsifiability": 0.0,
  "novelty": 0.0,
  "experimental_value": 0.0,
  "overall": 0.0,
  "critique": "most important scientific weakness or improvement opportunity"
}}

Every numeric score must be between 0 and 10.
"""

    return [
        {
            "role": "system",
            "content": SCORE_SYSTEM,
        },
        {
            "role": "user",
            "content": prompt,
        },
    ]


def expand_messages(
    request: dict[str, Any],
    parent: dict[str, Any],
    alternatives: list[dict[str, Any]],
) -> list[dict[str, str]]:
    context = context_block(
        request
    )

    parent_payload = {
        "node_id": parent["node_id"],
        "title": parent["title"],
        "hypothesis": parent["hypothesis"],
        "mechanism": parent["mechanism"],
        "predicted_outcome": (
            parent["predicted_outcome"]
        ),
        "falsification_test": (
            parent["falsification_test"]
        ),
        "rationale": parent["rationale"],
        "scientific_score": parent["score"],
    }

    alternatives_payload = [
        {
            "node_id": node["node_id"],
            "hypothesis": node["hypothesis"],
            "overall": (
                node.get("score", {})
                .get("overall")
            ),
        }
        for node in alternatives
    ]

    prompt = f"""{context}

SELECTED PARENT
{json.dumps(parent_payload, indent=2, ensure_ascii=False)}

OTHER STRONG NODES
{json.dumps(alternatives_payload, indent=2, ensure_ascii=False)}

Produce ONE scientifically improved child.

Return exactly:

{{
  "title": "short descriptive title",
  "hypothesis": "specific scientific hypothesis",
  "mechanism": "proposed mechanism or causal explanation",
  "predicted_outcome": "observable prediction",
  "falsification_test": "what observation would falsify it",
  "rationale": "why this refinement is scientifically stronger",
  "change_summary": "what substantive scientific change was made"
}}
"""

    return [
        {
            "role": "system",
            "content": EXPAND_SYSTEM,
        },
        {
            "role": "user",
            "content": prompt,
        },
    ]


def final_messages(
    request: dict[str, Any],
    finalists: list[dict[str, Any]],
) -> list[dict[str, str]]:
    context = context_block(
        request
    )

    payload = []

    for node in finalists:
        payload.append(
            {
                "node_id": node["node_id"],
                "title": node["title"],
                "hypothesis": (
                    node["hypothesis"]
                ),
                "mechanism": (
                    node["mechanism"]
                ),
                "predicted_outcome": (
                    node["predicted_outcome"]
                ),
                "falsification_test": (
                    node["falsification_test"]
                ),
                "score": node["score"],
            }
        )

    prompt = f"""{context}

FINALISTS
{json.dumps(payload, indent=2, ensure_ascii=False)}

Choose exactly one EXISTING node_id.

Return exactly:

{{
  "winner_id": "node id",
  "reasoning": "scientific reason this finalist is strongest"
}}
"""

    return [
        {
            "role": "system",
            "content": FINAL_SYSTEM,
        },
        {
            "role": "user",
            "content": prompt,
        },
    ]
