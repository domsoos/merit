# AI co-scientist integrations

MERIT compares Direct Glimmer, CoSci, Robin and
Sakana using a shared inference backend.

## Integration entry points

| Method | Runner |
| --- | --- |
| Direct | `scripts/runners/direct_openai.py` |
| CoSci | `scripts/runners/cosci.py` |
| Robin | `scripts/runners/robin_runner.py` |
| Sakana | `scripts/runners/sakana_runner.py` |

Adapter configuration and registration are located
under `src/merit/adapters/`.

## Shared inference backend

Historical Muse-Glimmer-30B model revision:

`a4e59da52a7bc87ae7251dd5545c0dd437c44b68`

The exact configuration for a particular experiment
must be obtained from its execution manifest.

## Provenance requirements

Each native integration must document:

- Original repository and upstream commit.
- MERIT runner and adapter implementation.
- Source patches and execution overlays.
- Prompt and grounding modifications.
- Tool and inference backend modifications.
- Token limits, termination and retry behavior.
- Known deviations from the original implementation.
- Validation results and experimental configuration.

Upstream commits and complete source modifications
are being recovered from the original checkouts
and frozen execution artifacts. This document does
not yet claim an exhaustive adaptation inventory.

## Benchmark input contracts

Question-only generation and reference-inspiration-
conditioned generation are distinct protocols.

The corrected ResearchBench composition experiment
supplies reference inspiration titles and abstracts
to all four generation methods while withholding
the target hypothesis from the generation input.
