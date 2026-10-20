#!/usr/bin/env bash
#SBATCH --job-name=spark-tiny-tp32-ep32
#SBATCH --account=m5216_g
#SBATCH --constraint=gpu&hbm80g
#SBATCH --qos=debug
#SBATCH --nodes=8
#SBATCH --ntasks-per-node=4
#SBATCH --cpus-per-task=16
#SBATCH --gpus-per-node=4
#SBATCH --time=00:20:00
#SBATCH --output=spark-tiny-tp32-ep32-%j.log

set -euo pipefail

DIR="${SLURM_SUBMIT_DIR:?}"
GLIMMER_PY="$PSCRATCH/mosaic/envs/glimmer-vllm/bin/python"
SPARK_PY="$PSCRATCH/merit/envs/spark-transformers-config-v1/bin/python"

SPARK_SITE=$("$SPARK_PY" -c \
  'import site; print(site.getsitepackages()[0])')

export PYTHONPATH="$SPARK_SITE"
export PYTHONNOUSERSITE=1
export PYTHONUNBUFFERED=1
export OMP_NUM_THREADS=1
export NCCL_DEBUG=WARN

export SPARK_TINY_CHECKPOINT="$DIR/checkpoint"

mapfile -t HOSTS < <(
  scontrol show hostnames "$SLURM_JOB_NODELIST"
)

export MASTER_ADDR="${HOSTS[0]}"
export MASTER_PORT="$((25000 + SLURM_JOB_ID % 20000))"

test -f "$DIR/tp32_ep32_probe.py"
test -f "$SPARK_TINY_CHECKPOINT/config.json"

echo "TP32_EP32_JOB=$SLURM_JOB_ID"
echo "NODES=$SLURM_JOB_NUM_NODES"
echo "MASTER=$MASTER_ADDR"

# Retain the proven four-visible-GPUs-per-node mapping.
# This initial model test uses the existing host runtime.
# Optimized OFI integration is a separate experiment.

srun \
  --nodes=8 \
  --ntasks=32 \
  --ntasks-per-node=4 \
  --gpu-bind=none \
  --cpu-bind=cores \
  "$GLIMMER_PY" "$DIR/tp32_ep32_probe.py"

echo "TP32_EP32_JOB=PASS"
