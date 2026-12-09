# CoSci upstream integration

## Upstream implementation

- Repository: https://github.com/Kaimen-Inc/Co-Scientist.git
- Revision: cef5bcfec8820865855593b437a941005a9f961a
- License: Apache-2.0

## MERIT adaptations

The preserved patch modifies generation, metareview,
research planning, OpenAI-compatible tool selection,
and terminal tool execution.

See ../../docs/co_scientists/cosci.md for a detailed
description and methodological implications.

## Reconstruct the modified implementation

Run from the MERIT repository root:

    MERIT_ROOT="$(pwd -P)"

    git clone https://github.com/Kaimen-Inc/Co-Scientist.git cosci-upstream

    git -C cosci-upstream checkout --detach cef5bcfec8820865855593b437a941005a9f961a

    PATCH="$MERIT_ROOT/third_party/cosci/patches/glimmer_backend_compatibility.patch"

    git -C cosci-upstream apply --check "$PATCH"

    git -C cosci-upstream apply "$PATCH"

Use a fresh checkout rather than modifying an existing
experimental environment.

## Historical provenance

The modified upstream files have filesystem timestamps
of September 10, 2026, 01:10:10 UTC.

The patch was recovered and validated on December 6, 2026.

Both forward applicability against the pinned revision
and reverse applicability against the modified checkout
were verified.

This patch does not include later experiment-specific
runtime overlays.
