from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from merit.tools.paper_grounding import (
    _load_mesh_evidence_api,
    _make_glimmer_chat_fn,
)

PSCRATCH = Path(os.environ.get("PSCRATCH", "/pscratch/sd/d/domsoos"))

MESH_ROOT = PSCRATCH / "mesh"
MESH_REPO = MESH_ROOT / "code" / "mesh-paper-grounding"
MESH_SRC = MESH_REPO / "src" / "researchbench_phase2"

DERIVED = MESH_ROOT / "data" / "openalex" / "derived"
ROUTER = DERIVED / "mesh_graph_router_v1" / "router.duckdb"
CATALOG = DERIVED / "topic_paper_catalog_v1" / "rank-*.parquet"

LIT_PY = MESH_ROOT / "envs" / "literature-service-v0" / "bin" / "python"
LIT_SERVICE = MESH_SRC / "scripts" / "61_mesh_literature_service.py"
CATALOG_SCRIPT = MESH_SRC / "scripts" / "68_search_topic_paper_catalog.py"

QWEN_PY = PSCRATCH / "mosaic" / "envs" / "glimmer-vllm" / "bin" / "python"
QWEN_MODEL = MESH_ROOT / "models" / "Qwen3-Embedding-4B"
QWEN_EXTRA = MESH_ROOT / "qwen-python-packages"
QWEN_RUNNER = (
    Path.home()
    / "merit"
    / "services"
    / "public_gateway"
    / "qwen_rerank_local.py"
)

if str(MESH_SRC) not in sys.path:
    sys.path.insert(0, str(MESH_SRC))

from rbh.planning import plan_scientific_query
from rbh.route_review import review_route, require_accepted_route


def _run(cmd: list[str], *, env: dict[str, str] | None = None) -> None:
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            "LIVE_GROUNDING_SUBPROCESS_FAILED\n"
            f"CMD={' '.join(cmd)}\n"
            f"RC={proc.returncode}\n"
            f"STDOUT={proc.stdout}\n"
            f"STDERR={proc.stderr}"
        )


def _search_topics(query: str, output: Path, limit: int = 8) -> dict[str, Any]:
    _run([
        str(LIT_PY),
        str(LIT_SERVICE),
        "search-topics",
        "--derived-root",
        str(DERIVED),
        "--router-db",
        str(ROUTER),
        "--query",
        query,
        "--limit",
        str(limit),
        "--output",
        str(output),
    ])
    return json.loads(output.read_text(encoding="utf-8"))


def _collect_topic_candidates(
    plan: dict[str, Any],
    run_dir: Path,
) -> list[dict[str, Any]]:
    candidates: dict[int, dict[str, Any]] = {}

    queries = list(plan.get("topic_queries") or [])[:6]

    for i, query in enumerate(queries, 1):
        payload = _search_topics(
            str(query),
            run_dir / f"topic_search_{i:02d}.json",
            limit=8,
        )

        rows = list(
            payload.get("topics")
            or payload.get("candidates")
            or []
        )

        for row in rows:
            tid = row.get("topic_id")
            if tid is None:
                continue

            tid = int(tid)

            if tid not in candidates:
                enriched = dict(row)
                enriched["retrieval_queries"] = [str(query)]
                candidates[tid] = enriched
            else:
                candidates[tid].setdefault(
                    "retrieval_queries", []
                ).append(str(query))

    return list(candidates.values())[:40]


from merit.telemetry import update_status



def _paper_identity(
    paper: dict[str, Any],
) -> str:
    for key in (
        "work_id",
        "doi",
        "title",
    ):
        value = str(
            paper.get(key)
            or ""
        ).strip()

        if value:
            return (
                f"{key}:{value}"
            )

    return repr(
        sorted(
            paper.items()
        )
    )


def _year_bound(
    value: str | int | None,
) -> int | None:
    if value is None:
        return None

    if isinstance(value, int):
        return value

    text = str(value).strip()

    if not text:
        return None

    prefix = text[:4]

    if not prefix.isdigit():
        raise ValueError(
            f"INVALID_YEAR_BOUND={value}"
        )

    return int(prefix)


def _publication_year(
    paper: dict[str, Any],
) -> int | None:
    value = paper.get(
        "publication_year"
    )

    if value not in (
        None,
        "",
    ):
        try:
            return int(value)
        except (
            TypeError,
            ValueError,
        ):
            pass

    date_value = str(
        paper.get(
            "publication_date"
        )
        or ""
    ).strip()

    if (
        len(date_value) >= 4
        and date_value[:4].isdigit()
    ):
        return int(
            date_value[:4]
        )

    return None


def _select_review_candidates(
    papers: list[dict[str, Any]],
    *,
    limit: int,
    recent_fraction: float | None,
    recent_since: str | int | None,
    recent_until: str | int | None,
) -> tuple[
    list[dict[str, Any]],
    dict[str, Any],
]:
    budget = min(
        max(
            1,
            int(limit),
        ),
        len(papers),
    )

    if (
        recent_fraction
        is None
    ):
        selected = list(
            papers[:budget]
        )

        return selected, {
            "policy":
                "qwen_rank_only",
            "budget":
                budget,
            "recent_fraction":
                None,
            "recent_since":
                None,
            "recent_until":
                None,
            "selected_recent":
                None,
            "selected_unrestricted":
                None,
        }

    fraction = float(
        recent_fraction
    )

    if not (
        0.0
        <= fraction
        <= 1.0
    ):
        raise ValueError(
            "RECENT_FRACTION_MUST_BE_0_TO_1"
        )

    since_year = _year_bound(
        recent_since
    )

    until_year = _year_bound(
        recent_until
    )

    recent: list[
        dict[str, Any]
    ] = []

    unrestricted: list[
        dict[str, Any]
    ] = []

    for paper in papers:
        year = _publication_year(
            paper
        )

        is_recent = (
            year is not None
        )

        if (
            is_recent
            and since_year is not None
        ):
            is_recent = (
                year >= since_year
            )

        if (
            is_recent
            and until_year is not None
        ):
            is_recent = (
                year <= until_year
            )

        if is_recent:
            recent.append(
                paper
            )
        else:
            unrestricted.append(
                paper
            )

    recent_quota = int(
        round(
            budget
            * fraction
        )
    )

    recent_quota = min(
        max(
            0,
            recent_quota,
        ),
        budget,
    )

    unrestricted_quota = (
        budget
        - recent_quota
    )

    provisional = (
        recent[
            :recent_quota
        ]
        + unrestricted[
            :unrestricted_quota
        ]
    )

    selected_keys = {
        _paper_identity(paper)
        for paper in provisional
    }

    if (
        len(selected_keys)
        < budget
    ):
        for paper in papers:
            key = _paper_identity(
                paper
            )

            if key in selected_keys:
                continue

            selected_keys.add(
                key
            )

            if (
                len(selected_keys)
                >= budget
            ):
                break

    # Preserve original Qwen relevance ordering
    # among the quota-selected candidates.
    selected = [
        paper
        for paper in papers
        if _paper_identity(
            paper
        )
        in selected_keys
    ][
        :budget
    ]

    actual_recent = 0

    for paper in selected:
        year = _publication_year(
            paper
        )

        is_recent = (
            year is not None
        )

        if (
            is_recent
            and since_year is not None
        ):
            is_recent = (
                year >= since_year
            )

        if (
            is_recent
            and until_year is not None
        ):
            is_recent = (
                year <= until_year
            )

        if is_recent:
            actual_recent += 1

    return selected, {
        "policy":
            "soft_recent_quota",
        "budget":
            budget,
        "recent_fraction":
            fraction,
        "recent_since":
            recent_since,
        "recent_until":
            recent_until,
        "requested_recent":
            recent_quota,
        "requested_unrestricted":
            unrestricted_quota,
        "selected_recent":
            actual_recent,
        "selected_unrestricted":
            (
                len(selected)
                - actual_recent
            ),
    }


def generate_live_grounding(
    claim: str,
    *,
    run_dir: str | Path,
    catalog_limit: int = 300,
    qwen_limit: int = 20,
    review_top_k: int = 10,
    review_batch_size: int = 2,
    min_confidence: float = 0.55,
    target_accepted: int | None = None,
    max_reviewed: int | None = None,
    recent_fraction: float | None = None,
    recent_since: str | int | None = None,
    recent_until: str | int | None = None,
) -> dict[str, Any]:

    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    claim = str(claim).strip()
    if not claim:
        raise ValueError("LIVE_GROUNDING_EMPTY_CLAIM")

    run_id = run_dir.name

    update_status(
        run_dir,
        run_id=run_id,
        state="running",
        stage="bootstrapping",
        message="Validating MERIT/MESH runtime dependencies",
        progress={
            "retrieved": 0,
            "reranked": 0,
            "reviewed": 0,
            "accepted": 0,
        },
    )

    required = [
        MESH_SRC,
        ROUTER,
        LIT_PY,
        LIT_SERVICE,
        CATALOG_SCRIPT,
        QWEN_PY,
        QWEN_MODEL,
        QWEN_RUNNER,
    ]

    for path in required:
        if not path.exists():
            raise RuntimeError(
                f"LIVE_GROUNDING_REQUIRED_PATH_MISSING={path}"
            )

    chat_fn = _make_glimmer_chat_fn(
        run_dir=run_dir / "glimmer_calls"
    )

    #
    # 1. QueryPlanner
    #
    update_status(
        run_dir,
        run_id=run_id,
        state="running",
        stage="query_planning",
        message="Planning scientific literature queries",
        progress={
            "retrieved": 0,
            "reranked": 0,
            "reviewed": 0,
            "accepted": 0,
        },
    )

    plan = plan_scientific_query(
        claim,
        chat_fn=chat_fn,
        seed=501,
    )

    (run_dir / "query_plan.json").write_text(
        json.dumps(plan, indent=2, ensure_ascii=False) + "\n"
    )

    #
    # 2. Real OpenAlex topic candidates + RouteReviewer
    #
    update_status(
        run_dir,
        run_id=run_id,
        state="running",
        stage="topic_routing",
        message="Routing the scientific goal through OpenAlex topics",
        progress={
            "retrieved": 0,
            "reranked": 0,
            "reviewed": 0,
            "accepted": 0,
        },
    )

    topic_candidates = _collect_topic_candidates(
        plan,
        run_dir,
    )

    if not topic_candidates:
        raise RuntimeError("LIVE_GROUNDING_NO_TOPIC_CANDIDATES")

    (run_dir / "topic_candidates.json").write_text(
        json.dumps(
            topic_candidates,
            indent=2,
            ensure_ascii=False,
        ) + "\n"
    )

    route = review_route(
        goal=claim,
        plan=plan,
        candidates=topic_candidates,
        mode="home",
        chat_fn=chat_fn,
        seed=601,
    )

    selected = require_accepted_route(
        route,
        min_confidence=0.55,
    )

    topic_ids = [
        int(row["topic_id"])
        for row in selected
    ]

    (run_dir / "route_review.json").write_text(
        json.dumps(route, indent=2, ensure_ascii=False) + "\n"
    )

    #
    # 3. Production 260 GB topic→paper catalog
    #
    #
    # Multi-query paper retrieval.
    #
    # QueryPlanner intentionally produces multiple paper queries covering
    # complementary aspects of a scientific goal. Do not collapse those
    # queries to paper_queries[0].
    #
    paper_queries = [
        str(q).strip()
        for q in (plan.get("paper_queries") or [])
        if str(q).strip()
    ]

    if not paper_queries:
        paper_queries = [claim]

    update_status(
        run_dir,
        run_id=run_id,
        state="running",
        stage="catalog_retrieval",
        message=(
            f"Retrieving literature for "
            f"{len(paper_queries)} planned queries"
        ),
        progress={
            "catalog_queries_total": len(paper_queries),
            "catalog_queries_completed": 0,
            "retrieved": 0,
            "reranked": 0,
            "reviewed": 0,
            "accepted": 0,
        },
    )

    # Preserve the old scalar variable for downstream provenance while also
    # recording the real multi-query retrieval plan.
    retrieval_query = " || ".join(paper_queries)

    anchors = [
        str(v).strip()
        for v in (plan.get("exact_anchors") or [])
        if str(v).strip()
    ]

    catalog_json = run_dir / "catalog_candidates.json"

    catalog_env = dict(os.environ)
    catalog_env["PYTHONPATH"] = (
        str(MESH_SRC)
        + ":"
        + catalog_env.get("PYTHONPATH", "")
    )

    # Retrieve a bounded pool independently for every planner query.
    # 100/query gives enough recall for multi-criterion materials tasks while
    # the final merged candidate universe remains capped by catalog_limit.
    per_query_limit = 100

    query_results: list[tuple[str, list[dict[str, Any]]]] = []
    first_catalog_result: dict[str, Any] | None = None

    for query_idx, paper_query in enumerate(paper_queries, start=1):
        update_status(
            run_dir,
            run_id=run_id,
            state="running",
            stage="catalog_retrieval",
            message=(
                f"Retrieving catalog query "
                f"{query_idx}/{len(paper_queries)}"
            ),
            progress={
                "catalog_queries_total": len(paper_queries),
                "catalog_queries_completed": query_idx - 1,
                "retrieved": len(merged_papers)
                if "merged_papers" in locals()
                else 0,
                "reranked": 0,
                "reviewed": 0,
                "accepted": 0,
            },
        )

        query_json = (
            run_dir
            / f"catalog_candidates_q{query_idx:02d}.json"
        )

        cmd = [
            str(LIT_PY),
            str(CATALOG_SCRIPT),
            "--catalog",
            str(CATALOG),
            "--query",
            paper_query,
            "--limit",
            str(per_query_limit),
            "--output",
            str(query_json),
        ]

        for tid in topic_ids:
            cmd.extend(["--topic-id", str(tid)])

        for anchor in anchors:
            cmd.extend(["--anchor", anchor])

        _run(cmd, env=catalog_env)

        query_result = json.loads(
            query_json.read_text(encoding="utf-8")
        )

        if first_catalog_result is None:
            first_catalog_result = dict(query_result)

        query_papers = list(
            query_result.get("papers") or []
        )

        query_results.append(
            (paper_query, query_papers)
        )

    #
    # Balanced round-robin merge.
    #
    # This prevents the first planner query from consuming the entire final
    # candidate budget. Deduplicate primarily by OpenAlex work_id, then DOI,
    # then normalized title.
    #
    merged_papers: list[dict[str, Any]] = []
    merged_by_key: dict[str, dict[str, Any]] = {}

    max_depth = max(
        (len(papers) for _, papers in query_results),
        default=0,
    )

    for rank_idx in range(max_depth):
        for paper_query, query_papers in query_results:
            if rank_idx >= len(query_papers):
                continue

            paper = dict(query_papers[rank_idx])

            work_id = paper.get("work_id")
            doi = str(paper.get("doi") or "").strip().lower()
            title = str(paper.get("title") or "").strip().casefold()

            if work_id is not None:
                key = f"work:{work_id}"
            elif doi:
                key = f"doi:{doi}"
            else:
                key = f"title:{title}"

            if key in merged_by_key:
                existing = merged_by_key[key]
                matches = existing.setdefault(
                    "matched_paper_queries",
                    [],
                )
                if paper_query not in matches:
                    matches.append(paper_query)
                continue

            paper["matched_paper_queries"] = [
                paper_query
            ]

            merged_by_key[key] = paper
            merged_papers.append(paper)

            if len(merged_papers) >= int(catalog_limit):
                break

        if len(merged_papers) >= int(catalog_limit):
            break

    catalog_result = (
        dict(first_catalog_result)
        if first_catalog_result is not None
        else {}
    )

    catalog_result["papers"] = merged_papers
    catalog_result["returned"] = len(merged_papers)
    catalog_result["candidate_count"] = len(merged_papers)
    catalog_result["paper_queries"] = paper_queries
    catalog_result["query_count"] = len(paper_queries)
    catalog_result["per_query_limit"] = per_query_limit
    catalog_result["merge_policy"] = (
        "round_robin_deduplicated_multi_query"
    )

    catalog_json.write_text(
        json.dumps(
            catalog_result,
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    if not (catalog_result.get("papers") or []):
        raise RuntimeError("LIVE_GROUNDING_NO_CATALOG_PAPERS")

    #
    # 4. Qwen semantic rerank
    #
    update_status(
        run_dir,
        run_id=run_id,
        state="running",
        stage="semantic_rerank",
        message="Semantic reranking with Qwen3-Embedding-4B",
        progress={
            "catalog_queries_total": len(paper_queries),
            "catalog_queries_completed": len(paper_queries),
            "retrieved": len(
                catalog_result.get("papers") or []
            ),
            "reranked": 0,
            "reviewed": 0,
            "accepted": 0,
        },
    )

    qwen_json = run_dir / "qwen_reranked.json"

    qwen_env = dict(os.environ)
    qwen_env["PYTHONPATH"] = (
        str(QWEN_EXTRA)
        + ":"
        + str(MESH_SRC)
        + ":"
        + qwen_env.get("PYTHONPATH", "")
    )

    _run(
        [
            str(QWEN_PY),
            str(QWEN_RUNNER),
            "--input",
            str(catalog_json),
            "--output",
            str(qwen_json),
            "--query",
            claim,
            "--model",
            str(QWEN_MODEL),
            "--limit",
            str(qwen_limit),
            "--batch-size",
            "8",
            "--device",
            os.environ.get("MERIT_QWEN_DEVICE", "cpu"),
        ],
        env=qwen_env,
    )

    reranked = json.loads(
        qwen_json.read_text(encoding="utf-8")
    )

    papers = list(reranked.get("papers") or [])

    if not papers:
        raise RuntimeError(
            "LIVE_GROUNDING_NO_RERANKED_PAPERS"
        )

    adaptive_target = (
        None
        if target_accepted is None
        else max(
            1,
            int(target_accepted),
        )
    )

    review_budget = (
        int(max_reviewed)
        if max_reviewed is not None
        else int(review_top_k)
    )

    review_budget = min(
        max(
            1,
            review_budget,
        ),
        len(papers),
    )

    review_candidates, selection_meta = (
        _select_review_candidates(
            papers,
            limit=review_budget,
            recent_fraction=recent_fraction,
            recent_since=recent_since,
            recent_until=recent_until,
        )
    )

    if not review_candidates:
        raise RuntimeError(
            "LIVE_GROUNDING_NO_REVIEW_CANDIDATES"
        )

    #
    # 5. Conservative batched EvidenceReviewer
    #
    # In adaptive mode, rebuild the existing MESH
    # EvidencePack after every batch. This preserves
    # the exact accepted-evidence semantics rather
    # than reimplementing role/confidence filtering.
    #

    review_evidence, build_evidence_pack = (
        _load_mesh_evidence_api()
    )

    merged_reviews: list[
        dict[str, Any]
    ] = []

    reviewed_papers: list[
        dict[str, Any]
    ] = []

    batch_size = max(
        1,
        int(review_batch_size),
    )

    batches = [
        review_candidates[
            i:i + batch_size
        ]
        for i in range(
            0,
            len(review_candidates),
            batch_size,
        )
    ]

    pack: dict[str, Any] = {}
    accepted: list[
        dict[str, Any]
    ] = []

    review_stop_reason = (
        "fixed_review_budget_complete"
        if adaptive_target is None
        else "max_reviewed_exhausted"
    )

    update_status(
        run_dir,
        state="running",
        stage="evidence_review",
        message=(
            "Reviewing evidence"
            if adaptive_target is None
            else (
                "Reviewing evidence adaptively "
                f"until {adaptive_target} accepted "
                "papers or review budget exhausted"
            )
        ),
        progress={
            "retrieved":
                len(
                    catalog_result.get(
                        "papers"
                    )
                    or []
                ),
            "reranked":
                len(papers),
            "reviewed":
                0,
            "review_target":
                review_budget,
            "accepted":
                0,
            "accepted_target":
                adaptive_target,
        },
        extra={
            "review_selection":
                selection_meta,
        },
    )

    for (
        batch_index,
        batch,
    ) in enumerate(
        batches,
        1,
    ):
        try:
            review = (
                review_evidence(
                    claim=claim,
                    papers=batch,
                    chat_fn=chat_fn,
                    seed=(
                        800
                        + batch_index
                    ),
                )
            )

            merged_reviews.extend(
                list(
                    review.get(
                        "reviews"
                    )
                    or []
                )
            )

        except Exception:
            #
            # Fail smaller, not looser.
            #
            for (
                sub_index,
                paper,
            ) in enumerate(
                batch,
                1,
            ):
                review = (
                    review_evidence(
                        claim=claim,
                        papers=[paper],
                        chat_fn=chat_fn,
                        seed=(
                            900
                            + batch_index
                            * 10
                            + sub_index
                        ),
                    )
                )

                merged_reviews.extend(
                    list(
                        review.get(
                            "reviews"
                        )
                        or []
                    )
                )

        reviewed_papers.extend(
            batch
        )

        merged_review = {
            "schema":
                "mesh-evidence-review-v1",
            "claim":
                claim,
            "reviews":
                merged_reviews,
        }

        (
            run_dir
            / "merged_review.json"
        ).write_text(
            json.dumps(
                merged_review,
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

        pack = build_evidence_pack(
            claim=claim,
            papers=reviewed_papers,
            evidence_review=merged_review,
            min_confidence=float(
                min_confidence
            ),
            include_background=True,
        )

        accepted = list(
            pack.get("papers")
            or []
        )

        update_status(
            run_dir,
            state="running",
            stage="evidence_review",
            message=(
                f"Evidence review batch "
                f"{batch_index}/"
                f"{len(batches)}"
            ),
            progress={
                "retrieved":
                    len(
                        catalog_result.get(
                            "papers"
                        )
                        or []
                    ),
                "reranked":
                    len(papers),
                "reviewed":
                    len(
                        reviewed_papers
                    ),
                "review_target":
                    review_budget,
                "accepted":
                    len(accepted),
                "accepted_target":
                    adaptive_target,
            },
            extra={
                "review_selection":
                    selection_meta,
            },
        )

        if (
            adaptive_target
            is not None
            and len(accepted)
            >= adaptive_target
        ):
            review_stop_reason = (
                "target_reached"
            )

            break

    merged_review = {
        "schema":
            "mesh-evidence-review-v1",
        "claim":
            claim,
        "reviews":
            merged_reviews,
    }

    (
        run_dir
        / "merged_review.json"
    ).write_text(
        json.dumps(
            merged_review,
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    if not pack:
        pack = build_evidence_pack(
            claim=claim,
            papers=reviewed_papers,
            evidence_review=merged_review,
            min_confidence=float(
                min_confidence
            ),
            include_background=True,
        )

        accepted = list(
            pack.get("papers")
            or []
        )

    target_reached = (
        None
        if adaptive_target is None
        else (
            len(accepted)
            >= adaptive_target
        )
    )

    result = {
        "schema": "merit-live-paper-grounding-v1",
        "status": (
            "complete"
            if accepted
            else "insufficient_supported_evidence"
        ),
        "claim": claim,
        "retrieved_paper_count": len(
            catalog_result.get("papers") or []
        ),
        "semantic_candidate_count": len(papers),
        "reviewed_paper_count": len(reviewed_papers),
        "accepted_paper_count": len(accepted),
        "target_accepted": adaptive_target,
        "target_reached": target_reached,
        "review_budget": review_budget,
        "review_stop_reason": review_stop_reason,
        "review_selection": selection_meta,
        "min_confidence": float(min_confidence),
        "query_plan": plan,
        "route_review": route,
        "selected_topic_ids": topic_ids,
        "review": merged_review,
        "evidence_pack": pack,
        "papers": accepted,
        "provenance": {
            "catalog":
                "topic_paper_catalog_v1",
            "catalog_backend":
                catalog_result.get("backend"),
            "semantic_reranker":
                "Qwen3-Embedding-4B",
            "semantic_score_meaning":
                "relevance/ranking only",
            "evidence_reviewer":
                "Muse-Glimmer-30B",
            "review_batch_size":
                int(review_batch_size),
            "review_budget":
                review_budget,
            "target_accepted":
                adaptive_target,
            "target_reached":
                target_reached,
            "review_stop_reason":
                review_stop_reason,
            "review_selection":
                selection_meta,
            "retrieval_query":
                retrieval_query,
            "exact_anchors":
                anchors,
        },
    }

    (run_dir / "paper_grounding_result.json").write_text(
        json.dumps(
            result,
            indent=2,
            ensure_ascii=False,
        ) + "\n"
    )

    update_status(
        run_dir,
        run_id=run_id,
        state="completed",
        stage="complete",
        message=(
            "Literature grounding completed: "
            + str(result.get("status"))
        ),
        progress={
            "retrieved": result.get(
                "retrieved_paper_count",
                0,
            ),
            "reranked": result.get(
                "semantic_candidate_count",
                0,
            ),
            "reviewed": result.get(
                "reviewed_paper_count",
                0,
            ),
            "review_target": result.get(
                "reviewed_paper_count",
                0,
            ),
            "accepted": result.get(
                "accepted_paper_count",
                0,
            ),
        },
        extra={
            "scientific_status": result.get("status"),
        },
    )

    return result
