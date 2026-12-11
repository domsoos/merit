# MERIT Contamination Pilot v1 (October 2026)

CPU-only target probe preparation and **labeled FTD-reference diagnostic**; optional future GPU-only Min-K%++ Glimmer scorer. Does not certify evaluation questions uncontaminated.

## On Perlmutter: install and CPU tests

```bash
cd "$HOME/merit"
unzip -n MERIT_Contamination_Pilot_v1.zip -d experiments/mlsys2027/contamination
PY="$PSCRATCH/merit/envs/core/bin/python"
PILOT="$HOME/merit/experiments/mlsys2027/contamination/merit_contam_v1"
PYTHONPATH="$PILOT" "$PY" -m unittest discover -s "$PILOT/tests" -v
```

## Create evaluation-only probes (no GPU)

```bash
RB="$PSCRATCH/merit/third_party/ResearchBench/data/tiny"
PROBES="$PSCRATCH/merit/experiments/mlsys2027/contamination/material-probes-$(date -u +%Y%m%dT%H%M%SZ)"
"$PY" "$PILOT/prepare_targets.py" --generation "$RB/generation.jsonl" --papers "$RB/papers.jsonl" --discipline 'Material Science' --output-dir "$PROBES"
```

DO NOT pass `target_probes_EVALUATION_ONLY.jsonl` or `gold_hypothesis_proxy` to MERIT as evidence or prompt. Dataset DOI/paper match and genuine abstract availability are audited separately. Gold-hypothesis text is a weak *proxy*, not proof that the discovery was in the training data.

## CPU: reference sanity check on published FTD labeled statistics

```bash
find "$PSCRATCH/merit/third_party/FTD/statistics" -maxdepth 1 -type f -name '*.txt' -print | head -12
FTD_STATS="$PSCRATCH/merit/third_party/FTD/statistics/pythia-2.8b_WikiMIA.txt"
if test -f "$FTD_STATS"; then "$PY" "$PILOT/ftd_reference_check.py" --statistics "$FTD_STATS" --output "$PSCRATCH/merit/experiments/mlsys2027/contamination/ftd_reference_check_$(date -u +%Y%m%dT%H%M%SZ).json"; else echo FTD_STATS_NOT_FOUND; fi
```

Note: the FTD repository's `clean_data.py` and `FTD.py` use `eval()` on statistics text; **do not run them unchanged on untrusted files**. This probe inspection uses `ast.literal_eval` with a narrowly permitted `inf` literal. It reports labeled reference Min-K%++ 20% AUROC, feature completeness, and no FDR claims. It is not a reproduction of the complete FTD selection method.

## Glimmer forward-only Min-K%++ (future, GPU allocation required)

```bash
"$PY" "$PILOT/minkpp_glimmer.py" --inputs "$PROBES/target_probes_EVALUATION_ONLY.jsonl" --model "$PSCRATCH/models/Muse-Glimmer-30B" --revision a4e59da52a7bc87ae7251dd5545c0dd437c44b68 --output "$PROBES/minkpp_glimmer.jsonl" --dry-run
```

For live GPU scoring: **only inside an approved Slurm allocation with >=2 GPUs and compatible installed PyTorch, Transformers and Accelerate**; remove `--dry-run` and submit to Slurm after explicit cost approval. Do not run the 30B model on login nodes. Scores may be weak, uncalibrated, and incomparable across domains; their sign is `higher = stronger membership signal` for the original Min-K%++ statistic. `model_revision_declared` is metadata supplied by the user, not an independently verified exact checkpoint hash.

## Scientific stages not yet done

- Verify model pretraining cutoff (or disclose unknown), exact model/tokenizer hash, abstract publication date, historical target answer leakage, EvidencePack freeze/cutoff.
- Obtain full ResearchBench permissions and a representative materials cohort. Tiny split = 1 material science task and **not** a valid FTD calibration cohort.
- Reproduce full FTD under a safe statistics reader, with labeled matched members/non-members, locked feature directions and split, and evaluate empirical false-discovery rate across replicates. Only claim theoretical FDR guarantees if the necessary null calibration/dependence assumptions can be justified.
- Run the same contamination checks on all generation/review/synthesis model checkpoints if these differ.

## Optional GPU execution, only after reviewing preflight output and charges

NERSC documented `shared` QOS for one or two GPUs and `gpu&hbm80g` nodes; the script requests 2 allocated GPUs for up to 1 hour and can consume project GPU allocation. This is a **small feasibility smoke test**, not a full MIA study. After CPU dry-run succeeds and you have checked `torch`, `transformers`, and `accelerate` availability:

```bash
PROBES_FILE="$PROBES/target_probes_EVALUATION_ONLY.jsonl"
RESULT_FILE="$PROBES/minkpp_glimmer.jsonl"
sbatch --export=ALL,PROBES_FILE="$PROBES_FILE",RESULT_FILE="$RESULT_FILE" "$PILOT/glimmer_minkpp_2gpu.slurm"
```

Before submission: review the script's allocation account (`m5216_g`), job walltime, checkpoint license, and project GPU budget. If the checkpoint is not loadable with `transformers` or needs alternative dependencies, inspect the failure logs and adapt deliberately rather than retrying blindly. Never score full training datasets on login nodes. The script does not run itself upon unzip or CPU tests.
