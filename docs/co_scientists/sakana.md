# Sakana integration

## Upstream implementation

Repository:
https://github.com/SakanaAI/AI-Scientist-v2

Pinned revision:
96bd51617cfdbb494a9fc283af00fe090edfae48

## Historical MERIT adaptations

The November 28 frozen native engine distinguished
successful scientific calls from attempted inference
calls through a runtime accounting overlay.

The November 29 recovery implementation additionally
introduced context-aware generation-budget recovery
for certain truncated expansion responses.

## Integrated accounting

The canonical engine reports:

- Recorded inference calls.
- Explicitly accepted responses.
- Explicitly rejected responses.
- Responses with unknown acceptance status.
- Token accounting completeness.

Legacy telemetry retains its original completion
gate when all acceptance metadata is unavailable.

Mixed acceptance metadata is rejected at the
completion boundary.

The rejected-response counter is not necessarily
the total number of provider retries, because
transport failures may be recorded separately.

## Validation

Isolated accounting assertions passed.

Full native execution, recovery, checkpointing
and provider-level accounting tests remain required.

Context-aware inference recovery is not yet
integrated into the canonical engine.

## Context-aware recovery profile

Set `MERIT_SAKANA_RECOVERY=1` to enable bounded recovery
of empty, length-truncated expansion responses.

The policy preserves the original generation budget for
the first two attempts. A third attempt requires a verified
served-model context limit and sufficient context headroom.

The optional `MERIT_SAKANA_API_KEY` supplies authentication
for this profile. Do not store real credentials in Git.

The legacy execution path remains available by default.
Failed inference attempts remain represented in telemetry.
Provider-level durable accounting and checkpoint integration
require additional validation.
