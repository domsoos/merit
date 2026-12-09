#!/bin/bash
set -euo pipefail
umask 077

[[ $# -eq 4 ]] || {
  echo "Usage: $0 CANDIDATES_JSON SOURCE_RESULT_JSON EVIDENCE_FILE NEW_OUTPUT_DIR"
  exit 2
}

[[ -n "${SLURM_JOB_ID:-}" ]] || {
  echo "STOP: Allocated compute node required"
  exit 2
}

cd "$HOME/merit"
source config/models/glimmer.env

CAND="$1"
SOURCE="$2"
EVID="$3"
OUT="$4"

for f in "$CAND" "$SOURCE" "$EVID"; do
  [[ -f "$f" ]] || {
    echo "STOP: Missing input $f"
    exit 2
  }
done

: "${MERIT_OPENAI_BASE_URL:?Local vLLM endpoint required}"
: "${MERIT_SERVED_MODEL:?Served model required}"
: "${MERIT_MODEL_REVISION:?Model revision required}"

curl -fsS --max-time 5 \
  "$MERIT_OPENAI_BASE_URL/models" >/dev/null

PY="$PSCRATCH/merit/envs/core/bin/python"
HARNESS="experiments/mlsys2027/communication/merit_ablation_starter/run_communication_ablation.py"

SHA="$(sha256sum "$CAND" | awk '{print $1}')"

"$PY" - "$CAND" "$SOURCE" <<'PY'
import json, sys
from pathlib import Path

c = json.loads(Path(sys.argv[1]).read_text())
s = json.loads(Path(sys.argv[2]).read_text())

assert isinstance(c, list) and len(c) == 4
assert sorted(x["proposal_alias"] for x in c) == list("ABCD")
assert sorted(x["source_system"] for x in c) == [
    "cosci", "direct", "robin", "sakana"
]
assert all(
    isinstance(x["candidate"], dict)
    and isinstance(x["candidate"].get("hypothesis"), str)
    and x["candidate"]["hypothesis"].strip()
    for x in c
)
assert isinstance(s.get("goal"), str) and s["goal"].strip()

print("FOUR_FROZEN_CANDIDATES=VERIFIED")
PY

mkdir "$OUT"

COMMON=(
  --candidates "$CAND"
  --source-result "$SOURCE"
  --expected-candidates-sha256 "$SHA"
  --evidence-file "$EVID"
  --base-url "$MERIT_OPENAI_BASE_URL"
  --model "$MERIT_SERVED_MODEL"
  --model-revision "$MERIT_MODEL_REVISION"
  --backend live
  --timeout 1800
)

"$PY" "$HARNESS" "${COMMON[@]}" \
  --mode c0 --output "$OUT/c0-run" \
  >"$OUT/c0.log" 2>&1

echo "C0_COMPLETE=PASS"

"$PY" "$HARNESS" "${COMMON[@]}" \
  --mode c1 --output "$OUT/c1-run" \
  >"$OUT/c1.log" 2>&1 &
PID_C1=$!

"$PY" "$HARNESS" "${COMMON[@]}" \
  --mode c2 --output "$OUT/c2-run" \
  >"$OUT/c2.log" 2>&1 &
PID_C2=$!

set +e
wait "$PID_C1"
RC_C1=$?
wait "$PID_C2"
RC_C2=$?
set -e

echo "C1_EXIT=$RC_C1"
echo "C2_EXIT=$RC_C2"
echo "CANDIDATES_SHA256=$SHA"

if [[ "$RC_C1" -ne 0 || "$RC_C2" -ne 0 ]]; then
  echo "PARTIAL_COMMUNITY_FAILURE: Preserve both branch logs"
  exit 1
fi

"$PY" - "$OUT" "$SHA" <<'PY'
import json, sys
from pathlib import Path

out, expected = Path(sys.argv[1]), sys.argv[2]

for branch in ("c0", "c1", "c2"):
    root = out / (branch + "-run")
    manifest = json.loads((root / "manifest.json").read_text())
    summary = json.loads((root / branch / "summary.json").read_text())

    assert manifest["backend"] == "live"
    assert manifest["candidates_sha256"] == expected
    assert summary["source_candidates_sha256"] == expected

    print(
        "BRANCH=", branch,
        "STATUS=COMPLETED_NEEDS_SCIENTIFIC_AUDIT",
        "MODEL_CALLS=", summary["marginal_model_calls"],
        "MARGINAL_TOKENS=", summary["marginal_tokens"],
    )

print("PARALLEL_COLLABORATION=PASS")
PY
