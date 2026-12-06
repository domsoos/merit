# CoSci integration

## Upstream implementation

Repository:
https://github.com/Kaimen-Inc/Co-Scientist

Pinned checkout revision:

cef5bcfec8820865855593b437a941005a9f961a

The integration uses the Kaimen open implementation,
not Google's proprietary AI co-scientist system.

## Verified local source modifications

The local tracked-file patch was inspected on
2026-12-06.

Patch SHA256:

a6f4763dc559cff7972f366ffddb4e346b43882fb06eac1abd4c63a8bc6a3252

### Generation agent

File: co_scientist/agents/generation.py

The maximum output-token budget was reduced
from 8192 to 4096 in the inspected checkout.

### Metareview agent

File: co_scientist/agents/metareview.py

The maximum output-token budget was reduced
from 8192 to 4096 in the inspected checkout.

### Supervisor

File: co_scientist/agents/supervisor.py

The research-goal parsing budget was increased
from 1024 to 2048 output tokens.

The system instruction explicitly requires the
record_research_plan tool and prohibits a
prose-only final response.

### OpenAI-compatible inference client

File: co_scientist/llm/openai_client.py

Named-function tool selection was observed to be
unreliable with Muse-Glimmer through the local
OpenAI-compatible serving interface.

For compatibility-mode requests targeting
muse-glimmer with a forced named tool:

1. Filter the exposed tools to the requested function.
2. Raise an error if the requested tool is absent.
3. Set tool_choice to required.

The change is scoped to the specified backend
and forced-tool request condition.

### Terminal tool execution

File: co_scientist/llm/tool_loop.py

The final forced-tool iteration reconstructs its
call specification from the original specification
rather than replaying the accumulated tool history.

The escalation procedure restricts terminal tools
and explicitly requires structured recording,
without further research-tool calls.

## Methodological implications

These changes affect inference compatibility,
output-token budgets, terminal action selection
and the conversational context of the final call.

They are disclosed as adaptations to the
upstream implementation.

In particular, reconstructing the terminal call
may omit information present in the accumulated
search transcript. This should not be described
as a purely transport-level modification.

## Experiment-specific overlays

The inspected upstream checkout is not necessarily
identical to every historical execution runtime.

Corrected ResearchBench generation and the materials
science community study use additional bridges,
prompt configurations and recovery overlays.

The 4096-token values above describe the inspected
checkout, not a verified universal experiment budget.

Experiment manifests must identify the exact runtime
source and settings used for each reported result.

## Additional configuration

The upstream checkout contained two untracked files:

- config/mosaic-glimmer.toml
- uv.lock

Their contents require inspection before publication.

## MERIT entry point

scripts/runners/cosci.py

## Validation status

The local source diff has been inspected.

Historical completed-run evidence and subsequent
canaries must be reconciled with exact runtime
source before claiming full experimental
reproducibility.
