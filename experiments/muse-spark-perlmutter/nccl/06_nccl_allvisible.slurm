#!/usr/bin/env bash
#SBATCH --job-name=spark-nccl-allvisible
#SBATCH --account=m5216_g
#SBATCH --constraint=gpu&hbm80g
#SBATCH --qos=debug
#SBATCH --nodes=1
#SBATCH --ntasks=4
#SBATCH --ntasks-per-node=4
#SBATCH --cpus-per-task=16
#SBATCH --gpus-per-node=4
#SBATCH --time=00:08:00
#SBATCH --output=spark-nccl-allvisible-%j.log

set -euo pipefail

: "${SPARK_PROBE_PY:?Missing Python path}"

DIR="${SLURM_SUBMIT_DIR:?}"
PROBE="$DIR/06_nccl_allvisible.py"

test -f "$PROBE"

export MASTER_ADDR="$(
    scontrol show hostnames "$SLURM_JOB_NODELIST" |
    head -n 1
)"

export MASTER_PORT="$((25000 + SLURM_JOB_ID % 20000))"
export OMP_NUM_THREADS=1
export PYTHONUNBUFFERED=1
export NCCL_DEBUG=INFO

echo "=== NCCL ALL-VISIBLE TEST ==="
echo "JOB=$SLURM_JOB_ID"
echo "NODES=$SLURM_JOB_NUM_NODES"
echo "WORLD=$SLURM_NTASKS"
echo "MASTER=$MASTER_ADDR"
echo "PROBE=$PROBE"

# CRITICAL CHANGE:
# Do not restrict each process to one visible GPU.
# Every rank sees all four GPUs on its node.
# Python selects cuda:SLURM_LOCALID.

srun \
    --nodes="$SLURM_JOB_NUM_NODES" \
    --ntasks="$SLURM_NTASKS" \
    --ntasks-per-node=4 \
    --gpu-bind=none \
    --cpu-bind=cores \
    "$SPARK_PROBE_PY" "$PROBE"

echo "ALL_VISIBLE_NCCL=PASS world=$SLURM_NTASKS"
