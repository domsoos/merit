#!/usr/bin/env python3
"""Clone known-working Perlmutter startup; replace only science driver and port.

Requires the original merit_4native_live.slurm generated from validated
merit_live_run.slurm at commit c1f5276. Never overwrite original.
"""
from pathlib import Path
src = Path('scripts/perlmutter/merit_4native_live.slurm')
dst = Path('scripts/perlmutter/merit_rb_full_native.slurm')
assert src.is_file() and not dst.exists()
s = src.read_text()
needle = 'echo "===== RUN FOUR INDEPENDENT NATIVE AGENTS ====="'
assert s.count(needle) == 1
head = s.split(needle, 1)[0]
assert head.count('PORT=8000') == 1, 'Unknown port setup: inspect manually'
assert 'trap cleanup EXIT' in head and 'VLLM_READY=' in head
assert 'set -euo pipefail\numask 077' in head
head = head.replace('PORT=8000', 'PORT=$((20000 + SLURM_JOB_ID % 30000))')
head = head.replace('merit-four-native', 'merit-rb-full')
head = head.replace('FOUR-NATIVE SCIENCE', 'RESEARCHBENCH FULL QUESTION-ONLY NATIVE')
prelude = '''\n: "${MERIT_BENCH_WORKLIST:?Missing full-benchmark worklist}"\n: "${MERIT_BENCH_WORKLIST_SHA:?Missing worklist hash}"\n: "${MERIT_BENCH_RESULTS_ROOT:?Missing output root}"\n: "${MERIT_BENCH_CHUNK_SIZE:?Missing chunk size}"\n: "${MERIT_BENCH_SENTINEL_REQUEST:?Missing sentinel}"\n: "${MERIT_BENCH_ALLOCATION_ROOT:?Missing allocation root}"\n: "${SLURM_ARRAY_TASK_ID:?Must be a Slurm array job}"\nset -- "$MERIT_BENCH_SENTINEL_REQUEST" \\\n  "$MERIT_BENCH_ALLOCATION_ROOT/job-${SLURM_ARRAY_JOB_ID}_${SLURM_ARRAY_TASK_ID}"\n'''
head = head.replace('set -euo pipefail\numask 077', 'set -euo pipefail\numask 077' + prelude, 1)
end = r'''
echo "===== RUN FULL RESEARCHBENCH INDEPENDENT NATIVE CHUNK ====="
set +e
"$MERIT_PY" "$MERIT/scripts/perlmutter/merit_rb_batch_driver.py" \
  --request "$REQUEST" \
  --run-dir "$RUN" \
  > "$RUN/driver.out" 2> "$RUN/driver.err"
DRIVER_RC=$?
set -e
echo "DRIVER_RC=$DRIVER_RC"
if [[ "$DRIVER_RC" -ne 0 ]]; then
    echo "PARTIAL_CHUNK_FAILURE: inspect per-task native-execution.json for resumable results"
    exit "$DRIVER_RC"
fi
status_update "completed" "native_complete" "Full ResearchBench question-only chunk complete"
echo "FULL_RESEARCHBENCH_NATIVE_CHUNK=PASS"
'''
dst.write_text(head + end)
print('LAUNCHER_WRITTEN=', dst)
print('PROVEN_STARTUP_PRESERVED=YES PORT_IS_PER_SLURM_JOB=YES')
print('DOES_NOT_PERFORM_C1_C2=TRUE')
