# MERIT communication ablation starter — C0/C1/C2

This script reads the existing `community/candidates.json` and `community/result.json`. It never modifies source run files, calls Slurm, or launches a model. It **will** call an already running model endpoint in `--backend live` mode.

**Status:** Experimental starter; mock and historical replay outputs must NOT be reported as benchmark findings. Original LiFePO4 recovery run lacks its original request and frozen evidence record; preserve it for engineering tests only.

## Modes

- `c0`: independent portfolio (no extra LLM calls)
- `c1`: synthesis-only (one LLM call; **no reviews**)
- `c2`: four blinded central-review calls (one per alias) followed by synthesis. These calls use the shared model; they are not direct CoSci/Robin/Sakana peer-to-peer interactions.

Run mock validation with `--mode all --backend mock`. The mock outputs deliberately contain `SYNTHETIC TEST ONLY` and missing token counts. This verifies file handling and schemas, not scientific quality. Run `--mode c2 --backend replay` with the three historical `--source-*` arguments to copy the previously recorded C2 artifacts and token measurements. There is **no historical C1 artifact**, so C1 must be generated with a running model for a real comparison.

## CLI (Perlmutter, Python 3.12)

From your repo root, use the commands in the ChatGPT response accompanying this package. All commands avoid pagers and interactive viewers.

Live mode requires an **already running** vLLM OpenAI-compatible chat endpoint, a **frozen** `--evidence-file`, and an explicit `--model-revision`. Never connect it to `merit-api.lbl.gov` over HTTP; target the local, private vLLM endpoint. The script makes at most six chat calls in `--mode all`: one C1 synthesis, four C2 reviews, one C2 synthesis. It does not start a GPU job itself.

## Experiment quality checks before reporting C0/C1/C2

1. Freeze original request, paper IDs and EvidencePack file with hashes; record model training cutoff, model checkpoint/revision, decoding, and random seed.
2. For C0/C1/C2, reuse the **same** original candidates; compare source hashes. The historical fixture here is not eligible for publication as a fresh paired result.
3. Keep stages independent: C1 must never see C2 reviews or any synthesis. C2 reviewers focus on anonymous candidate aliases using the same evidence.
4. C0 returns four hypotheses while C1/C2 return one. Do not directly compare best-of-four against one without explicitly controlling evaluation units; score portfolio coverage and candidate quality separately.
5. Aggregate full cost = shared literature retrieval + initial generation + marginal mode cost. Marginal cost alone is not the total system cost. Sum-of-call seconds is **not** automatically end-to-end wall time for concurrent stages.
6. All model-based grades must be independently audited. Contamination and literature chronology require a separate evaluation protocol.
7. Pin and audit the exact prompt protocol. This experiment runner implements a comparable *centralized blind review*, not necessarily the exact prompts of historical `run_community`.

## Safety

Do not commit credential files or private keys. Do not use `git add .`. Never use pagers (`less`, `more`, default `git diff`). No shell comment-only lines within copy/paste command blocks.
