# MERIT ResearchBench contamination & benchmark freeze adapter

**No pagers; no GPU jobs; no model calls.** Tested with Python 3.12.

This prepares the one `Material Science` task in ResearchBench's official 12-item `tiny` generation split. Each output has:

- `task_input.json`: **research question only**. No benchmark gold hypotheses, gold inspirations, experiment details, or potentially leaky background survey.
- `sealed_reference.json`: the full original record for **evaluation only**. Never include this in the generation prompt or frozen EvidencePack. Preserve it outside model-visible paths; do not commit it.
- `manifest.json`: exact SHA-256 of input, source, and references; model revision; explicit not-paper-ready and missing-evidence flags.
- `registry_proposals.csv`: ready-to-review rows compatible with the earlier `task_registry.csv` header. Does not modify the user's registry. Publication/training cutoff fields intentionally left blank.

ResearchBench's **official composition task gives gold inspirations**; this adapter instead creates a **MERIT full-retrieval/question-only variant**, which MUST be labeled as a different protocol. For official benchmark comparability also run the paper's original three subtasks/protocol. Do not pass `sealed_reference.json` to any model. The tiny data are only for smoke tests.

On Perlmutter after copying this folder into `~/merit/experiments/mlsys2027/`:

```bash
cd "$HOME/merit"
PY="$PSCRATCH/merit/envs/core/bin/python"
FREEZER="$HOME/merit/experiments/mlsys2027/merit_researchbench_freeze"
PYTHONPATH="$FREEZER" "$PY" -m unittest discover -s "$FREEZER/tests" -v
RB="$PSCRATCH/merit/third_party/ResearchBench"
OUT="$PSCRATCH/merit/experiments/mlsys2027/researchbench/material-tiny-$(date -u +%Y%m%dT%H%M%SZ)"
"$PY" "$FREEZER/freeze_researchbench.py" --data "$RB/data/tiny/generation.jsonl" --output "$OUT" --discipline 'Material Science'
```

Only `task_input.json` is suitable to construct a MERIT generation goal. Once you also freeze and hash **pre-cutoff** retrieved evidence, produce new independent hypotheses (Direct/CoSci/Robin/Sakana), then run the C0/C1/C2 paired comparison on their saved `candidates.json`. Gold stays quarantined until blinded evaluation. Record provenance, model revision, costs, and independent evaluator IDs. Tiny examples are not paper results.

**Do not edit already frozen artifacts.** Choose a fresh unique output directory if repeating a run.
