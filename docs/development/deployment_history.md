# Gateway release history

These records describe successful image builds.
They are not proof of production rollout.

Registry repository:

`registry.nersc.gov/m5216/domsoos/merit-gateway`

## December 2-4, 2026

| Stage | Resulting image SHA256 |
| --- | --- |
| website-cleanup-v1-y9h7iuh9 | a9cfae6886146b524a2636d2d12c4fb733f4cf0795fc72296489792268a830ba |
| website-assets-v2-acev27yu | 4859efef65adec5ace74440689074a41be0aa60b866779291a5619ba3e831c52 |
| website-forum-v4-6vsi868q | 96b865bf35932593ed056944a1e25ba9294d3dd3627e5f64053a53d9b8ea8374 |
| website-logos-v5-ncujru7c | 915680518685119867cfc1ce6b5ed908357bf8005cf2b945df9db855a19b2e1c |
| review-open-v1-vXsnREkX | 4834a2c86965e42d9a7d5aa0339c3ee4fb754b5a85634b8223114f71ca0a0c40 |
| review-extra3-v1-nqk0x2fv | fc5d9a14f3d51555b3132fcaaedb6a10f6ae5d0823b33b53d6ccd64f2e998dd1 |
| review-finish-all-v1-4OupdmcJ | 9e7e1fe6d7a4cd049f861787e1b02eb3daab4be0e08f9040ec2c62a872367a2a |

The initial cleanup image had a static asset regression
and is not a suitable deployment target.

Subsequent releases repaired workspace asset serving,
updated the approved interface, and revised review
assignment and completion behavior.

## Earlier releases

- `live-v113-eux9fr13`: live scientific dialogue pilot.
- `review-dec04-v124-fq2pdk8t`: review deadline update.

## Operational requirements

- Verify the actual serving image independently.
- Preserve authentication and persistent state.
- Never restore historical databases over new reviews.
- Never include production credentials or review
  databases in published source archives.
- Use exact image digests rather than mutable tags.

The image source and release manifest reconciliation
must be completed before treating this repository as
an independently deployable replacement.
