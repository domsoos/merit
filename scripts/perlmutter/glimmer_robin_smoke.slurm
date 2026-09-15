#!/bin/bash
#SBATCH -A m5216_g
#SBATCH -C gpu&hbm80g
#SBATCH -q shared
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 64
#SBATCH --gpus=2
#SBATCH -t 00:30:00
#SBATCH -J merit-glimmer-robin
#SBATCH -o merit-glimmer-robin-%j.out
#SBATCH -e merit-glimmer-robin-%j.err

set -euo pipefail

MERIT="$HOME/merit"
RUNTIME="$PSCRATCH/merit"

source "$MERIT/config/models/glimmer.env"

MERIT_BIN="$RUNTIME/envs/core/bin/merit"
MERIT_PY="$RUNTIME/envs/core/bin/python"
ROBIN_PY="$RUNTIME/envs/robin/bin/python"

VENV="$MERIT_VLLM_VENV"
VLLM="$VENV/bin/vllm"
VLLM_PY="$VENV/bin/python"

MODEL="$MERIT_MODEL_PATH"
PORT=8000

RUN="$RUNTIME/runs/glimmer-robin-smoke/job-${SLURM_JOB_ID}"
mkdir -p "$RUN"

CACHE_ROOT="/tmp/merit-glimmer-robin-${SLURM_JOB_ID}"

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

unset FLASHINFER_DISABLE_JIT || true

mkdir -p \
    "$VLLM_CACHE_ROOT" \
    "$XDG_CACHE_HOME" \
    "$TORCHINDUCTOR_CACHE_DIR" \
    "$TRITON_CACHE_DIR" \
    "$CUDA_CACHE_PATH" \
    "$HF_HOME" \
    "$TMPDIR"

echo "============================================================"
echo "MERIT ROBIN × GLIMMER SMOKE"
echo "============================================================"

echo "job=$SLURM_JOB_ID"
echo "host=$(hostname)"
echo "date=$(date -Is)"
echo "model=$MODEL"
echo "model_revision=$MERIT_MODEL_REVISION"
echo "served_model=$MERIT_SERVED_MODEL"
echo "vllm_env=$VENV"
echo "robin_python=$ROBIN_PY"
echo "run=$RUN"

echo
echo "===== SOFTWARE ====="

"$VLLM" --version
"$VLLM_PY" --version
"$ROBIN_PY" --version

"$ROBIN_PY" - <<'PY'
import robin
import choix
import lmi

print("ROBIN_MODULE=", robin.__file__)
print("CHOIX_VERSION=", getattr(choix, "__version__", "unknown"))
print("LMI_MODULE=", lmi.__file__)
print("ROBIN_RUNTIME_IMPORT=PASS")
PY


echo
echo "===== MODEL PROVENANCE ====="

{
    echo "profile=$MERIT_MODEL_PROFILE"
    echo "path=$MODEL"
    echo "revision=$MERIT_MODEL_REVISION"
    echo "served_model=$MERIT_SERVED_MODEL"
    echo "vllm_env=$VENV"
} > "$RUN/model-provenance.txt"

sha256sum \
    "$MODEL/config.json" \
    "$MODEL/chat_template.jinja" \
    "$MODEL/model.safetensors.index.json" \
    >> "$RUN/model-provenance.txt"


echo
echo "===== START VLLM ====="

"$VLLM" serve "$MODEL" \
    --served-model-name "$MERIT_SERVED_MODEL" \
    --model-impl vllm \
    --tensor-parallel-size "$MERIT_TENSOR_PARALLEL_SIZE" \
    --language-model-only \
    --skip-mm-profiling \
    --max-model-len "$MERIT_MAX_MODEL_LEN" \
    --max-num-seqs "$MERIT_MAX_NUM_SEQS" \
    --gpu-memory-utilization "$MERIT_GPU_MEMORY_UTILIZATION" \
    --dtype "$MERIT_DTYPE" \
    --enforce-eager \
    --generation-config auto \
    --enable-auto-tool-choice \
    --tool-call-parser muse_glimmer \
    --reasoning-parser muse_glimmer \
    --chat-template "$MODEL/chat_template.jinja" \
    --host 127.0.0.1 \
    --port "$PORT" \
    > "$RUN/vllm.log" \
    2>&1 &

VLLM_PID=$!

cleanup() {
    kill "$VLLM_PID" 2>/dev/null || true
    wait "$VLLM_PID" 2>/dev/null || true
}

trap cleanup EXIT

READY=0

for i in $(seq 1 240); do
    if curl -sf \
        "http://127.0.0.1:${PORT}/v1/models" \
        > "$RUN/models.json"
    then
        READY=1
        echo "VLLM_READY=$(date -Is)"
        break
    fi

    if ! kill -0 "$VLLM_PID" 2>/dev/null
    then
        echo "VLLM_DIED_DURING_STARTUP"
        tail -300 "$RUN/vllm.log"
        exit 20
    fi

    sleep 5
done

if [ "$READY" -ne 1 ]; then
    echo "VLLM_READINESS_TIMEOUT"
    tail -300 "$RUN/vllm.log"
    exit 21
fi


echo
echo "===== MERIT ROBIN CONTRACT ====="

export MERIT_OPENAI_BASE_URL="http://127.0.0.1:${PORT}/v1"

source "$MERIT/config/backends/robin.env"

"$MERIT_BIN" systems


echo
echo "===== MERIT ROBIN RUN ====="

set +e

"$MERIT_BIN" run \
    --systems robin \
    --mode baseline \
    --model-profile glimmer \
    --goal \
    "Develop a physically testable hypothesis for improving solid-state lithium metal battery interface stability." \
    > "$RUN/merit.stdout" \
    2> "$RUN/merit.stderr"

MERIT_RC=$?

set -e

echo "MERIT_RC=$MERIT_RC"

echo
echo "===== MERIT STDOUT ====="
cat "$RUN/merit.stdout"

echo
echo "===== MERIT STDERR ====="
cat "$RUN/merit.stderr"


echo
echo "===== DISCOVER MERIT RUN ====="

MERIT_RUN_DIR=$(
    "$MERIT_PY" - "$RUN/merit.stdout" <<'PY'
import json
import sys

try:
    obj = json.load(open(sys.argv[1]))
    print(obj["run_dir"])
except Exception:
    pass
PY
)

echo "MERIT_RUN_DIR=$MERIT_RUN_DIR"

if [ -z "$MERIT_RUN_DIR" ]; then
    echo "MERIT_RUN_DIR_PARSE=FAIL"
    exit 30
fi

RESULT="$MERIT_RUN_DIR/systems/robin/result.json"
SYSTEM_DIR="$MERIT_RUN_DIR/systems/robin"

echo "RESULT=$RESULT"

if [ ! -f "$RESULT" ]; then
    echo "ROBIN_RESULT_FILE=MISS"
    exit 31
fi


echo
echo "===== ROBIN RESULT ====="

cat "$RESULT"


echo
echo "===== ROBIN ACCEPTANCE GATE ====="

"$MERIT_PY" - \
    "$RESULT" \
    "$SYSTEM_DIR" \
    "$RUNTIME/upstream/robin" <<'PY'
import json
import pathlib
import subprocess
import sys

result_path = pathlib.Path(sys.argv[1])
system_dir = pathlib.Path(sys.argv[2])
repo = pathlib.Path(sys.argv[3])

obj = json.loads(result_path.read_text())

errors = []

if obj.get("status") != "completed":
    errors.append(
        f"status={obj.get('status')!r}"
    )

if obj.get("architecture") != "merit-robin-v1":
    errors.append(
        f"architecture={obj.get('architecture')!r}"
    )

hyp = str(
    obj.get("final_hypothesis") or ""
).strip()

if not hyp:
    errors.append("empty_final_hypothesis")

usage = obj.get("usage") or {}

expected = {
    "llm_calls": 11,
    "generation_calls": 1,
    "ranking_calls": 10,
}

for key, value in expected.items():
    if usage.get(key) != value:
        errors.append(
            f"{key}={usage.get(key)!r}, expected={value}"
        )

if usage.get("token_counts_complete") is not True:
    errors.append(
        "token_counts_complete_not_true"
    )

candidates_path = system_dir / "candidates.json"
ranking_path = system_dir / "ranking.json"
telemetry_path = system_dir / "telemetry.jsonl"
success_path = system_dir / "SUCCESS"

if not candidates_path.exists():
    errors.append("missing_candidates_json")
else:
    candidates = json.loads(
        candidates_path.read_text()
    )

    if len(candidates) != 5:
        errors.append(
            f"candidate_count={len(candidates)}"
        )

if not ranking_path.exists():
    errors.append("missing_ranking_json")
else:
    ranking = json.loads(
        ranking_path.read_text()
    )

    if len(ranking.get("pairs") or []) != 10:
        errors.append(
            "ranking_pair_count_not_10"
        )

if not telemetry_path.exists():
    errors.append("missing_telemetry_jsonl")
else:
    telemetry_lines = [
        line
        for line in telemetry_path.read_text().splitlines()
        if line.strip()
    ]

    if len(telemetry_lines) != 11:
        errors.append(
            f"telemetry_lines={len(telemetry_lines)}"
        )

if not success_path.exists():
    errors.append(
        "missing_system_SUCCESS"
    )

expected_rev = (
    "4a5cce310f3bc7663a67117db88af43b84733ffe"
)

actual_rev = subprocess.check_output(
    ["git", "-C", str(repo), "rev-parse", "HEAD"],
    text=True,
).strip()

if actual_rev != expected_rev:
    errors.append(
        f"robin_revision={actual_rev}"
    )

prov = obj.get("provenance") or {}

if prov.get("upstream_revision") != expected_rev:
    errors.append(
        "result_provenance_revision_mismatch"
    )

if errors:
    print("ROBIN_ACCEPTANCE=FAIL")

    for error in errors:
        print("ERROR:", error)

    raise SystemExit(1)

print("ROBIN_ACCEPTANCE=PASS")
print("FINAL_HYPOTHESIS_CHARS=", len(hyp))
print("PROMPT_TOKENS=", usage.get("prompt_tokens"))
print("COMPLETION_TOKENS=", usage.get("completion_tokens"))
print("TOTAL_TOKENS=", usage.get("total_tokens"))
PY

GATE_RC=$?

echo "ROBIN_GATE_RC=$GATE_RC"

if [ "$MERIT_RC" -eq 0 ] && \
   [ "$GATE_RC" -eq 0 ]
then
    touch "$RUN/PASS"

    echo
    echo "============================================================"
    echo "MERIT_ROBIN_GLIMMER_SMOKE=PASS"
    echo "============================================================"

    exit 0
fi

touch "$RUN/FAILED"

echo
echo "============================================================"
echo "MERIT_ROBIN_GLIMMER_SMOKE=FAIL"
echo "============================================================"

exit 40
