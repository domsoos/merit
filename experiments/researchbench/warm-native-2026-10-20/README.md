# ResearchBench warm-native experiment — 2026-10-20

## Experiment

Frozen 1,367-question ResearchBench question-only baseline.

Worklist SHA256:
ebcac77042682ca01f75af355717ae96fbd40e49b27bd1228668fdb3559429bd

Frameworks:
- Direct
- CoSci
- Robin
- Sakana

Serving:
- Muse-Glimmer-30B
- Two long-lived vLLM replicas
- Four A100 GPUs total
- Tensor parallelism 2 per replica

## Confirmed results

The four original warm-pilot questions completed:

- 75
- 161
- 275
- 388

All four native frameworks passed for these questions.

Question 275:
- Sakana attempt 001 was interrupted.
- Attempt 002 failed due to malformed JSON.
- Attempt 003 succeeded using the isolated retry-v2 variant.
- Final completion: 2026-10-20 09:45:29 PDT.

The isolated retry-v2 unit test passed, but no live malformed
response was observed being recovered by its retry branch.

Other launched benchmark questions require final result-manifest
reconciliation before inclusion in completion counts.

## Archived implementation artifacts

- sakana-json-retry-v2.patch:
  Experimental two-retry response-extraction patch.
- rolling-dispatcher-v1.py:
  Experimental seven-slot rolling scheduler.
- sakana-retry-v2-provenance.json:
  Source hashes and variant metadata for question 275.

These artifacts are preserved for reproducibility. They have NOT
been reviewed or certified as production implementations.

## Research integrity

Question 275's successful Sakana output must retain its retry-v2
variant provenance. Do not silently classify it as an unmodified
baseline run.

The results, model weights, runtime logs, raw responses, and
Slurm-specific state remain outside the Git repository.
