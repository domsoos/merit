from __future__ import annotations

import json
import os
import urllib.request
from typing import Any, Callable


ChatFn = Callable[..., dict[str, Any]]


PLANNER_SYSTEM = """
You are the query-planning stage of a scientific literature retrieval system.

Your task is NOT to answer the scientific question.

Convert the scientist's goal into high-quality literature-retrieval queries.

The scientist may be working in any scientific discipline.

Rules:
- Preserve specific scientific entities, formulas, organisms, methods,
  materials, diseases, proteins, instruments, theories, or named phenomena.
- Expand abbreviations or symbols only when reasonably confident.
- Remove generic task wording such as "generate a hypothesis".
- Produce several complementary queries rather than one verbose query.
- Include terminology useful to researchers in the likely domain.
- Do not invent citations, papers, authors, or identifiers.
- Return JSON only.
""".strip()


REVIEW_SYSTEM = """
You are the route-review stage of a scientific literature retrieval system.

You receive:
1. a scientist's research goal,
2. a retrieval plan,
3. topic candidates returned by a real scholarly index.

Choose the topic candidates that best represent the scientific intent.

The scientist may be working in ANY scientific discipline.

Rules:
- Judge semantic scientific relevance, not superficial word overlap.
- Select only topic IDs that appear in the supplied candidates.
- Do not invent topics, papers, citations, or identifiers.
- Prefer direct topical relevance over broad disciplinary similarity.
- Multiple seeds are allowed when the question is genuinely cross-disciplinary.
- If the candidates are inadequate, say so rather than selecting a bad seed.
- GRAPH_ROUTING_SEED_SEMANTICS_V1
- A selected topic is a graph-routing entry point, not a paper-level evidence claim.
- Do not require the topic title or description to mention every material, entity, intervention, or mechanism from the research goal.
- A broader topic is acceptable when it is clearly in the correct scholarly neighborhood and is a defensible seed from which graph routing can reach more specific work.
- Reject candidates from the wrong scientific domain or phenomenon, but do not reject a relevant domain-level routing seed merely because it is broader than the goal.
- The requested scientific granularity may be much finer than the topic/community index. Fine-grained details such as crystallographic direction, specific defect pathway, exact mechanism, temperature regime, measurement protocol, or composition do NOT need to appear in the topic seed.
- If a candidate clearly matches the central scientific entity/system and the governing phenomenon, select it as a routing seed even when the user's requested subproblem is more specific.
- Judge whether the candidate is a defensible ENTRY POINT into the scholarly graph, not whether the candidate itself answers the scientist's question.

- Return JSON only.
""".strip()


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()

    if text.startswith("```"):
        lines = text.splitlines()

        if lines:
            lines = lines[1:]

        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]

        text = "\n".join(lines).strip()

    try:
        value = json.loads(text)

        if not isinstance(value, dict):
            raise ValueError(
                "LLM_JSON_NOT_OBJECT"
            )

        return value

    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")

        if start < 0 or end <= start:
            raise

        value = json.loads(
            text[start:end + 1]
        )

        if not isinstance(value, dict):
            raise ValueError(
                "LLM_JSON_NOT_OBJECT"
            )

        return value


def _default_chat(
    *,
    system_prompt: str,
    user_prompt: str,
    seed: int,
    max_tokens: int = 2500,
    temperature: float = 0.1,
    timeout: int = 1800,
    **_ignored: Any,
) -> dict[str, Any]:
    """
    OpenAI-compatible Glimmer call with one bounded JSON-repair retry.
    """
    import json
    import os
    import urllib.error
    import urllib.request

    base_url = os.environ.get(
        "MERIT_OPENAI_BASE_URL",
        "http://127.0.0.1:8000/v1",
    )

    model = os.environ.get(
        "MERIT_SERVED_MODEL",
        "muse-glimmer",
    )

    url = (
        base_url.rstrip("/")
        + "/chat/completions"
    )

    def call_once(
        *,
        sys_prompt: str,
        usr_prompt: str,
        attempt_seed: int,
        max_tokens: int,
        temperature: float,
    ) -> str:

        body = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": sys_prompt,
                },
                {
                    "role": "user",
                    "content": usr_prompt,
                },
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "seed": attempt_seed,
        }

        request = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer merit-local",
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(
                request,
                timeout=timeout,
            ) as response:
                raw = response.read()

        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(
                "utf-8",
                errors="replace",
            )
            raise RuntimeError(
                f"SCIENCE_ROUTE_HTTP_{exc.code}: "
                f"{detail[:8000]}"
            ) from exc

        obj = json.loads(raw)

        choices = (
            obj.get("choices")
            or []
        )

        if not choices:
            raise RuntimeError(
                "SCIENCE_ROUTE_MODEL_RETURNED_NO_CHOICES"
            )

        message = (
            choices[0].get("message")
            or {}
        )

        content = message.get("content")

        if content is None:
            raise RuntimeError(
                "SCIENCE_ROUTE_MODEL_RETURNED_EMPTY_CONTENT"
            )

        content = str(content).strip()

        if not content:
            raise RuntimeError(
                "SCIENCE_ROUTE_MODEL_RETURNED_EMPTY_CONTENT"
            )

        return content

    first_error = None

    try:
        text = call_once(
            sys_prompt=system_prompt,
            usr_prompt=user_prompt,
            attempt_seed=seed,
            max_tokens=max_tokens,
            temperature=temperature,
        )

        return _extract_json(text)

    except Exception as exc:
        first_error = exc

    repair_system = (
        system_prompt
        + "\n\n"
        + "CRITICAL OUTPUT REQUIREMENT:\n"
        + "Return ONLY one complete valid JSON object. "
        + "No markdown fences. No commentary before or after JSON. "
        + "Keep all strings concise. Ensure every quote, bracket, "
        + "brace, comma, and array is syntactically complete."
    )

    repair_user = (
        user_prompt
        + "\n\n"
        + "The previous response could not be parsed as valid JSON. "
        + "Repeat the task and return a shorter, complete JSON object "
        + "matching the requested schema exactly."
    )

    try:
        text = call_once(
            sys_prompt=repair_system,
            usr_prompt=repair_user,
            attempt_seed=seed + 1000,
            max_tokens=max(3000, max_tokens),
            temperature=0.0,
        )

        return _extract_json(text)

    except Exception as second_error:
        raise RuntimeError(
            "SCIENCE_ROUTE_JSON_RETRY_FAILED: "
            f"first={type(first_error).__name__}:{first_error}; "
            f"second={type(second_error).__name__}:{second_error}"
        ) from second_error


def _unique_strings(
    values: list[Any],
    *,
    limit: int,
) -> list[str]:

    output: list[str] = []
    seen: set[str] = set()

    for value in values:
        value = str(
            value
        ).strip()

        if not value:
            continue

        key = value.lower()

        if key in seen:
            continue

        seen.add(key)
        output.append(value)

        if len(output) >= limit:
            break

    return output


def plan_queries(
    goal: str,
    *,
    chat_fn: ChatFn = _default_chat,
) -> dict[str, Any]:

    prompt = f"""
SCIENTIST GOAL

{goal}

Create a retrieval plan.

Return exactly one JSON object:

{{
  "intent_summary": "...",
  "key_concepts": ["...", "..."],
  "entities": [
    {{
      "mention": "...",
      "normalized": "...",
      "aliases": ["..."]
    }}
  ],
  "search_queries": [
    "...",
    "...",
    "..."
  ],
  "ambiguities": ["..."]
}}

Requirements:
- 3 to 5 search queries.
- Queries should contain scientific content, not task instructions.
- At least one query should stay close to the scientist's original terminology.
""".strip()

    plan = chat_fn(
        system_prompt=PLANNER_SYSTEM,
        user_prompt=prompt,
        seed=501,
        max_tokens=1800,
    )

    queries = _unique_strings(
        list(
            plan.get(
                "search_queries"
            )
            or []
        ),
        limit=5,
    )

    # Always preserve the original goal as a recall-oriented query.
    all_queries = _unique_strings(
        queries + [goal],
        limit=6,
    )

    if len(all_queries) < 2:
        raise ValueError(
            "ROUTE_PLANNER_TOO_FEW_QUERIES"
        )

    plan[
        "search_queries"
    ] = all_queries

    return plan


def retrieve_topic_candidates(
    bridge: Any,
    queries: list[str],
    *,
    per_query_limit: int = 12,
    max_candidates: int = 30,
) -> list[dict[str, Any]]:
    """
    MERIT_GENERIC_EXACT_TOKEN_RERANK_V1

    MESH remains the candidate generator.

    MERIT widens each MESH search, removes generic task/stop words,
    reranks returned topics using exact-token scientific overlap, and
    then performs reciprocal-rank fusion across independent queries.

    This is intentionally domain agnostic.
    """
    import re

    stopwords = {
        "a", "an", "and", "are", "as", "at",
        "be", "been", "being", "by",
        "for", "from",
        "how",
        "in", "into", "is", "it", "its",
        "of", "on", "or",
        "per",
        "that", "the", "their", "this", "to",
        "using",
        "via",
        "was", "were", "what", "which", "with",

        # Generic research-task wording. These terms describe the
        # instruction rather than the scientific subject.
        "generate", "generated", "generating",
        "hypothesis", "hypotheses", "hypothesize",
        "develop", "developing",
        "propose", "proposed",
        "explore", "investigate", "study",
        "enhance", "enhanced", "enhancing",
        "improve", "improved", "improving",
        "reported", "report",
    }

    token_re = re.compile(
        r"[A-Za-z0-9]+(?:[._/-][A-Za-z0-9]+)*"
    )

    def token_list(value: str) -> list[str]:
        output: list[str] = []

        for match in token_re.findall(
            str(value)
        ):
            token = match.lower().strip("._-/")

            if not token:
                continue

            if token in stopwords:
                continue

            # Short alphabetic tokens are dangerous because the
            # underlying MESH lexical search currently behaves too
            # permissively for strings such as Li and Fe.
            #
            # Keep short alphanumeric scientific terms such as 1d.
            if (
                len(token) < 3
                and not any(
                    ch.isdigit()
                    for ch in token
                )
            ):
                continue

            output.append(token)

        return output

    def token_set(value: str) -> set[str]:
        return set(
            token_list(value)
        )

    def clean_query(query: str) -> str:
        seen: set[str] = set()
        cleaned: list[str] = []

        for token in token_list(query):
            if token in seen:
                continue

            seen.add(token)
            cleaned.append(token)

        return " ".join(cleaned)

    def token_weight(token: str) -> float:
        # Entity-like / formula-like tokens get additional weight
        # without hardcoding any scientific field or material.
        if any(ch.isdigit() for ch in token):
            return 5.0

        if len(token) >= 11:
            return 2.5

        if len(token) >= 7:
            return 1.75

        return 1.0

    def topic_score(
        topic: dict[str, Any],
        query_tokens: set[str],
    ) -> float:

        name_tokens = token_set(
            str(
                topic.get("topic_name")
                or ""
            )
        )

        keyword_tokens = token_set(
            " ".join(
                str(x)
                for x in (
                    topic.get("keywords")
                    or []
                )
            )
        )

        description_tokens = token_set(
            str(
                topic.get("description")
                or ""
            )
        )

        metadata_tokens = token_set(
            " ".join([
                str(
                    topic.get("subfield_name")
                    or ""
                ),
                str(
                    topic.get("field_name")
                    or ""
                ),
                str(
                    topic.get("domain_name")
                    or ""
                ),
            ])
        )

        all_tokens = (
            name_tokens
            | keyword_tokens
            | description_tokens
            | metadata_tokens
        )

        overlap = (
            query_tokens
            & all_tokens
        )

        if not overlap:
            return 0.0

        weighted_query = sum(
            token_weight(token)
            for token in query_tokens
        ) or 1.0

        weighted_overlap = sum(
            token_weight(token)
            for token in overlap
        )

        score = (
            8.0
            * weighted_overlap
        )

        # Topic names and curated keyword lists are more informative
        # than incidental prose matches.
        score += (
            10.0
            * sum(
                token_weight(token)
                for token in (
                    query_tokens
                    & name_tokens
                )
            )
        )

        score += (
            7.0
            * sum(
                token_weight(token)
                for token in (
                    query_tokens
                    & keyword_tokens
                )
            )
        )

        score += (
            3.0
            * sum(
                token_weight(token)
                for token in (
                    query_tokens
                    & description_tokens
                )
            )
        )

        score += (
            12.0
            * (
                weighted_overlap
                / weighted_query
            )
        )

        # Preserve the native MESH score only as a tiny tie-breaker.
        try:
            native = float(
                topic.get("lexical_score")
                or 0.0
            )
        except Exception:
            native = 0.0

        score += (
            0.01
            * native
        )

        return score

    fused: dict[int, dict[str, Any]] = {}

    for query in queries:

        cleaned = clean_query(query)

        if not cleaned:
            continue

        query_tokens = token_set(
            cleaned
        )

        # Widen retrieval before deterministic reranking. The MESH
        # service remains the only source of topic candidates.
        raw_limit = max(
            40,
            per_query_limit * 3,
        )

        raw = bridge.search_topics(
            cleaned,
            limit=raw_limit,
        )

        topics = list(
            raw.get("topics")
            or []
        )

        rescored: list[
            tuple[
                float,
                dict[str, Any],
            ]
        ] = []

        for topic in topics:

            score = topic_score(
                topic,
                query_tokens,
            )

            # A candidate with zero exact-token overlap reached us only
            # through substring noise. It cannot contribute to RRF.
            if score <= 0.0:
                continue

            item = dict(topic)

            item[
                "exact_token_score"
            ] = score

            rescored.append(
                (
                    score,
                    item,
                )
            )

        rescored.sort(
            key=lambda pair: (
                pair[0],
                float(
                    pair[1].get(
                        "lexical_score"
                    )
                    or 0.0
                ),
            ),
            reverse=True,
        )

        rescored = rescored[
            :per_query_limit
        ]

        for rank, (
            exact_score,
            topic,
        ) in enumerate(
            rescored,
            start=1,
        ):

            topic_id = int(
                topic["topic_id"]
            )

            if topic_id not in fused:

                item = dict(topic)

                item[
                    "retrieval_queries"
                ] = []

                item[
                    "retrieval_ranks"
                ] = []

                item[
                    "rrf_score"
                ] = 0.0

                item[
                    "exact_token_score"
                ] = 0.0

                fused[
                    topic_id
                ] = item

            item = fused[
                topic_id
            ]

            item[
                "retrieval_queries"
            ].append(
                cleaned
            )

            item[
                "retrieval_ranks"
            ].append(
                rank
            )

            # Standard reciprocal-rank fusion with k=60.
            item[
                "rrf_score"
            ] += (
                1.0
                / (
                    60.0
                    + float(rank)
                )
            )

            item[
                "exact_token_score"
            ] = max(
                float(
                    item.get(
                        "exact_token_score"
                    )
                    or 0.0
                ),
                float(exact_score),
            )

    candidates = list(
        fused.values()
    )

    # RRF remains the primary multi-query fusion score.
    # Exact-token relevance breaks ties and suppresses substring noise
    # before the semantic LLM reviewer receives the candidates.
    candidates.sort(
        key=lambda item: (
            float(
                item.get("rrf_score")
                or 0.0
            ),
            float(
                item.get(
                    "exact_token_score"
                )
                or 0.0
            ),
        ),
        reverse=True,
    )

    return candidates[
        :max_candidates
    ]


def _review_view(
    candidates: list[
        dict[str, Any]
    ],
) -> list[dict[str, Any]]:

    output = []

    for item in candidates:
        description = str(
            item.get(
                "description"
            )
            or ""
        ).strip()

        output.append(
            {
                "topic_id":
                    item.get(
                        "topic_id"
                    ),

                "topic_name":
                    item.get(
                        "topic_name"
                    ),

                "description":
                    description[:600],

                "keywords":
                    list(
                        item.get(
                            "keywords"
                        )
                        or []
                    )[:10],

                "subfield_name":
                    item.get(
                        "subfield_name"
                    ),

                "field_name":
                    item.get(
                        "field_name"
                    ),

                "domain_name":
                    item.get(
                        "domain_name"
                    ),

                "retrieval_queries":
                    item.get(
                        "retrieval_queries"
                    ),

                "retrieval_ranks":
                    item.get(
                        "retrieval_ranks"
                    ),

                "rrf_score":
                    item.get(
                        "rrf_score"
                    ),
            }
        )

    return output


def review_candidates(
    goal: str,
    plan: dict[str, Any],
    candidates: list[
        dict[str, Any]
    ],
    *,
    chat_fn: ChatFn = _default_chat,
    seed: int = 601,
) -> dict[str, Any]:

    candidate_view = (
        _review_view(
            candidates
        )
    )

    prompt = f"""
SCIENTIST GOAL

{goal}

RETRIEVAL PLAN

{json.dumps(plan, indent=2)}

REAL TOPIC CANDIDATES

{json.dumps(candidate_view, indent=2)}

Return exactly one JSON object:

{{
  "sufficient": true,
  "overall_confidence": 0.0,
  "selected_seeds": [
    {{
      "topic_id": 123,
      "relevance": 0.0,
      "rationale": "..."
    }}
  ],
  "rejected_high_rank_candidates": [
    {{
      "topic_id": 456,
      "reason": "..."
    }}
  ],
  "refined_queries": ["..."]
}}

Requirements:
- Select between 1 and 3 seeds if sufficient=true.
- relevance and overall_confidence are numbers from 0 to 1.
- topic_id must come from REAL TOPIC CANDIDATES.
- If the candidate set does not adequately represent the research goal,
  return sufficient=false and provide 2 to 4 refined_queries.
""".strip()

    result = chat_fn(
        system_prompt=REVIEW_SYSTEM,
        user_prompt=prompt,
        seed=seed,
        max_tokens=2200,
    )

    valid_ids = {
        int(
            item["topic_id"]
        )
        for item in candidates
    }

    selected = (
        result.get(
            "selected_seeds"
        )
        or []
    )

    clean_selected = []

    for item in selected:
        try:
            topic_id = int(
                item["topic_id"]
            )
        except Exception:
            continue

        if topic_id not in valid_ids:
            continue

        try:
            relevance = float(
                item.get(
                    "relevance"
                )
                or 0.0
            )
        except Exception:
            relevance = 0.0

        clean_selected.append(
            {
                "topic_id":
                    topic_id,

                "relevance":
                    max(
                        0.0,
                        min(
                            1.0,
                            relevance,
                        ),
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

    clean_selected = (
        clean_selected[:3]
    )

    sufficient = bool(
        result.get(
            "sufficient"
        )
    )

    if sufficient and not clean_selected:
        sufficient = False

    result[
        "sufficient"
    ] = sufficient

    result[
        "selected_seeds"
    ] = clean_selected

    result[
        "refined_queries"
    ] = _unique_strings(
        list(
            result.get(
                "refined_queries"
            )
            or []
        ),
        limit=4,
    )

    return result


def _merge_candidates(
    first: list[
        dict[str, Any]
    ],
    second: list[
        dict[str, Any]
    ],
    *,
    max_candidates: int = 30,
) -> list[dict[str, Any]]:

    by_id = {}

    for item in (
        first + second
    ):
        topic_id = int(
            item["topic_id"]
        )

        previous = by_id.get(
            topic_id
        )

        if previous is None:
            by_id[
                topic_id
            ] = dict(item)
            continue

        previous[
            "rrf_score"
        ] = max(
            float(
                previous.get(
                    "rrf_score"
                )
                or 0.0
            ),
            float(
                item.get(
                    "rrf_score"
                )
                or 0.0
            ),
        )

        previous[
            "retrieval_queries"
        ] = _unique_strings(
            list(
                previous.get(
                    "retrieval_queries"
                )
                or []
            )
            + list(
                item.get(
                    "retrieval_queries"
                )
                or []
            ),
            limit=20,
        )

    merged = list(
        by_id.values()
    )

    merged.sort(
        key=lambda item: float(
            item.get(
                "rrf_score"
            )
            or 0.0
        ),
        reverse=True,
    )

    return merged[
        :max_candidates
    ]


def route_science_goal(
    bridge: Any,
    goal: str,
    *,
    year: int | None = None,
    chat_fn: ChatFn = _default_chat,
    per_query_limit: int = 12,
    max_candidates: int = 30,
    route_limit: int = 8,
) -> dict[str, Any]:

    plan = plan_queries(
        goal,
        chat_fn=chat_fn,
    )

    candidates = (
        retrieve_topic_candidates(
            bridge,
            plan[
                "search_queries"
            ],
            per_query_limit=
                per_query_limit,
            max_candidates=
                max_candidates,
        )
    )

    if not candidates:
        raise RuntimeError(
            "SCIENCE_ROUTE_NO_CANDIDATES"
        )

    review = review_candidates(
        goal,
        plan,
        candidates,
        chat_fn=chat_fn,
        seed=601,
    )

    retry_used = False

    # One bounded self-correction round.
    if not review[
        "sufficient"
    ]:
        refined = (
            review.get(
                "refined_queries"
            )
            or []
        )

        if refined:
            retry_used = True

            extra = (
                retrieve_topic_candidates(
                    bridge,
                    refined,
                    per_query_limit=
                        per_query_limit,
                    max_candidates=
                        max_candidates,
                )
            )

            candidates = (
                _merge_candidates(
                    candidates,
                    extra,
                    max_candidates=
                        max_candidates,
                )
            )

            retry_plan = dict(
                plan
            )

            retry_plan[
                "search_queries"
            ] = _unique_strings(
                list(
                    plan[
                        "search_queries"
                    ]
                )
                + list(refined),
                limit=10,
            )

            review = (
                review_candidates(
                    goal,
                    retry_plan,
                    candidates,
                    chat_fn=chat_fn,
                    seed=602,
                )
            )

            plan = retry_plan

    if not review[
        "sufficient"
    ]:
        # Final generic entity-anchor fallback.
        #
        # Highly specific scientific questions can be narrower than the
        # topic/community index. Re-query using normalized entities and
        # aliases produced by the planner, then ask the reviewer to choose
        # a defensible broader graph-routing seed.
        anchor_queries = []

        for entity in (
            plan.get("entities")
            or []
        ):
            normalized = str(
                entity.get("normalized")
                or ""
            ).strip()

            if normalized:
                anchor_queries.append(
                    normalized
                )

            for alias in (
                entity.get("aliases")
                or []
            ):
                alias = str(alias).strip()

                if alias:
                    anchor_queries.append(
                        alias
                    )

        normalized_entities = [
            str(
                entity.get("normalized")
                or ""
            ).strip()
            for entity in (
                plan.get("entities")
                or []
            )
            if str(
                entity.get("normalized")
                or ""
            ).strip()
        ]

        if normalized_entities:
            anchor_queries.append(
                " ".join(
                    normalized_entities
                )
            )

        key_concepts = [
            str(x).strip()
            for x in (
                plan.get("key_concepts")
                or []
            )
            if str(x).strip()
        ]

        if normalized_entities and key_concepts:
            anchor_queries.append(
                " ".join(
                    normalized_entities
                    + key_concepts[:2]
                )
            )

        anchor_queries = _unique_strings(
            anchor_queries,
            limit=8,
        )

        if anchor_queries:
            extra = retrieve_topic_candidates(
                bridge,
                anchor_queries,
                per_query_limit=per_query_limit,
                max_candidates=max_candidates,
            )

            candidates = _merge_candidates(
                candidates,
                extra,
                max_candidates=max_candidates,
            )

            fallback_plan = dict(plan)

            fallback_plan[
                "search_queries"
            ] = _unique_strings(
                list(
                    plan.get(
                        "search_queries"
                    )
                    or []
                )
                + anchor_queries,
                limit=14,
            )

            review = review_candidates(
                goal,
                fallback_plan,
                candidates,
                chat_fn=chat_fn,
                seed=603,
            )

            plan = fallback_plan

    if not review[
        "sufficient"
    ]:
        raise RuntimeError(
            "SCIENCE_ROUTE_REVIEW_INSUFFICIENT"
        )

    try:
        confidence = float(
            review.get(
                "overall_confidence"
            )
            or 0.0
        )
    except Exception:
        confidence = 0.0

    if confidence < 0.55:
        raise RuntimeError(
            "SCIENCE_ROUTE_REVIEW_LOW_CONFIDENCE="
            f"{confidence:.3f}"
        )

    candidate_by_id = {
        int(
            item["topic_id"]
        ):
            item
        for item in candidates
    }

    selected_topics = []
    routes = []

    for selected in review[
        "selected_seeds"
    ]:
        topic_id = int(
            selected[
                "topic_id"
            ]
        )

        topic = dict(
            candidate_by_id[
                topic_id
            ]
        )

        topic[
            "review_relevance"
        ] = selected[
            "relevance"
        ]

        topic[
            "review_rationale"
        ] = selected[
            "rationale"
        ]

        selected_topics.append(
            topic
        )

        route = bridge.route(
            topic_id,
            year=year,
            limit=route_limit,
        )

        routes.append(
            {
                "seed_topic_id":
                    topic_id,

                "seed_topic_name":
                    topic.get(
                        "topic_name"
                    ),

                "route":
                    route,
            }
        )

    evidence_routes = []

    for item in routes:
        route = dict(
            item.get(
                "route"
            )
            or {}
        )

        neighbors = list(
            route.get(
                "neighbors"
            )
            or []
        )[:route_limit]

        evidence_routes.append(
            {
                "seed_topic_id":
                    item[
                        "seed_topic_id"
                    ],

                "seed_topic_name":
                    item[
                        "seed_topic_name"
                    ],

                "year":
                    route.get(
                        "year"
                    ),

                "neighbors":
                    neighbors,
            }
        )

    evidence_context = {
        "description": (
            "MESH scholarly topic routing selected by a "
            "domain-agnostic LLM route reviewer. "
            "These are scholarly topic clusters and graph neighbors, "
            "not a claim of exhaustive paper-level literature retrieval."
        ),

        "scientist_goal":
            goal,

        "intent_summary":
            plan.get(
                "intent_summary"
            ),

        "selected_topics":
            [
                {
                    "topic_id":
                        item.get(
                            "topic_id"
                        ),

                    "topic_name":
                        item.get(
                            "topic_name"
                        ),

                    "description":
                        item.get(
                            "description"
                        ),

                    "keywords":
                        item.get(
                            "keywords"
                        ),

                    "subfield_name":
                        item.get(
                            "subfield_name"
                        ),

                    "field_name":
                        item.get(
                            "field_name"
                        ),

                    "domain_name":
                        item.get(
                            "domain_name"
                        ),

                    "review_relevance":
                        item.get(
                            "review_relevance"
                        ),

                    "review_rationale":
                        item.get(
                            "review_rationale"
                        ),
                }
                for item in selected_topics
            ],

        "routes":
            evidence_routes,
    }

    return {
        "schema":
            "merit-science-route-v1",

        "planner":
            plan,

        "candidate_count":
            len(candidates),

        "topic_candidates":
            candidates,

        "route_review":
            review,

        "retry_used":
            retry_used,

        "selected_topics":
            selected_topics,

        "routes":
            routes,

        "evidence_context":
            evidence_context,
    }
