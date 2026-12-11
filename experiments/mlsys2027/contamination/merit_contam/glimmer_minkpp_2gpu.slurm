#!/bin/bash
#SBATCH --account=m5216_g
#SBATCH --constraint=gpu&hbm80g
#SBATCH --qos=shared
#SBATCH --time=01:00:00
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=32
#SBATCH --gpus-per-task=2
#SBATCH --gpu-bind=none
set -euo pipefail
: "${PROBES_FILE:?Set PROBES_FILE to an absolute target_probes_EVALUATION_ONLY.jsonl path}"
: "${RESULT_FILE:?Set RESULT_FILE to a new absolute output jsonl path}"
PY="$PSCRATCH/merit/envs/core/bin/python"
PILOT="$HOME/merit/experiments/mlsys2027/contamination/merit_contam_v1"
MODEL="$PSCRATCH/models/Muse-Glimmer-30B"
"$PY" - <<'PY'
import importlib.util
for package in ['torch','transformers','accelerate']:
    if importlib.util.find_spec(package) is None:
        raise SystemExit('MISSING_MODEL_DEPENDENCY=' + package)
print('MODEL_DEPENDENCIES=PASS')
PY
srun "$PY" "$PILOT/minkpp_glimmer.py" --inputs "$PROBES_FILE" --model "$MODEL" --revision a4e59da52a7bc87ae7251dd5545c0dd437c44b68 --output "$RESULT_FILE" --max-length 512 --max-rows 3
