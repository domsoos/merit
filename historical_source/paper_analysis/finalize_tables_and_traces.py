import argparse, csv, hashlib, io, json, math, re, secrets, shutil, zipfile
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, median

SYSTEMS = ["direct", "cosci", "robin", "sakana"]

def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024**2), b""):
            h.update(block)
    return h.hexdigest()

def build_tables(bundle):
    with zipfile.ZipFile(bundle) as z:
        if len(z.namelist()) != len(set(z.namelist())):
            raise ValueError("DUPLICATE_ZIP_ENTRIES")
        manifest = json.loads(z.read("manifest.json"))
        if not manifest["generation_cohort_complete"]:
            raise ValueError("INCOMPLETE_CORRECTED_COHORT")
        if manifest["n_judged"] != 5468 or manifest["n_native"] != 5468:
            raise ValueError("EXPECTED_5468_RESULTS_AND_JUDGMENTS")
        for name, digest in manifest["file_sha256"].items():
            if hashlib.sha256(z.read(name)).hexdigest() != digest:
                raise ValueError("DATA_HASH_DIFFERS: " + name)

        def load(name):
            return json.loads(z.read(name))

        def report(name, expected, wrapped):
            value = load("components/" + name)
            if wrapped:
                if value["n"] != expected or not value["coverage_complete"]:
                    raise ValueError("INCOMPLETE_COMPONENT: " + name)
                value = value["score"]
            return value

        rows = list(csv.DictReader(io.StringIO(
            z.read("rb/generation-per-question.csv").decode()
        )))
        if len(rows) != 5468:
            raise ValueError("GENERATION_COVERAGE_DIFFERS")
        if len({(r["sample_id"], r["system"]) for r in rows}) != 5468:
            raise ValueError("DUPLICATE_GENERATION_RESULTS")

        generation, cohort = [], None
        for system in SYSTEMS:
            selected = [r for r in rows if r["system"] == system]
            ids = {r["sample_id"] for r in selected}
            if len(ids) != 1367 or (cohort is not None and ids != cohort):
                raise ValueError("UNPAIRED_GENERATION_COHORT")
            cohort = ids
            values = [float(r["score"]) for r in selected]
            if any(not math.isfinite(v) or not 0 <= v <= 5 for v in values):
                raise ValueError("INVALID_SCORE")
            generation.append(dict(
                method=system, n=1367, mean=mean(values), median=median(values)
            ))

        retrieval = []
        for label, name, wrapped in [
            ("BM25", "bm25-retrieval.json", False),
            (r"{\sc MERIT} selector (Glimmer)",
             "official-retrieve-official-glimmer.json", True),
            ("Qwen cosine", "semantic-retrieve-qwen-cosine.json", True),
            ("BM25 + Qwen RRF60", "semantic-retrieve-rrf.json", True),
        ]:
            value = report(name, 1367, wrapped)
            recalls = [
                float(value["summary"][stage]["gold"])
                for stage in ["round1", "round2"]
            ]
            if any(not math.isfinite(v) or not 0 <= v <= 1 for v in recalls):
                raise ValueError("INVALID_RECALL")
            retrieval.append(dict(
                method=label, n=1367, round1=recalls[0], round2=recalls[1]
            ))

        ranking, rank_ids = [], None
        for label, name, wrapped in [
            ("ROBIN comparator", "robin-ranking.json", False),
            ("BM25", "bm25-ranking.json", False),
            ("Qwen cosine", "semantic-ranking-qwen-cosine.json", True),
        ]:
            value = report(name, 1323, wrapped)
            ids = {r["sample_id"] for r in value["per_sample"]}
            if len(value["per_sample"]) != 1323 or len(ids) != 1323:
                raise ValueError("RANKING_COVERAGE_DIFFERS")
            if rank_ids is not None and ids != rank_ids:
                raise ValueError("RANKING_COHORT_DIFFERS")
            rank_ids = ids
            accuracy = float(value["summary"]["overall_accuracy"])
            if not math.isfinite(accuracy) or not 0 <= accuracy <= 1:
                raise ValueError("INVALID_ACCURACY")
            ranking.append(dict(method=label, n=1323, accuracy=accuracy))

        human = load("study/human-snapshot.json")
        expert = z.read("study/expert_results.tex").decode()

    lines = [
        r"\begin{table}[ht]",
        r"\centering\small",
        r"\begin{tabular}{lrr}",
        r"\toprule",
        r"\multicolumn{3}{l}{\textit{Inspiration retrieval ($n=1,367$)}} \\",
        r"\textbf{Method} & \textbf{Gold R1 (\%)} & \textbf{Gold R2 (\%)} \\",
    ]
    for r in retrieval:
        lines.append(
            r["method"]
            + f' & {100*r["round1"]:.2f} & {100*r["round2"]:.2f}'
            + r" \\"
        )
    lines += [
        r"\midrule",
        r"\multicolumn{3}{l}{\textit{Generation ($n=1,367$ per method)}} \\",
        r"\textbf{Method} & \textbf{Mean score} & \textbf{Median score} \\",
    ]
    for r, label in zip(generation, ["Direct", "CoSci", "ROBIN", "Sakana"]):
        lines.append(
            label + f' & {r["mean"]:.2f} & {r["median"]:.2f}' + r" \\"
        )
    lines += [
        r"\midrule",
        r"\multicolumn{3}{l}{\textit{Hypothesis ranking}} \\",
        r"\textbf{Method} & \textbf{Official acc. (\%)} & \textbf{Questions} \\",
    ]
    for r in ranking:
        lines.append(
            r["method"] + f' & {100*r["accuracy"]:.2f} & 1,323' + r" \\"
        )
    lines += [
        r"\bottomrule\end{tabular}",
        r"\caption{ResearchBench component evaluations. Retrieval reports "
        r"gold-paper recall after rounds 1 and 2 from the supplied 75-paper "
        r"pools. The Glimmer selector follows the benchmark window procedure. "
        r"Qwen cosine uses Qwen3-Embedding-4B; RRF60 fuses BM25 and Qwen "
        r"rankings. Generation supplies the question and all gold inspiration "
        r"titles and abstracts to each native method, and reports independent "
        r"Qwen3-32B reference-match scores (0--5). Ranking reports the official "
        r"overall\_accuracy across both presentation orders; the completed "
        r"ROBIN comparison is retained on the same frozen ranking cohort. "
        r"These component tests are separate from the C0--C4 expert study.}",
        r"\label{tab:researchbench}",
        r"\end{table}",
    ]
    metadata = dict(
        retrieval=retrieval, generation=generation, ranking=ranking,
        human_coverage=human, source_bundle_sha256=sha(bundle),
        configuration_sha256=manifest["configuration_sha256"],
    )
    return "\n".join(lines) + "\n", expert, metadata

def serving_export(bundle, root, outdir):
    with zipfile.ZipFile(bundle) as original:
        if any(n.startswith(("serving/", "updated-tables/"))
               for n in original.namelist()):
            raise ValueError("USE_ORIGINAL_RESULTS_BUNDLE_FOR_TRACE_EXPORT")

    destination = bundle.with_name(
        bundle.stem + "-with-serving-" + secrets.token_hex(3) + ".zip"
    )
    with bundle.open("rb") as src, destination.open("xb") as dst:
        shutil.copyfileobj(src, dst)

    files, sources, definitions, warnings = {}, {}, {}, []
    keep = re.compile(
        r"generation_tokens|prompt_tokens|num_requests_running|"
        r"num_requests_waiting|cache_usage|num_preemptions|request_success|"
        r"time_to_first_token|time_per_output_token|e2e_request_latency|"
        r"request_queue_time|request_prefill_time|request_decode_time"
    )
    count, metric_rows = 0, 0
    with zipfile.ZipFile(
        destination, "a", compression=zipfile.ZIP_DEFLATED
    ) as z:
        def add(path, name):
            path = Path(path)
            if not path.is_file():
                return
            digest = hashlib.sha256()
            with path.open("rb") as source, z.open(name, "w") as target:
                while block := source.read(1024**2):
                    digest.update(block)
                    target.write(block)
            files[name] = digest.hexdigest()
            sources[str(path)] = digest.hexdigest()

        requests = root / "reports/request-attempts.csv"
        if not requests.is_file():
            raise FileNotFoundError(requests)
        add(requests, "serving/request-attempts.csv")
        add(root / "settings.json", "serving/latest-settings.json")
        add(root / "reports/allocation-accounting.txt",
            "serving/allocation-accounting.txt")
        for pattern in [
            "*/allocation.json", "*/ready.json", "*/ended.json",
            "*/gpu.csv", "*/software-inventory.txt",
        ]:
            for p in sorted((root / "allocations").glob(pattern)):
                add(p, "serving/allocations/"
                    + str(p.relative_to(root / "allocations")))

        digest = hashlib.sha256()
        with z.open("serving/vllm-metrics.csv", "w") as target:
            def emit(values):
                text = io.StringIO(newline="")
                csv.writer(text).writerows(values)
                value = text.getvalue().encode()
                digest.update(value)
                target.write(value)

            emit([["job_id", "timestamp_ns", "replica", "prometheus_sample"]])
            for p in sorted((root / "allocations").glob("*/metrics/*.prom")):
                raw = p.read_bytes()
                sources[str(p)] = hashlib.sha256(raw).hexdigest()
                parts = p.stem.rsplit("-", 1)
                if len(parts) != 2 or not all(v.isdigit() for v in parts):
                    warnings.append(str(p))
                    continue
                selected = []
                for line in raw.decode().splitlines():
                    line = line.strip()
                    if line.startswith(("# HELP ", "# TYPE ")):
                        if keep.search(line):
                            definitions[line] = True
                    elif line and not line.startswith("#"):
                        name = line.split("{", 1)[0].split()[0]
                        if keep.search(name):
                            selected.append([
                                p.parent.parent.name, parts[0], parts[1], line
                            ])
                emit(selected)
                metric_rows += len(selected)
                count += 1
                if count % 2000 == 0:
                    print("METRIC_FILES_EXPORTED", count, flush=True)

        files["serving/vllm-metrics.csv"] = digest.hexdigest()
        for p in sorted(outdir.glob("*")):
            if p.is_file():
                add(p, "updated-tables/" + p.name)
        add(Path(__file__), "sources/finalize_tables_and_traces.py")
        metadata = dict(
            base_archive_sha256=sha(bundle),
            created_utc=datetime.now(timezone.utc).isoformat(),
            file_sha256=files, source_hashes=sources,
            metric_files=count, metric_rows=metric_rows,
            metric_definitions=sorted(definitions),
            unparsed_metric_filenames=warnings,
            interpretation=(
                "Configured limits are capacity ceilings. Use recorded "
                "timestamps and counters for observed concurrency and rate. "
                "Separate Glimmer, judge, controlled pilot, and production."
            ),
        )
        z.writestr(
            "serving/manifest.json",
            json.dumps(metadata, sort_keys=True, indent=2) + "\n",
        )
    print("ENRICHED_RESULTS_ZIP:", destination, flush=True)
    print("SIZE_MIB:", round(destination.stat().st_size / 1024**2, 2),
          "METRIC_ROWS:", metric_rows, flush=True)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--paper", type=Path, required=True)
    parser.add_argument("--root", type=Path)
    args = parser.parse_args()
    tex, expert, data = build_tables(args.bundle)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = args.paper / "corrected-v150/tables" / (
        stamp + "-" + secrets.token_hex(3)
    )
    out.mkdir(parents=True)
    (out / "researchbench_results.tex").write_text(tex)
    (out / "expert_results.tex").write_text(expert)
    data["table_generator_sha256"] = sha(__file__)
    (out / "table-data.json").write_text(
        json.dumps(data, sort_keys=True, indent=2) + "\n"
    )
    pointer = args.paper / "latest-corrected-table.tmp"
    pointer.write_text(str(out) + "\n")
    pointer.replace(args.paper / "latest-corrected-table.txt")
    print(tex)
    print("FRESH EXPERT TABLE:")
    print(expert)
    print("TABLE_DIRECTORY:", out, flush=True)
    if args.root:
        serving_export(args.bundle, args.root, out)
    print("NO_MODEL_CALLS; GPU_ALLOCATIONS=0; REVIEW_DATABASE_ACCESS=0")

if __name__ == "__main__":
    main()
