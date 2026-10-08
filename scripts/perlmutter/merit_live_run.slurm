#!/bin/bash

#SBATCH -A m5216_g
#SBATCH -C gpu&hbm80g
#SBATCH -q shared
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 64
#SBATCH --gpus=2
#SBATCH --time=02:00:00
#SBATCH -J merit-live
#SBATCH -o merit-live-%j.out
#SBATCH -e merit-live-%j.err

set -euo pipefail

MERIT="$HOME/merit"

if [[ $# -lt 1 ]]; then
    echo "USAGE: merit_live_run.slurm REQUEST_JSON [RUN_DIR]"
    exit 2
fi

REQUEST="$(realpath "$1")"

RUN="${2:-$PSCRATCH/merit/runs/live-${SLURM_JOB_ID}}"

mkdir -p "$RUN"

RUN="$(realpath "$RUN")"

REQUEST_COPY="$RUN/request.json"

if [[ "$REQUEST" != "$REQUEST_COPY" ]]; then
    cp "$REQUEST" "$REQUEST_COPY"
fi

REQUEST="$REQUEST_COPY"

source \
    "$MERIT/config/models/glimmer.env"

VENV="$MERIT_VLLM_VENV"
VLLM="$VENV/bin/vllm"
VLLM_PY="$VENV/bin/python"

MERIT_ENV="$PSCRATCH/merit/envs/core"
MERIT_PY="$MERIT_ENV/bin/python"

MESH="$PSCRATCH/mesh/code/mesh-paper-grounding"
MESH_SRC="$MESH/src/researchbench_phase2"

PORT=8000

export MERIT_RUN_ID="$(basename "$RUN")"

export MERIT_OPENAI_BASE_URL="http://127.0.0.1:${PORT}/v1"

export MERIT_SERVED_MODEL="$MERIT_SERVED_MODEL"

export MERIT_QWEN_DEVICE="cpu"

export VLLM_USE_FLASHINFER_SAMPLER=0

export PYTHONPATH="$MERIT/src:$MESH_SRC:${PYTHONPATH:-}"

export MERIT_CODE_COMMIT="$(
    git -C "$MERIT" rev-parse HEAD
)"

CACHE_ROOT="/tmp/merit-live-${SLURM_JOB_ID}"

export FLASHINFER_WORKSPACE_BASE="$CACHE_ROOT"
export FLASHINFER_CUDA_ARCH_LIST="8.0"
export FLASHINFER_NVCC_THREADS=4
export FLASHINFER_JIT_VERBOSE=0
export FLASHINFER_JIT_DEBUG=0

export VLLM_CACHE_ROOT="$CACHE_ROOT/vllm"
export XDG_CACHE_HOME="$CACHE_ROOT/xdg"
export TORCHINDUCTOR_CACHE_DIR="$CACHE_ROOT/torchinductor"
export TRITON_CACHE_DIR="$CACHE_ROOT/triton"
export CUDA_CACHE_PATH="$CACHE_ROOT/cuda"
export HF_HOME="$CACHE_ROOT/huggingface"
export TMPDIR="$CACHE_ROOT/tmp"

export MAX_JOBS=4

unset FLASHINFER_DISABLE_JIT

mkdir -p \
    "$CACHE_ROOT" \
    "$VLLM_CACHE_ROOT" \
    "$XDG_CACHE_HOME" \
    "$TORCHINDUCTOR_CACHE_DIR" \
    "$TRITON_CACHE_DIR" \
    "$CUDA_CACHE_PATH" \
    "$HF_HOME" \
    "$TMPDIR"

status_update() {
    local STATE="$1"
    local STAGE="$2"
    local MESSAGE="$3"

    "$MERIT_PY" - \
        "$RUN" \
        "$MERIT_RUN_ID" \
        "$STATE" \
        "$STAGE" \
        "$MESSAGE" <<'PY'
import sys

from merit.telemetry import update_status

run_dir = sys.argv[1]
run_id = sys.argv[2]
state = sys.argv[3]
stage = sys.argv[4]
message = sys.argv[5]

update_status(
    run_dir,
    run_id=run_id,
    state=state,
    stage=stage,
    message=message,
)
PY
}

fail_startup() {
    local STAGE="$1"
    local MESSAGE="$2"

    "$MERIT_PY" - \
        "$RUN" \
        "$MERIT_RUN_ID" \
        "$STAGE" \
        "$MESSAGE" <<'PY'
import sys

from merit.telemetry import fail_status

fail_status(
    sys.argv[1],
    run_id=sys.argv[2],
    stage=sys.argv[3],
    error=sys.argv[4],
)
PY
}

echo "============================================================"
echo "MERIT LIVE LITERATURE GROUNDING"
echo "============================================================"

echo "job=$SLURM_JOB_ID"
echo "host=$(hostname)"
echo "date=$(date -Is)"
echo "run=$RUN"
echo "request=$REQUEST"
echo "commit=$MERIT_CODE_COMMIT"
echo "model=$MERIT_MODEL_PATH"
echo "served_model=$MERIT_SERVED_MODEL"

status_update \
    "running" \
    "model_startup" \
    "Starting Muse-Glimmer vLLM service"

echo
echo "===== GPU ====="

nvidia-smi \
    --query-gpu=index,name,memory.total,driver_version \
    --format=csv

echo
echo "===== NODE LOCAL CACHE ====="

"$VLLM_PY" -c \
'import fcntl, pathlib, sys
p = pathlib.Path(sys.argv[1])
f = p.open("w")
fcntl.flock(
    f,
    fcntl.LOCK_EX | fcntl.LOCK_NB,
)
print("NODE_LOCAL_FLOCK=PASS", p)' \
    "$CACHE_ROOT/flock-test.lock"

echo
echo "===== SOFTWARE ====="

"$VLLM" --version
"$VLLM_PY" --version
"$MERIT_PY" --version

echo
echo "===== MODEL PROVENANCE ====="

{
    echo "profile=$MERIT_MODEL_PROFILE"
    echo "path=$MERIT_MODEL_PATH"
    echo "served_model=$MERIT_SERVED_MODEL"
    echo "revision=$MERIT_MODEL_REVISION"
    echo "commit=$MERIT_CODE_COMMIT"
    echo "slurm_job=$SLURM_JOB_ID"
    echo "node=$(hostname)"
    echo "date=$(date -Is)"
} > "$RUN/model-provenance.txt"

sha256sum \
    "$MERIT_MODEL_PATH/config.json" \
    "$MERIT_MODEL_PATH/chat_template.jinja" \
    "$MERIT_MODEL_PATH/model.safetensors.index.json" \
    >> "$RUN/model-provenance.txt"

echo
echo "===== START VLLM ====="

"$VLLM" serve \
    "$MERIT_MODEL_PATH" \
    --served-model-name \
        "$MERIT_SERVED_MODEL" \
    --model-impl vllm \
    --tensor-parallel-size \
        "$MERIT_TENSOR_PARALLEL_SIZE" \
    --language-model-only \
    --skip-mm-profiling \
    --max-model-len \
        "$MERIT_MAX_MODEL_LEN" \
    --max-num-seqs \
        "$MERIT_MAX_NUM_SEQS" \
    --gpu-memory-utilization \
        "$MERIT_GPU_MEMORY_UTILIZATION" \
    --dtype \
        "$MERIT_DTYPE" \
    --enforce-eager \
    --generation-config auto \
    --enable-auto-tool-choice \
    --tool-call-parser muse_glimmer \
    --reasoning-parser muse_glimmer \
    --chat-template \
        "$MERIT_MODEL_PATH/chat_template.jinja" \
    --host 127.0.0.1 \
    --port "$PORT" \
    > "$RUN/vllm.log" \
    2>&1 &

VLLM_PID=$!

cleanup() {
    if [[ -n "${VLLM_PID:-}" ]]; then
        kill \
            "$VLLM_PID" \
            2>/dev/null \
            || true

        wait \
            "$VLLM_PID" \
            2>/dev/null \
            || true
    fi
}

trap cleanup EXIT

READY=0

for I in $(seq 1 240); do

    if curl -fsS \
        "http://127.0.0.1:${PORT}/v1/models" \
        > "$RUN/models.json"
    then
        READY=1
        break
    fi

    if ! kill -0 \
        "$VLLM_PID" \
        2>/dev/null
    then
        echo "VLLM_DIED_DURING_STARTUP"

        tail -120 \
            "$RUN/vllm.log"

        fail_startup \
            "model_startup" \
            "Muse-Glimmer vLLM died during startup"

        exit 20
    fi

    sleep 5
done

if [[ "$READY" -ne 1 ]]; then

    echo "VLLM_READINESS_TIMEOUT"

    tail -120 \
        "$RUN/vllm.log"

    fail_startup \
        "model_startup" \
        "Muse-Glimmer vLLM readiness timeout"

    exit 21
fi

echo
echo "VLLM_READY=$(date -Is)"

status_update \
    "running" \
    "model_ready" \
    "Muse-Glimmer is ready; starting live grounding"

echo
echo "===== RUN MERIT LIVE DRIVER ====="

set +e

"$MERIT_PY" \
    "$MERIT/scripts/perlmutter/merit_live_run.py" \
    --request "$REQUEST" \
    --run-dir "$RUN" \
    > "$RUN/driver.out" \
    2> "$RUN/driver.err"

DRIVER_RC=$?

set -e

echo "DRIVER_RC=$DRIVER_RC"

echo
echo "===== DRIVER STDOUT ====="

cat "$RUN/driver.out"

if [[ -s "$RUN/driver.err" ]]; then

    echo
    echo "===== DRIVER STDERR ====="

    cat "$RUN/driver.err"
fi

if [[ "$DRIVER_RC" -ne 0 ]]; then
    echo
    echo "MERIT_LIVE_SLURM=FAIL"
    exit "$DRIVER_RC"
fi

if [[ ! -s "$RUN/result.json" ]]; then
    fail_startup \
        "result_validation" \
        "Live driver exited successfully but result.json is missing"

    echo "RESULT_JSON_MISSING"
    exit 30
fi

echo
echo "===== FINAL STATUS ====="

cat "$RUN/status.json"

echo
echo "===== RESULT SUMMARY ====="

"$MERIT_PY" - "$RUN/result.json" <<'PY'
import json
import sys
from pathlib import Path

obj = json.loads(
    Path(sys.argv[1]).read_text()
)

for key in (
    "status",
    "scientific_status",
    "retrieved_paper_count",
    "semantic_candidate_count",
    "reviewed_paper_count",
    "accepted_paper_count",
):
    print(
        f"{key}={obj.get(key)}"
    )
PY

echo
echo "MERIT_LIVE_SLURM=PASS"
