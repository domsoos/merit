# Upstream implementation provenance

Verified checkout inventory: December 6, 2026.

## CoSci

- Repository: https://github.com/Kaimen-Inc/Co-Scientist
- Revision: `cef5bcfec8820865855593b437a941005a9f961a`
- Commit timestamp: 2026-08-03T09:19:30-04:00
- Branch: main

The local checkout contains modifications to:

- `co_scientist/agents/generation.py`
- `co_scientist/agents/metareview.py`
- `co_scientist/agents/supervisor.py`
- `co_scientist/llm/openai_client.py`
- `co_scientist/llm/tool_loop.py`

The captured tracked-file patch contains 6,326 bytes.
Two untracked files were also observed.

The complete patch and untracked source must be
reviewed before publication. This inventory does not
establish that the current checkout matches every
historical execution.

MERIT integrates the Kaimen open implementation.
It must not be described as access to Google's
original proprietary AI co-scientist implementation.

## Robin

- Repository: https://github.com/Future-House/robin
- Revision: `4a5cce310f3bc7663a67117db88af43b84733ffe`
- Commit timestamp: 2026-04-21T16:58:37-07:00

The upstream checkout was clean and detached at
the time of the audit.

MERIT-specific changes also exist in runners,
backend implementations and frozen runtime overlays.
A clean upstream checkout is not evidence that the
experimental implementation was unmodified.

## Sakana

- Repository: https://github.com/SakanaAI/AI-Scientist-v2
- Revision: `96bd51617cfdbb494a9fc283af00fe090edfae48`
- Commit timestamp: 2025-12-19T08:46:31+01:00

The upstream checkout was clean and detached at
the time of the audit.

MERIT-specific engine, checkpoint, timeout and
recovery modifications must be reconstructed from
the experimental runtime sources.

## Direct Glimmer

Direct inference provides a common-backend baseline
rather than an independent upstream agent framework.

Historical Muse-Glimmer-30B revision:

`a4e59da52a7bc87ae7251dd5545c0dd437c44b68`

Experiment-specific manifests remain authoritative
for the exact model and execution configuration.

## Scientific interpretation

The MERIT comparison uses adapted implementations.
It does not establish the performance of each original
system under its original model and infrastructure.

See `config/provenance/upstream-revisions.toml`
for machine-readable checkout provenance.
