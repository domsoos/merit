from __future__ import annotations

import json
from typing import Any


GENERATION_SYSTEM = """You are an expert scientific researcher.

Generate five distinct, high-quality research hypotheses using ONLY the
research goal, constraints, and evidence supplied by the scientist.

The candidates must explore meaningfully different mechanistic or conceptual
explanations rather than superficial rephrasings.

Every hypothesis must be:
- scientifically grounded in the supplied information,
- specific,
- mechanistically or causally explicit where appropriate,
- testable or falsifiable,
- directly relevant to the research goal,
- novel while remaining plausible.

Do not claim to have searched literature unless literature evidence was
explicitly supplied in the request.
Do not invent citations.
Return exactly one valid JSON object and nothing else.
"""


RANKING_SYSTEM = """You are an expert scientific review committee member.

Compare two candidate research hypotheses addressing the same research goal.

Judge strictly on scientific merit, not writing style.

Prioritize:
1. grounding in the supplied scientific context,
2. mechanistic and logical plausibility,
3. specificity,
4. falsifiability and testability,
5. direct relevance to the research goal,
6. scientific novelty balanced against plausibility,
7. potential to motivate a meaningful experiment or observation.

Choose exactly one winner.
"""


RANKING_FORMAT = r"""
{
  "Analysis": "Detailed scientific comparison of the two candidates.",
  "Reasoning": "Why the selected winner is scientifically stronger.",
  "Winner": "(candidate_name, candidate_id)",
  "Loser": "(candidate_name, candidate_id)"
}
"""


def build_generation_prompt(request: dict[str, Any]) -> str:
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

    cutoff = request.get("cutoff_year")
    if cutoff is not None:
        parts.extend(
            [
                "",
                "EVIDENCE CUTOFF YEAR",
                str(cutoff),
            ]
        )

    metadata = request.get("metadata") or {}
    evidence = metadata.get("evidence_pack")

    if evidence:
        parts.extend(
            [
                "",
                "SUPPLIED SCIENTIFIC EVIDENCE",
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
                "SUPPLIED SCIENTIFIC EVIDENCE",
                "None. Do not imply that external retrieval was performed.",
            ]
        )

    parts.extend(
        [
            "",
            "Generate EXACTLY five distinct candidate hypotheses.",
            "",
            "Return JSON with this exact shape:",
            """
{
  "candidates": [
    {
      "title": "short descriptive title",
      "hypothesis": "specific testable scientific hypothesis",
      "reasoning": "scientific reasoning supporting the hypothesis"
    }
  ]
}
""".strip(),
            "",
            "The candidates array MUST contain exactly five objects.",
        ]
    )

    return "\n".join(parts)
