#!/usr/bin/env bash
#SBATCH --job-name=spark-sm80-kernel
#SBATCH --account=m5216_g
#SBATCH --constraint=gpu&hbm80g
#SBATCH --qos=debug
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --gpus-per-task=1
#SBATCH --time=00:08:00
#SBATCH --output=spark-sm80-%j.log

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

echo "RUNNING_SM80_COMPATIBILITY_TEST"

srun "$GLIMMER_PY" "$DIR/spark_sm80_smoke.py"

echo "SPARK_SM80_JOB=PASS"
