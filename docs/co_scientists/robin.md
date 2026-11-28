# Robin integration

## Recovered MERIT engine modification

Recover complete pairwise judgments from saved CSV when upstream processing is incomplete. Validate candidate identities, comparison coverage, reasoning and consistency before applying the existing choix ranking estimator.

## Historical provenance

- Stage: `rb-frozen-v122`
- Observed artifact date: 2026-11-28 UTC
- Changed function: `rank_candidates`
- Previous MERIT engine SHA256: `3bc657e77e86a45863f410170c56a43dbdcac818dfd93f95daffa0bc42aef3d1`
- Recovered engine SHA256: `ad49b3078ecef856bc84a9d7efb4583d317de6cfe591d13d795ab4840acc7910`

## Validation

Python syntax and the unchanged public function signatures were verified. Unrelated module definitions were preserved.

Runtime and numerical regression testing remain required before release.

This documents a recovered MERIT modification, not the complete difference from upstream.
