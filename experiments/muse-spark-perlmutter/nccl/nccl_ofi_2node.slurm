#!/usr/bin/env bash
#SBATCH --job-name=spark-nccl-ofi
#SBATCH --account=m5216_g
#SBATCH --constraint=gpu&hbm80g
#SBATCH --qos=debug
#SBATCH --nodes=2
#SBATCH --ntasks=8
#SBATCH --ntasks-per-node=4
#SBATCH --cpus-per-task=16
#SBATCH --gpus-per-node=4
#SBATCH --time=00:15:00
#SBATCH --image=docker:nersc/pytorch:26.01.01
#SBATCH --module=gpu,nccl-cu13-plugin
#SBATCH --output=spark-nccl-ofi-%j.log

set -euo pipefail

PROBE="${SLURM_SUBMIT_DIR}/nccl_probe.py"
test -f "$PROBE"

export MASTER_ADDR="$(
  scontrol show hostnames "$SLURM_JOB_NODELIST" |
  head -n 1
)"

export MASTER_PORT="$((25000 + SLURM_JOB_ID % 20000))"
export OMP_NUM_THREADS=1
export PYTHONUNBUFFERED=1
export NCCL_DEBUG=INFO
export NCCL_DEBUG_SUBSYS=INIT,NET

# Do not accidentally force NCCL Socket fallback.
unset NCCL_NET

echo "OFI_TEST_JOB=$SLURM_JOB_ID"
echo "MASTER_ADDR=$MASTER_ADDR"
echo "PROBE=$PROBE"
echo "CONTAINER=nersc/pytorch:26.01.01"

srun \
  --nodes=2 \
  --ntasks=8 \
  --ntasks-per-node=4 \
  --gpu-bind=none \
  --cpu-bind=cores \
  shifter python "$PROBE"

echo "NCCL_COLLECTIVE_TEST=PASS"
