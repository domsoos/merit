from __future__ import annotations

import json
import re
from typing import Any, Callable


ChatFn = Callable[..., dict[str, Any]]

SCHEMA_VERSION = "mesh-evidence-review-v1"

VALID_ROLES = {
    "Significant",
    "Inferential",
    "Background",
    "Reject-Unclear",
}

VALID_STANCES = {
    "supports",
    "contradicts",
    "constrains",
    "background",
    "unclear",
}

VALID_EVIDENCE_LEVELS = {
    "title_only",
    "abstract",
    "full_text",
}


EVIDENCE_SYSTEM = """
You are the EvidenceReviewer for MESH.

You receive:
1. one explicit scientific claim or hypothesis,
2. real scholarly paper records retrieved independently from the
   generation process.

Your task is to determine what each supplied paper is actually allowed
to count as evidence for.

You are NOT generating literature.
You are NOT finding additional papers.
You are NOT judging papers that were not supplied.

Evidence role definitions:

Significant:
The supplied paper provides direct scientific evidence that materially
supports, contradicts, or constrains a central part of the claim.

Inferential:
The paper does not directly establish the claim, but provides a
scientifically defensible mechanism, relationship, measurement, or
result from which part of the claim can reasonably be inferred.

Background:
The paper is relevant context, prior art, methods background, or domain
knowledge, but does not materially establish the claim.

Reject-Unclear:
The supplied title/abstract/full-text evidence is insufficient,
irrelevant, ambiguous, or too weak to count as scientific grounding for
the claim.

Important rules:

- Use only the supplied paper content.
- Never invent a result, experiment, quotation, author, citation, DOI,
  or conclusion.
- Do not assume that a paper supports a claim merely because its title
  or topic is similar.
- Distinguish support from contradiction and constraint.
- An abstract-level record is abstract-level evidence only.
- Do not describe an abstract as though the full paper was reviewed.
- If the evidence is too weak or ambiguous, use Reject-Unclear.
- A paper can be relevant yet still be only Background.
- Return only work IDs that were supplied.
- Prefer conservative classification over overstating support.

Multi-aspect scientific claims:
- The scientist's claim may contain multiple independent criteria or
  subclaims that are expected to require complementary papers.
- DO NOT require one paper to establish every criterion in the claim.
- Evaluate each paper only for the specific claim aspects that its supplied
  title/abstract/full text actually supports, contradicts, or constrains.
- A paper that directly and quantitatively establishes one important
  criterion may be Significant even when it says nothing about the other
  criteria.
- A paper that establishes a scientifically useful mechanism, relationship,
  or partial measurement may be Inferential even when additional evidence is
  required elsewhere.
- Missing unrelated criteria should be recorded in limitations, but their
  absence must not by itself make otherwise valid evidence Reject-Unclear.

Confidence semantics:
- confidence is your confidence that the assigned evidence role, stance, and
  supported_claim_aspects are correct given the supplied paper content.
- confidence is NOT the probability that the entire scientist claim is true.
- confidence is NOT the fraction of all claim criteria covered by the paper.
- If an abstract clearly reports a quantitative result relevant to one claim
  aspect, confidence in that supported aspect may be high even when the paper
  covers only one part of a larger multi-property claim.
- Keep evidence_level honest: abstract evidence remains abstract evidence and
  should not be described as full-text verification.

Return JSON only.
""".strip()


def _extract_json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value

    if value is None:
        raise ValueError(
            "EVIDENCE_REVIEW_EMPTY_RESPONSE"
        )

    text = str(value).strip()

    if not text:
        raise ValueError(
            "EVIDENCE_REVIEW_EMPTY_RESPONSE"
        )

    try:
        parsed = json.loads(text)

        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    match = re.search(
        r"\{.*\}",
        text,
        flags=re.DOTALL,
    )

    if not match:
        raise ValueError(
            "EVIDENCE_REVIEW_JSON_NOT_FOUND"
        )

    parsed = json.loads(
        match.group(0)
    )

    if not isinstance(parsed, dict):
        raise ValueError(
            "EVIDENCE_REVIEW_JSON_NOT_OBJECT"
        )

    return parsed


def _bounded_float(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = 0.0

    return max(
        0.0,
        min(1.0, number),
    )


def _unique_strings(
    values: Any,
    *,
    limit: int,
) -> list[str]:
    if not isinstance(values, list):
        return []

    output: list[str] = []
    seen: set[str] = set()

    for value in values:
        text = str(value or "").strip()

        if not text:
            continue

        key = text.casefold()

        if key in seen:
            continue

        seen.add(key)
        output.append(text)

        if len(output) >= limit:
            break

    return output


def evidence_level_for_paper(
    paper: dict[str, Any],
) -> str:
    if bool(
        paper.get("fulltext_reviewed")
    ):
        return "full_text"

    if str(
        paper.get("abstract") or ""
    ).strip():
        return "abstract"

    return "title_only"


def evidence_candidate_view(
    papers: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []

    for paper in papers:
        output.append(
            {
                "work_id":
                    paper.get("work_id"),
                "doi":
                    paper.get("doi"),
                "title":
                    paper.get("title"),
                "abstract":
                    paper.get("abstract"),
                "publication_date":
                    paper.get(
                        "publication_date"
                    ),
                "work_type":
                    paper.get("work_type"),
                "source_name":
                    paper.get("source_name"),
                "keywords":
                    list(
                        paper.get(
                            "keywords"
                        )
                        or []
                    )[:20],
                "evidence_level":
                    evidence_level_for_paper(
                        paper
                    ),
                "semantic_score":
                    (
                        paper.get(
                            "retrieval",
                            {},
                        ).get(
                            "semantic_score"
                        )
                        if isinstance(
                            paper.get(
                                "retrieval"
                            ),
                            dict,
                        )
                        else None
                    ),
            }
        )

    return output


def normalize_evidence_review(
    value: dict[str, Any],
    *,
    papers: list[dict[str, Any]],
) -> dict[str, Any]:
    paper_by_id = {
        int(paper["work_id"]): paper
        for paper in papers
    }

    reviews_raw = (
        value.get("reviews")
        or []
    )

    if not isinstance(
        reviews_raw,
        list,
    ):
        reviews_raw = []

    reviews: list[
        dict[str, Any]
    ] = []

    seen: set[int] = set()

    for item in reviews_raw:
        if not isinstance(item, dict):
            continue

        try:
            work_id = int(
                item.get("work_id")
            )
        except (TypeError, ValueError):
            continue

        # Never permit the model to create evidence records for
        # papers that were not actually supplied.
        if work_id not in paper_by_id:
            continue

        if work_id in seen:
            continue

        seen.add(work_id)

        role = str(
            item.get("role")
            or "Reject-Unclear"
        ).strip()

        if role not in VALID_ROLES:
            role = "Reject-Unclear"

        stance = str(
            item.get("stance")
            or "unclear"
        ).strip().casefold()

        if stance not in VALID_STANCES:
            stance = "unclear"

        source_paper = (
            paper_by_id[work_id]
        )

        evidence_level = (
            evidence_level_for_paper(
                source_paper
            )
        )

        reviews.append(
            {
                "work_id":
                    work_id,
                "doi":
                    source_paper.get("doi"),
                "title":
                    source_paper.get("title"),
                "role":
                    role,
                "stance":
                    stance,
                "confidence":
                    _bounded_float(
                        item.get(
                            "confidence"
                        )
                    ),
                "evidence_level":
                    evidence_level,
                "supported_claim_aspects":
                    _unique_strings(
                        item.get(
                            "supported_claim_aspects"
                        )
                        or [],
                        limit=8,
                    ),
                "limitations":
                    _unique_strings(
                        item.get(
                            "limitations"
                        )
                        or [],
                        limit=8,
                    ),
                "rationale":
                    str(
                        item.get(
                            "rationale"
                        )
                        or ""
                    ).strip(),
            }
        )

    return {
        "schema":
            SCHEMA_VERSION,
        "claim":
            str(
                value.get("claim")
                or ""
            ).strip(),
        "reviews":
            reviews,
    }


def review_evidence(
    *,
    claim: str,
    papers: list[dict[str, Any]],
    chat_fn: ChatFn,
    seed: int = 701,
) -> dict[str, Any]:
    claim = str(claim).strip()

    if not claim:
        raise ValueError(
            "EVIDENCE_REVIEW_EMPTY_CLAIM"
        )

    if not papers:
        raise ValueError(
            "EVIDENCE_REVIEW_NO_PAPERS"
        )

    candidates = evidence_candidate_view(
        papers
    )

    prompt = f"""
SCIENTIFIC CLAIM OR HYPOTHESIS

{claim}

INDEPENDENTLY RETRIEVED REAL PAPER RECORDS

{json.dumps(candidates, indent=2, ensure_ascii=False)}

Return exactly one JSON object:

{{
  "claim": "{claim}",
  "reviews": [
    {{
      "work_id": 123,
      "role": "Significant",
      "stance": "supports",
      "confidence": 0.0,
      "supported_claim_aspects": [
        "..."
      ],
      "limitations": [
        "..."
      ],
      "rationale": "..."
    }}
  ]
}}

Allowed role values:
- Significant
- Inferential
- Background
- Reject-Unclear

Allowed stance values:
- supports
- contradicts
- constrains
- background
- unclear

Requirements:
- Review only supplied work IDs.
- Classify each paper conservatively.
- Do not treat topical similarity alone as scientific support.
- Do not invent evidence absent from the supplied content.
- Be explicit about limitations.
""".strip()

    raw = chat_fn(
        system_prompt=EVIDENCE_SYSTEM,
        user_prompt=prompt,
        seed=seed,
        max_tokens=3500,
        temperature=0.0,
    )

    parsed = _extract_json(raw)

    if not parsed.get("claim"):
        parsed["claim"] = claim

    return normalize_evidence_review(
        parsed,
        papers=papers,
    )


def accepted_evidence(
    review: dict[str, Any],
    *,
    min_confidence: float = 0.55,
    include_background: bool = True,
) -> list[dict[str, Any]]:
    accepted_roles = {
        "Significant",
        "Inferential",
    }

    if include_background:
        accepted_roles.add(
            "Background"
        )

    output = []

    for item in (
        review.get("reviews")
        or []
    ):
        if (
            item.get("role")
            not in accepted_roles
        ):
            continue

        if _bounded_float(
            item.get("confidence")
        ) < min_confidence:
            continue

        output.append(item)

    return output
