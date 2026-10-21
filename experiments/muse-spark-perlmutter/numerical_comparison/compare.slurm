#!/usr/bin/env bash
#SBATCH --job-name=spark-tp32-numcmp
#SBATCH --account=m5216_g
#SBATCH --constraint=gpu&hbm80g
#SBATCH --qos=debug
#SBATCH --nodes=8
#SBATCH --ntasks-per-node=4
#SBATCH --cpus-per-task=16
#SBATCH --gpus-per-node=4
#SBATCH --time=00:20:00
#SBATCH --output=spark-tp32-numcmp-%j.log

set -euo pipefail

RUN="${SLURM_SUBMIT_DIR:?}"
BASE="$PSCRATCH/merit/experiments/spark-tiny-tp32-ep32-v1"

GLIMMER_PY="$PSCRATCH/mosaic/envs/glimmer-vllm/bin/python"
SPARK_PY="$PSCRATCH/merit/envs/spark-transformers-config-v1/bin/python"

SPARK_SITE=$("$SPARK_PY" -c \
  'import site; print(site.getsitepackages()[0])')

export PYTHONPATH="$SPARK_SITE"
export PYTHONNOUSERSITE=1
export PYTHONUNBUFFERED=1
export HF_HUB_OFFLINE=1
export OMP_NUM_THREADS=1
export NCCL_DEBUG=WARN

export SPARK_TINY_CHECKPOINT="$BASE/checkpoint"
export SPARK_REFERENCE_DIR="$BASE/reference_v1"

mapfile -t HOSTS < <(
    scontrol show hostnames "$SLURM_JOB_NODELIST"
)

export MASTER_ADDR="${HOSTS[0]}"
export MASTER_PORT="$((25000 + SLURM_JOB_ID % 20000))"

test -f "$RUN/tp32_reference_compare.py"
test -s "$SPARK_REFERENCE_DIR/reference_hidden.safetensors"

echo "NUMERICAL_COMPARISON_JOB=$SLURM_JOB_ID"
echo "NODES=$SLURM_JOB_NUM_NODES"
echo "WORLD=$SLURM_NTASKS"
echo "REFERENCE=$SPARK_REFERENCE_DIR"

srun \
    --nodes=8 \
    --ntasks=32 \
    --ntasks-per-node=4 \
    --gpu-bind=none \
    --cpu-bind=cores \
    "$GLIMMER_PY" "$RUN/tp32_reference_compare.py"

echo "NUMERICAL_COMPARISON_JOB=PASS"
