from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import Any


DEFAULT_MESH_SRC = (
    "/pscratch/sd/d/domsoos/mesh/code/"
    "mesh-paper-grounding/src/researchbench_phase2"
)

DEFAULT_OPENAI_BASE_URL = "http://127.0.0.1:8000/v1"
DEFAULT_MODEL = "muse-glimmer"

INTERACTIVE_REVIEW_TOP_K = 3
INTERACTIVE_REVIEW_MAX_TOKENS = 3000
DEFAULT_MIN_CONFIDENCE = 0.55


def _load_mesh_evidence_api():
    mesh_src = os.environ.get(
        "MERIT_MESH_PAPER_SRC",
        DEFAULT_MESH_SRC,
    )

    if mesh_src not in sys.path:
        sys.path.insert(0, mesh_src)

    from rbh.evidence_review import review_evidence
    from rbh.evidence_pack import build_evidence_pack

    return review_evidence, build_evidence_pack


def _make_glimmer_chat_fn(
    *,
    run_dir: Path | None = None,
):
    base_url = os.environ.get(
        "MERIT_OPENAI_BASE_URL",
        DEFAULT_OPENAI_BASE_URL,
    ).rstrip("/")

    model = os.environ.get(
        "MERIT_OPENAI_MODEL",
        DEFAULT_MODEL,
    )

    call_counter = 0

    def chat_fn(
        *,
        system_prompt: str,
        user_prompt: str,
        seed: int,
        max_tokens: int,
        temperature: float,
        **_: Any,
    ) -> str:
        nonlocal call_counter
        call_counter += 1

        # MESH currently requests 3500 tokens for the generic
        # EvidenceReviewer. Interactive MERIT reviews only the top
        # three papers, so cap output for latency and JSON robustness.
        # Structured planner/router/reviewer calls need enough room
        # to actually emit their JSON after model reasoning.
        bounded_max_tokens = max(
            int(max_tokens),
            4000,
        )

        payload = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Reasoning strength: low.\n\n"
                        + system_prompt
                    ),
                },
                {
                    "role": "user",
                    "content": user_prompt,
                },
            ],
            "temperature": float(temperature),
            "max_tokens": bounded_max_tokens,
            "seed": int(seed),
            "response_format": {
                "type": "json_object",
            },
        }

        request = urllib.request.Request(
            base_url + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
            },
            method="POST",
        )

        with urllib.request.urlopen(
            request,
            timeout=300,
        ) as response:
            result = json.loads(
                response.read().decode("utf-8")
            )

        choice = result["choices"][0]
        content = str(
            choice["message"]["content"]
        )

        if run_dir is not None:
            run_dir.mkdir(
                parents=True,
                exist_ok=True,
            )

            (
                run_dir
                / f"evidence_reviewer_raw_{call_counter:02d}.txt"
            ).write_text(
                content,
                encoding="utf-8",
            )

            (
                run_dir
                / f"evidence_reviewer_meta_{call_counter:02d}.json"
            ).write_text(
                json.dumps(
                    {
                        "finish_reason":
                            choice.get("finish_reason"),
                        "characters":
                            len(content),
                        "requested_max_tokens":
                            int(max_tokens),
                        "effective_max_tokens":
                            bounded_max_tokens,
                        "usage":
                            result.get("usage"),
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

        return content

    return chat_fn


def review_and_build_evidence_pack(
    *,
    claim: str,
    papers: list[dict[str, Any]],
    run_dir: str | Path | None = None,
    top_k: int = INTERACTIVE_REVIEW_TOP_K,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
) -> dict[str, Any]:
    """
    Interactive MERIT paper-evidence gate.

    Retrieval/reranking may produce many candidates, but the live
    EvidenceReviewer sees only the highest-ranked papers to bound
    latency. MESH's normalizer remains the authority for validation
    and its EvidencePack remains the agent-facing artifact.
    """

    claim = str(claim).strip()

    if not claim:
        raise ValueError(
            "MERIT_PAPER_GROUNDING_EMPTY_CLAIM"
        )

    if not papers:
        return {
            "schema":
                "merit-paper-grounding-v1",
            "status":
                "insufficient_retrieved_evidence",
            "claim":
                claim,
            "retrieved_paper_count":
                0,
            "reviewed_paper_count":
                0,
            "accepted_paper_count":
                0,
            "evidence_pack":
                None,
            "papers":
                [],
        }

    review_evidence, build_evidence_pack = (
        _load_mesh_evidence_api()
    )

    review_papers = list(
        papers[: max(1, int(top_k))]
    )

    output_dir = (
        Path(run_dir)
        if run_dir is not None
        else None
    )

    chat_fn = _make_glimmer_chat_fn(
        run_dir=output_dir,
    )

    review = review_evidence(
        claim=claim,
        papers=review_papers,
        chat_fn=chat_fn,
        seed=702,
    )

    pack = build_evidence_pack(
        claim=claim,
        papers=review_papers,
        evidence_review=review,
        min_confidence=float(min_confidence),
        include_background=True,
    )

    accepted_papers = list(
        pack.get("papers")
        or []
    )

    status = (
        "complete"
        if accepted_papers
        else "insufficient_supported_evidence"
    )

    result = {
        "schema":
            "merit-paper-grounding-v1",
        "status":
            status,
        "claim":
            claim,
        "retrieved_paper_count":
            len(papers),
        "reviewed_paper_count":
            len(review_papers),
        "accepted_paper_count":
            len(accepted_papers),
        "review_top_k":
            int(top_k),
        "review_max_tokens":
            INTERACTIVE_REVIEW_MAX_TOKENS,
        "min_confidence":
            float(min_confidence),
        "review":
            review,
        "evidence_pack":
            pack,
        "papers":
            accepted_papers,
        "provenance": {
            "retrieval_order":
                "upstream_semantic_rank",
            "review_model":
                os.environ.get(
                    "MERIT_OPENAI_MODEL",
                    DEFAULT_MODEL,
                ),
            "review_policy":
                "top-k-conservative",
        },
    }

    if output_dir is not None:
        output_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        (
            output_dir
            / "paper_grounding_result.json"
        ).write_text(
            json.dumps(
                result,
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

    return result
