#!/usr/bin/env bash
#SBATCH --job-name=spark-tiny-tp4-ep4
#SBATCH --account=m5216_g
#SBATCH --constraint=gpu&hbm80g
#SBATCH --qos=debug
#SBATCH --nodes=1
#SBATCH --ntasks=4
#SBATCH --ntasks-per-node=4
#SBATCH --cpus-per-task=16
#SBATCH --gpus-per-node=4
#SBATCH --time=00:12:00
#SBATCH --output=spark-tiny-tp4-ep4-%j.log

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

export MASTER_ADDR="$(
  scontrol show hostnames "$SLURM_JOB_NODELIST" |
  head -n 1
)"

export MASTER_PORT="$((25000 + SLURM_JOB_ID % 20000))"

test -f "$SPARK_TINY_CHECKPOINT/config.json"
test -f "$DIR/distributed_probe.py"

echo "TP4_EP4_TEST_START=$SLURM_JOB_ID"

srun \
  --gpu-bind=none \
  --cpu-bind=cores \
  "$GLIMMER_PY" "$DIR/distributed_probe.py"

echo "TP4_EP4_JOB=PASS"
