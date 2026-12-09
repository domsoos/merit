"""V85: checkpoint-compatible recovery for truncated Sakana score_root.

Uses unchanged V58 checkpoint implementation and V59 policy source.
The change to the effective score_root completion cap is separately
versioned and must be disclosed in execution provenance.
"""
import hashlib
import sys
from pathlib import Path

RUNTIME = Path(
    "/global/homes/d/domsoos/merit/runtime/warm-c0-native-v60"
)
sys.path.insert(0, str(RUNTIME))

import native_tune_v59 as tune
import sakana_checkpoint_v58 as checkpoint

ORIGINAL_INSTALL = checkpoint.install
ORIGINAL_POLICY = tune.install_policy

def overlay_install(engine):
    def adjusted_install_policy(engine_arg, active):
        original_prepare = ORIGINAL_POLICY(engine_arg, active)

        def prepare(kwargs):
            result = original_prepare(kwargs)

            # Calls 1 and 2 retain the original exact cache signatures.
            # Only later, uncached score_root calls receive the correction.
            if (
                result.get("stage") == "score_root"
                and active.get("cached", 0) >= 2
            ):
                if result.get("max_tokens") != 1536:
                    raise ValueError("UNEXPECTED_SCORE_ROOT_CAP")

                result = dict(result, max_tokens=4096)
                print(
                    "SAKANA_RECOVERY_V85_SCORE_ROOT_CAP=4096",
                    flush=True,
                )

            return result

        return prepare

    tune.install_policy = adjusted_install_policy
    try:
        ORIGINAL_INSTALL(engine)
    finally:
        tune.install_policy = ORIGINAL_POLICY

if __name__ == "__main__":
    print(
        "SAKANA_RECOVERY_OVERLAY_SHA256="
        + hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        flush=True,
    )
    checkpoint.install = overlay_install
    checkpoint.main()
