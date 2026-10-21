#!/usr/bin/env bash
#SBATCH --job-name=spark-32gpu-nccl-smoke
#SBATCH --account=m5216_g
#SBATCH --constraint=gpu&hbm80g
#SBATCH --qos=debug
#SBATCH --nodes=8
#SBATCH --ntasks-per-node=4
#SBATCH --gpus-per-task=1
#SBATCH --cpus-per-task=16
#SBATCH --time=00:15:00
#SBATCH --output=spark-nccl-smoke-%j.log
# No model downloaded; no model weights loaded.
set -euo pipefail
: "${PSCRATCH:?}"
: "${SLURM_JOB_ID:?}"
: "${SLURM_JOB_NODELIST:?}"
PY="${SPARK_PROBE_PY:-$PSCRATCH/merit/envs/core/bin/python}"
[[ -x "$PY" ]] || { echo "Missing Python: $PY"; exit 4; }
export MASTER_ADDR="$(scontrol show hostname "$SLURM_JOB_NODELIST" | head -n 1)"
export MASTER_PORT="$((25000 + SLURM_JOB_ID % 20000))"
export WORLD_SIZE=32
export OMP_NUM_THREADS=1
export PYTHONUNBUFFERED=1
# Recommended site-specific NCCL/Slingshot plugin settings must be checked
# against NERSC docs and installed environment if collectives fail.
printf 'JOB=%s MASTER=%s PORT=%s PY=%s\n' "$SLURM_JOB_ID" "$MASTER_ADDR" "$MASTER_PORT" "$PY"
PROBE="${SPARK_PROBE_SOURCE:-$SLURM_SUBMIT_DIR/03_nccl_collective.py}"
[[ -f "$PROBE" ]] || { echo "Missing collective probe: $PROBE"; exit 4; }
srun --kill-on-bad-exit=1 "$PY" "$PROBE"
echo 'EIGHT_NODE_NCCL_SMOKE=PASS'
