#!/usr/bin/env bash
#SBATCH --job-name=spark-tp32-reference
#SBATCH --account=m5216_g
#SBATCH --constraint=gpu&hbm80g
#SBATCH --qos=debug
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --gpus-per-task=1
#SBATCH --time=00:10:00
#SBATCH --output=spark-reference-%j.log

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
export HF_HUB_OFFLINE=1

export SPARK_TINY_CHECKPOINT="$PSCRATCH/merit/experiments/spark-tiny-tp32-ep32-v1/checkpoint"
export SPARK_REFERENCE_DIR="$DIR"

srun "$GLIMMER_PY" "$DIR/reference_probe.py"

echo "REFERENCE_JOB=PASS"
