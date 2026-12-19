"""Portable experiment: OpenAlex abstracts, local BM25 and blinded source checks."""

import json
import math
import os
import re
import urllib.parse
import urllib.request
from collections import Counter
from datetime import UTC, datetime

from merit.community.protocols.community_validation import evidence_links, items, text

from .provider import Failure, ReviewIssue

QUESTION = "Which mechanisms explain voltage hysteresis in layered sodium-ion oxide cathodes, and what experiment would distinguish transition-metal migration from oxygen redox?"
SEARCH = "sodium layered oxide voltage hysteresis oxygen redox"


def tokens(value):
    stop = {
        "the",
        "and",
        "which",
        "what",
        "are",
        "with",
        "from",
        "would",
        "how",
        "for",
        "that",
        "does",
        "can",
        "could",
        "into",
        "these",
        "this",
    }
    return [
        s.rstrip("s")
        for s in re.findall(r"\w+", value.lower())
        if len(s) > 2 and s not in stop
    ]


def rank(rows, question):
    words = [
        Counter(tokens(p["title"] + " " + p["title"] + " " + p["abstract"]))
        for p in rows
    ]
    lengths = [sum(c.values()) for c in words]
    avg = sum(lengths) / max(len(rows), 1) or 1
    for p, doc, n in zip(rows, words, lengths):
        score = 0
        for term in sorted(set(tokens(question))):
            df = sum(term in d for d in words)
            score += (
                math.log(1 + (len(rows) - df + 0.5) / (df + 0.5))
                * doc[term]
                * 2.2
                / (doc[term] + 1.2 * (0.25 + 0.75 * n / avg))
            )
        p["bm25"] = round(score, 5)
    return sorted(rows, key=lambda p: -p["bm25"])


def retrieve(question, search):
    query = {
        "search": search,
        "per_page": 40,
        "filter": "has_abstract:true,is_retracted:false",
        "select": "id,title,doi,publication_year,abstract_inverted_index",
    }
    if os.getenv("OPENALEX_API_KEY"):
        query["api_key"] = os.environ["OPENALEX_API_KEY"]
    try:
        with urllib.request.urlopen(
            "https://api.openalex.org/works?" + urllib.parse.urlencode(query),
            timeout=30,
        ) as r:
            works = json.load(r)["results"]
    except (OSError, ValueError, KeyError) as exc:
        raise Failure("OPENALEX_" + str(getattr(exc, "code", "UNAVAILABLE"))) from None
    rows = []
    seen = set()
    for w in works:
        match = re.fullmatch(r"https://openalex.org/W([1-9][0-9]*)", w.get("id") or "")
        idx = w.get("abstract_inverted_index") or {}
        abstract = " ".join(
            word
            for _, word in sorted(
                (i, t) for t, positions in idx.items() for i in positions
            )
        )
        identity = {w["id"], w.get("doi") or w["id"], abstract}
        if (
            not match
            or identity & seen
            or not w.get("title")
            or not 180 <= len(abstract) <= 5000
        ):
            continue
        seen.update(identity)
        rows.append(
            {
                "work_id": int(match[1]),
                "title": w["title"],
                "doi": w.get("doi"),
                "year": w.get("publication_year"),
                "abstract": abstract,
                "source": w["id"],
            }
        )
    return {
        "retrieved_at": datetime.now(UTC).isoformat(),
        "search": search,
        "reranker": "BM25-abstract-title2-v1",
        "candidates": len(rows),
        "papers": rank(rows, question)[:6],
    }


def passages(abstract, paper_id):
    """Partition without rewriting words, punctuation or mathematical symbols."""
    source = " ".join(abstract.split())
    parts = []
    for sentence in re.split(r"(?<=[.!?])\s+", source):
        if parts and (len(parts[-1]) < 20 or len(sentence) < 20):
            parts[-1] += " " + sentence
        else:
            parts.append(sentence)
    return {f"{paper_id}S{i}": part for i, part in enumerate(parts, 1)}


ALGORITHM_REVIEW = """
        Assess the feasibility of proposing a testable algorithm hypothesis.
        Treat the brief's success criteria as targets for future evaluation.
        Identify a concrete published method, constraint or baseline in the selected
        passages and ask whether it grounds a falsifiable comparison on at least
        one central research question. If so, use ADEQUATE and record unresolved
        subquestions, untested guarantees and missing benchmarks in gaps.
        A proposed combination need not have already been demonstrated.
        Use NEEDS_EVIDENCE when no such comparison is grounded. Name the specific
        missing method or measurement needed to design one. Background or keyword
        overlap alone is insufficient. Distinguish missing coverage in these
        abstracts from absence in the literature. Never infer novelty from silence."""


PILOT_REVIEW = """
        This question asks for a pilot experiment. Assess only the evidence for
        designing that test. Identify the intervention or method from the passages
        and whether a measurable outcome can be defined. Distinguish a baseline
        proposed for the experiment from a published comparator. An unknown outcome
        is an open question. Use NEEDS_EVIDENCE if the design lacks a grounded
        method or observable, and specify which one is missing."""


def review(gemini, question, corpus, *, algorithms=False, brief=None):
    pack = dict(
        corpus,
        claim=question,
        papers=[],
        gaps=["Abstracts only. No full-text or independent novelty audit."],
    )
    if algorithms:
        pack["review_policy"] = "algorithm-hypothesis-v1"
    if brief is not None:
        # The reviewer sees only the pilot. Bind its exact scope and background
        # to the same frozen claim used by every generator and community stage.
        pack["pilot"] = question
        pack["claim"] = (
            f"Pilot question (sole scope of this investigation)\n{question}\n\n"
            "Propose a testable answer to the pilot only. Explain its relevance to "
            "the broader goals and leave their validation open.\n\n"
            f"Research brief for context only (outside this evidence review)\n{brief}"
        )
        pack["review_policy"] = ("algorithm" if algorithms else "general") + "-pilot-v1"
        pack["gaps"].append(
            "Only the pilot question was reviewed. The broader brief remains unassessed."
        )
    if not corpus["papers"]:
        pack.update(
            verdict="NEEDS_EVIDENCE",
            gaps=pack["gaps"] + ["No eligible abstracts retrieved."],
        )
        return pack

    papers = {f"P{i}": p for i, p in enumerate(corpus["papers"], 1)}
    catalog = {
        key: {"title": p["title"], "passages": passages(p["abstract"], key)}
        for key, p in papers.items()
    }

    def check(value):
        rows = value.get("reviews")
        if (
            not isinstance(rows, list)
            or len(rows) != len(papers)
            or not all(
                isinstance(row, dict) and isinstance(row.get("paper_id"), str)
                for row in rows
            )
            or {row["paper_id"] for row in rows} != set(papers)
        ):
            raise ReviewIssue("REVIEW_EACH_PAPER_ONCE")
        if value.get("verdict") not in ("ADEQUATE", "NEEDS_EVIDENCE"):
            raise ReviewIssue("INVALID_VERDICT")
        try:
            items(value.get("gaps"), "GAPS")
            for gap in value["gaps"]:
                text(gap, "GAP")
        except ValueError:
            raise ReviewIssue("GAPS_MUST_BE_AN_ARRAY_OF_STRINGS") from None
        accepted = []
        for row in rows:
            key = row["paper_id"]
            paper = papers[key]
            if row.get("role") == "Exclude":
                continue
            if row.get("role") not in ("Significant", "Inferential", "Background"):
                raise ReviewIssue("INVALID_ROLE", key)
            if row.get("stance") not in ("supports", "contradicts", "neutral"):
                raise ReviewIssue("INVALID_STANCE", key)
            if (
                type(row.get("confidence")) not in (int, float)
                or not 0 <= row["confidence"] <= 1
            ):
                raise ReviewIssue("CONFIDENCE_MUST_BE_NUMBER_0_TO_1", key)
            try:
                text(row.get("statement"), "STATEMENT")
            except ValueError:
                raise ReviewIssue("MISSING_STATEMENT", key) from None
            # IDs only resolve inside this paper. Neither the citation nor the
            # quoted passage is generated by the model.
            selected = row.get("passage_id")
            choices = catalog[key]["passages"]
            if not isinstance(selected, str) or selected not in choices:
                raise ReviewIssue("SELECT_LISTED_PASSAGE", key)
            excerpt = choices[selected]
            if (
                len(excerpt) < 20
                or excerpt not in " ".join(paper["abstract"].split())
                or ("excerpt" in row and row["excerpt"] != excerpt)
            ):
                raise ReviewIssue("EXCERPT_MISMATCH", key)
            if "work_id" in row and row["work_id"] != paper["work_id"]:
                raise ReviewIssue("SOURCE_MISMATCH", key)
            e = {k: row[k] for k in ("role", "stance", "statement", "confidence")}
            accepted.append(
                dict(
                    paper,
                    evidence=dict(e, excerpt=excerpt, source_excerpt_verified=True),
                )
            )
        verdict = value["verdict"]
        gaps = pack["gaps"] + value["gaps"]
        if not any(
            p["evidence"]["role"] != "Background"
            and p["evidence"]["confidence"] >= 0.55
            for p in accepted
        ):
            verdict = "NEEDS_EVIDENCE"
            gaps.append("No qualifying mechanistic passage.")
        if verdict == "NEEDS_EVIDENCE" and len(gaps) == len(pack["gaps"]):
            raise ReviewIssue("DESCRIBE_MISSING_EVIDENCE_IN_GAPS")
        return dict(pack, papers=accepted, verdict=verdict, gaps=gaps)

    return gemini.structured(
        "evidence",
        """Review each abstract once for relevance to mechanisms or methods. Keep contradictions.
        The papers object maps each paper_id to its title and exact passages.
        Return one JSON object with reviews (array), gaps (array of strings) and verdict.
        For each paper include one review with paper_id, role (Significant, Inferential,
        Background or Exclude), stance (supports, contradicts or neutral), confidence
        (number 0 to 1), statement (specific claim) and passage_id (the best supporting
        passage key from that paper, e.g. P2S1 for paper P2).
        Example shape for one paper:
        {"reviews":[{"paper_id":"P1","role":"Inferential","stance":"neutral","confidence":0.6,
        "statement":"Specific claim from the selected passage","passage_id":"P1S1"}],
        "gaps":["Specific unresolved question"],"verdict":"ADEQUATE"}.
        Return all paper IDs exactly once, using your own assessments. Never copy or invent
        quotations or work IDs. Excluded papers only need paper_id and role.
        Use ADEQUATE if the papers ground testable hypotheses, not necessarily a proof.
        Otherwise use NEEDS_EVIDENCE and list the missing evidence in gaps.
        Limit gap claims to the supplied abstracts."""
        + (ALGORITHM_REVIEW if algorithms else "")
        + (PILOT_REVIEW if brief is not None else ""),
        {"question": question, "papers": catalog},
        check,
    )


MODES = {
    "discuss": "Discuss the current findings and answer the researcher's actual question.",
    "develop": """Develop an original theoretical construction. Carry out the requested
        derivations even when they are absent from the papers. Label new work as proposed
        and unverified. Give definitions, explicit equations or pseudocode, assumptions
        and a worked calculation where requested. For counterexamples give concrete
        input values, feasible alternatives and calculated objectives. Check dimensions,
        feasibility and arithmetic. Separate claims proved under assumptions from
        conjectures and empirical tests. Do not substitute a literature summary for a
        derivation. Include an additional JSON field check (string) describing a specific
        way to independently check the construction or its first unresolved step.""",
    "challenge": """Challenge the strongest version of the proposal. Identify the precise
        claim at risk, test its assumptions, and construct a concrete counterexample or
        discriminating experiment where possible. Compute both alternatives when comparing
        numerical examples. Distinguish a refutation from missing evidence. Give the
        strongest surviving claim and a correction. Include an additional JSON field check
        (string) specifying a decisive check and what result would change your assessment.""",
}


def answer(gemini, pack, science, history, turn):
    mode = turn.get("mode", "discuss")
    papers = {p["work_id"]: p for p in pack["papers"]}

    def check(v):
        text(v["answer"], "ANSWER")
        if len(v["answer"].strip()) < 60 or not v["evidence_links"]:
            raise ValueError()
        evidence_links(v["evidence_links"], papers)
        refs = {int(x) for x in re.findall(r"\[W(\d+)\]", v["answer"])}
        if refs != {x["work_id"] for x in v["evidence_links"]}:
            raise ValueError()
        result = {"answer": v["answer"], "evidence_links": v["evidence_links"]}
        if mode != "discuss":
            if not isinstance(v.get("check"), str) or not v["check"].strip():
                raise ReviewIssue("INCLUDE_INDEPENDENT_CHECK_STRING")
            text(v["check"], "CHECK")
            result["check"] = v["check"]
        return result

    paused = pack.get("verdict") == "NEEDS_EVIDENCE"
    return gemini.structured(
        "dialogue",
        """You are the MERIT scientific coordinator. Answer the last follow-up using the thread,
        proposals, synthesis and supplied abstracts. Discuss conflicting predictions, assumptions and gaps.
        You may construct original models and proofs. Do not claim to have run experiments,
        new searches or solvers. Cite each published source inline as [W123]
        using its real numeric work_id. Return {answer:string,evidence_links:[{work_id:integer,
        statement:string,excerpt:exact continuous abstract quote of at least 20 characters,
        relationship:supports|analogy|background|contradicts|constrains}]}. Use background for Background
        and contradicts for contradictory sources. Include at least one citation for
        background or a published finding. Never attribute a new derivation to a paper.
        Distinguish reported results from proposed tests. Cite the passage that directly
        supports each published result. For published numbers give the reported metric,
        comparator and evaluation scope together, or omit the number. You may calculate
        new examples with explicitly assumed values. Use plain text equations and keep
        the answer under 12,000 characters. Do not infer a
        causal effect of one design choice from a comparison of different systems.
        If a comparison is missing, label it as proposed. A single-pass pipeline alone
        does not establish joint optimization. A correctness proof does not establish
        a performance advantage. Recheck prior turns against the abstracts."""
        + "\n"
        + MODES[mode]
        + (
            " Only the pilot in pack.pilot was assessed. Treat the broader brief as"
            " context and label any extrapolation as unverified."
            if pack.get("pilot")
            else ""
        )
        + (
            " Evidence review paused before generation. No proposals or synthesis exist."
            " Discuss what the sources cover, limits, and possible narrower questions."
            " Treat gaps as limits of the reviewed sample. Never assert global absence."
            if paused
            else ""
        ),
        {
            "pack": pack,
            "mode": mode,
            "revision_feedback": science.get("revision_feedback"),
            "proposals": science.get("hypotheses"),
            "synthesis": science.get("synthesis"),
            "history": [
                {
                    "question": t["text"],
                    "answer": t["answer"],
                    "mode": t.get("mode", "discuss"),
                    "check": t.get("check"),
                }
                for t in history
                if t["state"] == "ANSWERED"
            ],
            "question": turn["text"],
        },
        check,
    )
