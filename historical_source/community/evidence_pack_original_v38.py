from __future__ import annotations

from typing import Any


SCHEMA_VERSION = "mesh-evidence-pack-v1"


def build_evidence_pack(
    *,
    claim: str,
    papers: list[dict[str, Any]],
    evidence_review: dict[str, Any],
    min_confidence: float = 0.55,
    include_background: bool = True,
) -> dict[str, Any]:
    claim = str(claim).strip()

    if not claim:
        raise ValueError(
            "EVIDENCE_PACK_EMPTY_CLAIM"
        )

    paper_by_id = {
        int(paper["work_id"]): paper
        for paper in papers
    }

    accepted_roles = {
        "Significant",
        "Inferential",
    }

    if include_background:
        accepted_roles.add(
            "Background"
        )

    entries: list[
        dict[str, Any]
    ] = []

    for review in (
        evidence_review.get(
            "reviews"
        )
        or []
    ):
        if not isinstance(
            review,
            dict,
        ):
            continue

        try:
            work_id = int(
                review.get("work_id")
            )
        except (
            TypeError,
            ValueError,
        ):
            continue

        paper = paper_by_id.get(
            work_id
        )

        if paper is None:
            continue

        role = str(
            review.get("role")
            or ""
        )

        if role not in accepted_roles:
            continue

        try:
            confidence = float(
                review.get(
                    "confidence"
                )
                or 0.0
            )
        except (
            TypeError,
            ValueError,
        ):
            confidence = 0.0

        if confidence < min_confidence:
            continue

        retrieval = (
            paper.get("retrieval")
            if isinstance(
                paper.get(
                    "retrieval"
                ),
                dict,
            )
            else {}
        )

        entries.append(
            {
                "work_id": work_id,
                "doi":
                    paper.get("doi"),
                "title":
                    paper.get("title"),
                "abstract":
                    paper.get(
                        "abstract"
                    ),
                "publication_date":
                    paper.get(
                        "publication_date"
                    ),
                "publication_year":
                    paper.get(
                        "publication_year"
                    ),
                "work_type":
                    paper.get(
                        "work_type"
                    ),
                "source_name":
                    paper.get(
                        "source_name"
                    ),
                "keywords":
                    paper.get(
                        "keywords"
                    )
                    or [],
                "matched_topics":
                    paper.get(
                        "matched_topics"
                    )
                    or [],
                "evidence": {
                    "role":
                        role,
                    "stance":
                        review.get(
                            "stance"
                        ),
                    "confidence":
                        confidence,
                    "evidence_level":
                        review.get(
                            "evidence_level"
                        ),
                    "supported_claim_aspects":
                        review.get(
                            "supported_claim_aspects"
                        )
                        or [],
                    "limitations":
                        review.get(
                            "limitations"
                        )
                        or [],
                    "rationale":
                        review.get(
                            "rationale"
                        ),
                },
                "retrieval": {
                    "semantic_score":
                        retrieval.get(
                            "semantic_score"
                        ),
                    "semantic_policy":
                        retrieval.get(
                            "semantic_policy"
                        ),
                    "semantic_backend":
                        retrieval.get(
                            "semantic_backend"
                        ),
                    "rrf_score":
                        retrieval.get(
                            "rrf_score"
                        ),
                    "exact_anchor_hits":
                        retrieval.get(
                            "exact_anchor_hits"
                        )
                        or [],
                    "queries":
                        retrieval.get(
                            "queries"
                        )
                        or [],
                },
                "access": {
                    "is_oa":
                        paper.get(
                            "is_oa"
                        ),
                    "oa_status":
                        paper.get(
                            "oa_status"
                        ),
                    "oa_landing_page_url":
                        paper.get(
                            "oa_landing_page_url"
                        ),
                    "oa_pdf_url":
                        paper.get(
                            "oa_pdf_url"
                        ),
                    "has_fulltext":
                        paper.get(
                            "has_fulltext"
                        ),
                    "has_pdf_content":
                        paper.get(
                            "has_pdf_content"
                        ),
                    "has_grobid_xml":
                        paper.get(
                            "has_grobid_xml"
                        ),
                },
            }
        )

    return {
        "schema":
            SCHEMA_VERSION,
        "claim":
            claim,
        "review_schema":
            evidence_review.get(
                "schema"
            ),
        "min_confidence":
            min_confidence,
        "include_background":
            include_background,
        "paper_count":
            len(entries),
        "papers":
            entries,
    }
