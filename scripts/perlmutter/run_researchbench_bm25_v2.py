#!/usr/bin/env python3
"""Question-only BM25 baseline for ResearchBench retrieval."""

import argparse
import csv
import hashlib
import json
import math
import random
import re
import time

from collections import Counter, defaultdict
from pathlib import Path

TOKEN = re.compile(r"[a-z0-9]+")

LABELS = (
    "gold",
    "negative_t1",
    "negative_t2",
    "negative_t3",
    "negative_unknown",
)


def words(value):
    return TOKEN.findall(str(value or "").lower())


def norm_doi(value):
    return re.sub(
        r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)",
        "",
        str(value or "").strip().lower(),
    )


def rank_bm25(question, candidates):
    docs = [
        Counter(
            words(
                str(c.get("title") or "")
                + " "
                + str(c.get("abstract") or "")
            )
        )
        for c in candidates
    ]

    terms = set(words(question))
    dfs = Counter()

    lengths = [sum(d.values()) for d in docs]
    mean_length = max(
        sum(lengths) / len(lengths),
        1.0,
    )

    for d in docs:
        dfs.update(d.keys() & terms)

    n = len(docs)

    idf = {
        w: math.log1p(
            (n - f + 0.5) / (f + 0.5)
        )
        for w, f in dfs.items()
    }

    scores = []

    for d, length in zip(docs, lengths):
        denom_base = 1.2 * (
            0.25 + 0.75 * length / mean_length
        )

        score = sum(
            idf[w] * (2.2 * d[w]) /
            (d[w] + denom_base)
            for w in terms
            if d[w] and w in idf
        )
        scores.append(score)

    return scores


def pick(scores, indices, n):
    return sorted(
        indices,
        key=lambda i: (-scores[i], i),
    )[:n]


def ratio(rows, key):
    denominator = sum(
        row["gold_total"] for row in rows
    )

    if denominator == 0:
        return None

    numerator = sum(
        row[key] for row in rows
    )

    return numerator / denominator


def doi_bootstrap(
    rows,
    key,
    repeats=500,
    seed=20261016,
):
    groups = defaultdict(lambda: [0, 0])

    for row in rows:
        group = groups[row["target_doi"]]
        group[0] += row[key]
        group[1] += row["gold_total"]

    items = list(groups.values())
    rng = random.Random(seed)
    simulations = []

    for _ in range(repeats):
        numerator = 0
        denominator = 0

        for __ in range(len(items)):
            a, b = items[
                rng.randrange(len(items))
            ]
            numerator += a
            denominator += b

        simulations.append(
            numerator / denominator
            if denominator else 0.0
        )

    simulations.sort()

    return [
        simulations[int((repeats - 1) * p)]
        for p in (0.025, 0.975)
    ]


def sha256_file(path):
    h = hashlib.sha256()

    with path.open("rb") as f:
        for chunk in iter(
            lambda: f.read(1024 * 1024),
            b"",
        ):
            h.update(chunk)

    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(
        description=__doc__
    )

    parser.add_argument(
        "--input",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
    )

    parser.add_argument(
        "--max-tasks",
        type=int,
        default=0,
        help="0 means evaluate every task",
    )

    args = parser.parse_args()
    started = time.perf_counter()

    args.output_dir.mkdir(
        parents=True,
        exist_ok=False,
    )

    rows = []

    aggregate = {
        "all": Counter(),
        "round1": Counter(),
        "round2": Counter(),
    }

    unique_titles = set()
    unique_texts = set()

    predictions = (
        args.output_dir / "predictions.jsonl"
    )

    with (
        args.input.open(encoding="utf-8") as source,
        predictions.open("w", encoding="utf-8") as out,
    ):
        for line_number, line in enumerate(
            source, 1
        ):
            if not line.strip():
                continue

            obj = json.loads(line)

            candidates = obj.get("candidates")

            if (
                not isinstance(candidates, list)
                or len(candidates) != 75
            ):
                raise ValueError(
                    f"Line {line_number}: "
                    "expected 75 candidates"
                )

            if not all(
                isinstance(c, dict)
                for c in candidates
            ):
                raise ValueError(
                    f"Line {line_number}: "
                    "invalid candidate structure"
                )

            doi = norm_doi(obj.get("doi"))

            if not doi:
                raise ValueError(
                    f"Line {line_number}: missing DOI"
                )

            labels = [
                str(c.get("label") or "")
                for c in candidates
            ]

            if any(
                label not in LABELS
                for label in labels
            ):
                raise ValueError(
                    f"Line {line_number}: unknown label"
                )

            scores = rank_bm25(
                obj.get("research_question") or "",
                candidates,
            )

            # Grouped selection:
            # 75 -> 15 -> 3
            # Five groups of 15 candidates.
            round1 = [
                i
                for start in range(0, 75, 15)
                for i in pick(
                    scores,
                    range(start, start + 15),
                    3,
                )
            ]

            round2 = pick(
                scores,
                round1,
                3,
            )

            # Flat ranking controls.
            flat15 = pick(
                scores, range(75), 15
            )

            flat3 = pick(
                scores, range(75), 3
            )

            for candidate, label in zip(
                candidates, labels
            ):
                title = " ".join(
                    words(candidate.get("title"))
                )

                abstract = " ".join(
                    words(candidate.get("abstract"))
                )

                unique_titles.add(
                    hashlib.sha256(
                        title.encode()
                    ).digest()
                )

                unique_texts.add(
                    hashlib.sha256(
                        (
                            title + "\0" + abstract
                        ).encode()
                    ).digest()
                )

                aggregate["all"][label] += 1

            for i in round1:
                aggregate["round1"][labels[i]] += 1

            for i in round2:
                aggregate["round2"][labels[i]] += 1

            row = {
                "sample_id": obj.get("sample_id"),
                "target_doi": doi,
                "discipline": obj.get("discipline"),
                "gold_total": labels.count("gold"),
                "gold_round1": sum(
                    labels[i] == "gold"
                    for i in round1
                ),
                "gold_round2": sum(
                    labels[i] == "gold"
                    for i in round2
                ),
                "gold_flat15": sum(
                    labels[i] == "gold"
                    for i in flat15
                ),
                "gold_flat3": sum(
                    labels[i] == "gold"
                    for i in flat3
                ),
            }

            rows.append(row)

            out.write(
                json.dumps({
                    "sample_id": row["sample_id"],
                    "target_doi": doi,
                    "round1_candidate_positions": round1,
                    "round2_candidate_positions": round2,
                    "flat15_candidate_positions": flat15,
                    "flat3_candidate_positions": flat3,
                }) + "\n"
            )

            if (
                args.max_tasks
                and len(rows) >= args.max_tasks
            ):
                break

    if not rows:
        raise ValueError(
            "No ResearchBench records evaluated"
        )

    csv_path = args.output_dir / "per_task.csv"

    with csv_path.open(
        "w", newline=""
    ) as f:
        writer = csv.DictWriter(
            f,
            fieldnames=list(rows[0]),
        )

        writer.writeheader()
        writer.writerows(rows)

    summary = {
        "protocol": (
            "BM25 question vs title+abstract; "
            "grouped 75->15->3"
        ),
        "source_sha256": sha256_file(
            args.input
        ),
        "task_count": len(rows),
        "unique_target_dois": len({
            row["target_doi"]
            for row in rows
        }),
        "candidate_occurrences":
            aggregate["all"].total(),
        "unique_normalized_titles":
            len(unique_titles),
        "unique_normalized_title_abstract_pairs":
            len(unique_texts),
        "gold_hit_ratio_round1":
            ratio(rows, "gold_round1"),
        "gold_hit_ratio_round2":
            ratio(rows, "gold_round2"),
        "gold_hit_ratio_flat15":
            ratio(rows, "gold_flat15"),
        "gold_hit_ratio_flat3":
            ratio(rows, "gold_flat3"),
        "gold_hit_ratio_cluster_bootstrap_95ci_round1":
            doi_bootstrap(
                rows, "gold_round1"
            ),
        "gold_hit_ratio_cluster_bootstrap_95ci_round2":
            doi_bootstrap(
                rows, "gold_round2"
            ),
        "per_discipline": {},
        "label_occurrences":
            dict(aggregate["all"]),
        "negative_selection_rates": {
            stage: {
                label: (
                    aggregate[stage][label]
                    / aggregate["all"][label]
                    if aggregate["all"][label]
                    else None
                )
                for label in LABELS
                if label != "gold"
            }
            for stage in (
                "round1", "round2"
            )
        },
        "elapsed_seconds":
            time.perf_counter() - started,
        "max_tasks": args.max_tasks,
    }

    disciplines = sorted({
        str(row["discipline"])
        for row in rows
    })

    for discipline in disciplines:
        subset = [
            row
            for row in rows
            if str(row["discipline"])
            == discipline
        ]

        summary["per_discipline"][
            discipline
        ] = {
            "tasks": len(subset),
            "gold_hit_ratio_round1":
                ratio(subset, "gold_round1"),
            "gold_hit_ratio_round2":
                ratio(subset, "gold_round2"),
        }

    summary_path = (
        args.output_dir / "summary.json"
    )

    summary_path.write_text(
        json.dumps(summary, indent=2) + "\n"
    )

    print("RESULT=PASS")
    print("TASKS=", summary["task_count"])
    print(
        "GOLD_ROUND1=",
        summary["gold_hit_ratio_round1"],
    )
    print(
        "GOLD_ROUND2=",
        summary["gold_hit_ratio_round2"],
    )
    print(
        "UNIQUE_TITLE_ABSTRACT_PAIRS=",
        summary[
            "unique_normalized_title_abstract_pairs"
        ],
    )
    print(
        "SECONDS=",
        round(
            summary["elapsed_seconds"], 2
        ),
    )
    print("SUMMARY=", summary_path)


if __name__ == "__main__":
    main()
