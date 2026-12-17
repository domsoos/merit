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

from .provider import Failure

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


def review(gemini, question, corpus):
    pack = dict(
        corpus,
        claim=question,
        papers=[],
        gaps=["Abstracts only. No full-text or independent novelty audit."],
    )
    if not corpus["papers"]:
        pack.update(
            verdict="NEEDS_EVIDENCE",
            gaps=pack["gaps"] + ["No eligible abstracts retrieved."],
        )
        return pack

    def check(value):
        rows = value["reviews"]
        items(rows, "REVIEWS")
        if len(rows) != len(corpus["papers"]) or {x["work_id"] for x in rows} != {
            p["work_id"] for p in corpus["papers"]
        }:
            raise ValueError()
        items(value["gaps"], "GAPS")
        for gap in value["gaps"]:
            text(gap, "GAP")
        if value["verdict"] not in ("ADEQUATE", "NEEDS_EVIDENCE"):
            raise ValueError()
        accepted = []
        for row in rows:
            if type(row["work_id"]) is not int:
                raise ValueError()
            paper = next(p for p in corpus["papers"] if p["work_id"] == row["work_id"])
            if row["role"] == "Exclude":
                continue
            if (
                row["role"] not in ("Significant", "Inferential", "Background")
                or row["stance"] not in ("supports", "contradicts", "neutral")
                or type(row["confidence"]) not in (int, float)
                or not 0 <= row["confidence"] <= 1
            ):
                raise ValueError()
            excerpt = " ".join(row["excerpt"].split())
            if len(excerpt) < 20 or excerpt not in " ".join(paper["abstract"].split()):
                raise ValueError()
            text(row["statement"], "STATEMENT")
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
        if verdict == "NEEDS_EVIDENCE" and len(gaps) == 1:
            raise ValueError()
        return dict(pack, papers=accepted, verdict=verdict, gaps=gaps)

    return gemini.structured(
        "evidence",
        """Review each abstract once for mechanistic relevance, independently of any desired outcome.
        Return {reviews:[{work_id:integer,role:Significant|Inferential|Background|Exclude,
        stance:supports|contradicts|neutral,confidence:number from 0 to 1,statement:string,excerpt:string}],
        gaps:[specific missing evidence],verdict:ADEQUATE|NEEDS_EVIDENCE}.
        Quote one exact continuous passage of 20+ characters per retained paper. Keep contradictions.
        Use NEEDS_EVIDENCE if the corpus cannot ground testable hypotheses about the question.
        Adequate grounding does not imply experimental proof.""",
        {"question": question, "papers": corpus["papers"]},
        check,
    )


def answer(gemini, pack, science, history, turn):
    papers = {p["work_id"]: p for p in pack["papers"]}

    def check(v):
        text(v["answer"], "ANSWER")
        if len(v["answer"].strip()) < 60 or not v["evidence_links"]:
            raise ValueError()
        evidence_links(v["evidence_links"], papers)
        refs = {int(x) for x in re.findall(r"\[W(\d+)\]", v["answer"])}
        if refs != {x["work_id"] for x in v["evidence_links"]}:
            raise ValueError()
        return {"answer": v["answer"], "evidence_links": v["evidence_links"]}

    return gemini.structured(
        "dialogue",
        """You are the MERIT scientific coordinator. Answer the last follow-up using the thread,
        proposals, synthesis and supplied abstracts. Discuss conflicting predictions, assumptions and gaps.
        Never claim a new investigation or experimental validation. Cite each source inline as [W123]
        using its real numeric work_id. Return {answer:string,evidence_links:[{work_id:integer,
        statement:string,excerpt:exact continuous abstract quote of at least 20 characters,
        relationship:supports|analogy|background|contradicts|constrains}]}. Use background for Background
        and contradicts for contradictory sources. Include at least one citation.""",
        {
            "pack": pack,
            "proposals": science.get("hypotheses"),
            "synthesis": science.get("synthesis"),
            "history": [
                {"question": t["text"], "answer": t["answer"]}
                for t in history
                if t["state"] == "ANSWERED"
            ],
            "question": turn["text"],
        },
        check,
    )
