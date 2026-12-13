# Reproducibility

MERIT distinguishes three levels of reproduction.

## 1. Frozen-result reproduction

Regenerate reported statistics, figures and tables
from approved experimental exports without new
model calls.

## 2. Methodological reproduction

Run a small benchmark subset using the documented
models, native adapters, grounding procedures,
community protocols and evaluation methods.

## 3. Full experimental reproduction

Repeat the complete experimental campaigns using
pinned datasets, model revisions, upstream code,
execution configurations and evaluation protocols.

## Experimental contracts

The corrected ResearchBench campaign contains:

- 1,367 inspiration retrieval questions.
- 1,367 hypothesis composition questions.
- Four native generation methods.
- 5,468 accepted generation outputs.
- 1,323 hypothesis ranking questions.

The historical question-only generation campaign
must remain separate from the corrected
reference-inspiration-conditioned campaign.

Human evaluation data must be exported through
approved, privacy-preserving analysis procedures.
Production review databases and private reviewer
artifacts are not public reproduction dependencies.

## Commands, prompts, and result artifacts

### Verify the dialogue and scientific execution code

From the repository root, activate the MERIT core Python environment and run:

    PYTHONPATH="$PWD/services/gateway/live:$PWD/src:$PWD" python -B -m unittest -q services.gateway.live.test_live tests.test_research_revisions tests.test_scientific_execution

The submission worktree ran 25 tests with one skip. This command exercises the
software regression suite. Live website dialogue additionally requires a new
scientist turn, a worker answer, and the reply displayed in the same thread.

### Prompt and source records

- [Robin prompt definitions](src/merit/backends/robin/prompts.py)
- [Sakana prompt definitions](src/merit/backends/sakana/prompts.py)
- [Community protocol prompts](src/merit/community/protocols/community_prompts.py)
- [Community protocol provenance](src/merit/community/protocols/provenance.json)
- [Native backend provenance](src/merit/backends/native_auth_provenance.json)
- [CoSci upstream provenance](third_party/cosci/provenance.json)
- [Pinned upstream revisions](config/provenance/upstream-revisions.toml)

These files identify prompt definitions and source revisions. Reconstructing a
specific request also requires its ordered input messages or rendering inputs,
model and tokenizer revisions, response schema where applicable, and generation
settings. A request checksum allows a reconstructed request to be compared
against the recorded request.

### ResearchBench result index

| Result | Inputs and outputs to identify | Reproduction command to recover |
| --- | --- | --- |
| Inspiration retrieval | Question and candidate snapshot, reference labels, ordered rankings for each method | Generate rankings, then recompute each reported hit rate at its stated cutoff |
| Hypothesis composition | Corrected reference inspirations, question IDs, method IDs, 5,468 accepted native outputs, and evaluation inputs | Run each native generator with the recorded conditioning, then aggregate evaluations |
| Hypothesis ranking | The 1,323 ranking questions, candidate hypotheses, reference ordering or labels, and predictions | Run each ranker and recompute the reported ranking metrics |

For each reported table or figure, record the input artifact and checksum,
the exact command and working directory, the output artifact, and the expected
counts or metric values. For model generation, record the seed and decoding
settings and retain the frozen output used in the paper. For dialogue and
adaptive retrieval, retain the turn order, selected paper IDs, retry decisions,
and stop reason. Label recovered records as captured during execution,
reconstructed from pinned inputs, or unavailable.

### Frozen inspiration-retrieval results

From the repository root, run `python experiments/researchbench/frozen/verify_retrieval_table.py` to verify the bundled aggregate CSV against its recorded checksum and print all four table rows. This check runs offline with the Python standard library.

The [retrieval artifact manifest](config/provenance/researchbench-retrieval-artifacts.json) records the campaign-relative paths, byte sizes, and SHA-256 hashes of the corrected table, table data, frozen figure input, Glimmer and Qwen reports, and comparison manifest. The frozen CSV reports 1,367 questions per method. Multiplying its HR columns by 100 and rounding to two decimal places reproduces the corrected table entries of 81.72% HR@15 for the MERIT selector and 43.13% HR@3 for BM25 + Qwen RRF60. Independent recomputation from per-question predictions requires the scoring inputs and aggregation procedure. The manifest identifies the frozen artifacts; access to their contents is required for reproduction.

### Frozen paper figures and tables

The archived wide-layout renderer is in `experiments/paper/`. With the matching
frozen results bundle available, run this command from the repository root:

    python experiments/paper/paper_figures.py --bundle /path/to/results.zip --out reproduced --layout wide

The verified rerender used Python 3.12.13, NumPy 2.5.5,
and Matplotlib 3.11.2. Seven selected table, data, and index
files matched the historical outputs byte-for-byte. The figure inventory
matched across 52 files. Of 26 PNGs compared,
26 matched pixel-for-pixel.

The [verification record](experiments/paper/frozen-render-verification.json)
contains the input bundle checksum, source hashes, and comparison results.
The historical input bundle includes private study inputs and is held separately.
The bundled retrieval-table check above runs without that archive.

## Status

Environment specifications, source revision
manifests, frozen-result exports and executable
reproduction instructions are being recovered.

This document describes the reproduction contract;
it does not yet provide a validated end-to-end
installation or reproduction procedure.
