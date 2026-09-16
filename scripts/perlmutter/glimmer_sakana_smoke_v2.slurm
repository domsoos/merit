#!/bin/bash
#SBATCH -A m5216_g
#SBATCH -C gpu&hbm80g
#SBATCH -q shared
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 64
#SBATCH --gpus=2
#SBATCH --time=02:00:00
#SBATCH -J merit-glimmer-sakana
#SBATCH -o merit-glimmer-sakana-%j.out
#SBATCH -e merit-glimmer-sakana-%j.err

set -euo pipefail

MERIT="$HOME/merit"
RUNTIME="$PSCRATCH/merit"

source "$MERIT/config/models/glimmer.env"

MERIT_BIN="$RUNTIME/envs/core/bin/merit"
MERIT_PY="$RUNTIME/envs/core/bin/python"
SAKANA_PY="$RUNTIME/envs/sakana/bin/python"

VENV="$MERIT_VLLM_VENV"
VLLM="$VENV/bin/vllm"

MODEL="$MERIT_MODEL_PATH"
PORT=8000

RUN="$RUNTIME/runs/glimmer-sakana-smoke/job-${SLURM_JOB_ID}"

mkdir -p "$RUN"

CACHE_ROOT="/tmp/merit-glimmer-sakana-${SLURM_JOB_ID}"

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
echo "MERIT SAKANA × GLIMMER SMOKE"
echo "============================================================"

echo "job=$SLURM_JOB_ID"
echo "host=$(hostname)"
echo "date=$(date -Is)"
echo "model=$MODEL"
echo "model_revision=$MERIT_MODEL_REVISION"
echo "run=$RUN"

echo
echo "===== SOFTWARE ====="

"$VLLM" --version
"$SAKANA_PY" --version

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
echo "===== SAKANA BACKEND ====="

export MERIT_OPENAI_BASE_URL="http://127.0.0.1:${PORT}/v1"

source "$MERIT/config/backends/sakana.env"

"$MERIT_BIN" systems


echo
echo "===== MERIT SAKANA RUN ====="

set +e

"$MERIT_BIN" run \
    --systems sakana \
    --mode baseline \
    --model-profile glimmer \
    --goal \
    "Develop a physically testable hypothesis for improving solid-state lithium metal battery interface stability." \
    > "$RUN/merit.stdout" \
    2> "$RUN/merit.stderr"

MERIT_RC=$?

set -e

echo "MERIT_RC=$MERIT_RC"

cat "$RUN/merit.stdout"

if [ -s "$RUN/merit.stderr" ]; then
    echo
    echo "===== MERIT STDERR ====="
    cat "$RUN/merit.stderr"
fi


echo
echo "===== DISCOVER RUN ====="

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
    touch "$RUN/FAILED"
    exit 30
fi

SYSTEM_DIR="$MERIT_RUN_DIR/systems/sakana"
RESULT="$SYSTEM_DIR/result.json"

if [ ! -f "$RESULT" ]; then
    echo "SAKANA_RESULT_FILE=MISS"
    touch "$RUN/FAILED"
    exit 31
fi


echo
echo "===== SAKANA RESULT ====="

cat "$RESULT"


echo
echo "===== SAKANA ACCEPTANCE ====="

"$MERIT_PY" - \
    "$RESULT" \
    "$SYSTEM_DIR" \
    "$RUNTIME/upstream/AI-Scientist-v2" <<'PY'
import json
import pathlib
import subprocess
import sys

result_path = pathlib.Path(sys.argv[1])
system_dir = pathlib.Path(sys.argv[2])
repo = pathlib.Path(sys.argv[3])

obj = json.loads(
    result_path.read_text()
)

errors = []

if obj.get("status") != "completed":
    errors.append(
        f"status={obj.get('status')!r}"
    )

if obj.get("architecture") != "merit-sakana-hypothesis-bfts-v1":
    errors.append(
        f"architecture={obj.get('architecture')!r}"
    )

hyp = str(
    obj.get("final_hypothesis") or ""
).strip()

if not hyp:
    errors.append(
        "empty_final_hypothesis"
    )

usage = obj.get("usage") or {}

if usage.get("llm_calls") != 35:
    errors.append(
        f"llm_calls={usage.get('llm_calls')!r}"
    )

expected_stages = {
    "draft_roots": 1,
    "score_root": 3,
    "expand": 15,
    "score_child": 15,
    "final_select": 1,
}

stages = usage.get(
    "stage_counts"
) or {}

for key, expected in expected_stages.items():
    actual = stages.get(key)

    if actual != expected:
        errors.append(
            f"stage_{key}={actual!r}, expected={expected}"
        )

if usage.get(
    "token_counts_complete"
) is not True:
    errors.append(
        "token_counts_complete_not_true"
    )

search = obj.get("search") or {}

if search.get("root_drafts") != 3:
    errors.append(
        "root_drafts_not_3"
    )

if search.get("expansions") != 15:
    errors.append(
        "expansions_not_15"
    )

if search.get("nodes_total") != 18:
    errors.append(
        f"nodes_total={search.get('nodes_total')!r}"
    )

tree_path = (
    system_dir
    / "tree.json"
)

trace_path = (
    system_dir
    / "search_trace.json"
)

telemetry_path = (
    system_dir
    / "telemetry.jsonl"
)

success_path = (
    system_dir
    / "SUCCESS"
)

if not tree_path.exists():
    errors.append(
        "missing_tree_json"
    )
else:
    tree = json.loads(
        tree_path.read_text()
    )

    if len(
        tree.get("nodes") or []
    ) != 18:
        errors.append(
            "tree_node_count_not_18"
        )

if not trace_path.exists():
    errors.append(
        "missing_search_trace"
    )
else:
    trace = json.loads(
        trace_path.read_text()
    )

    if len(trace) != 15:
        errors.append(
            f"trace_length={len(trace)}"
        )

if not telemetry_path.exists():
    errors.append(
        "missing_telemetry_jsonl"
    )
else:
    rows = [
        line
        for line in (
            telemetry_path
            .read_text()
            .splitlines()
        )
        if line.strip()
    ]

    if len(rows) != 35:
        errors.append(
            f"telemetry_lines={len(rows)}"
        )

if not success_path.exists():
    errors.append(
        "missing_system_SUCCESS"
    )

expected_rev = (
    "96bd51617cfdbb494a9fc283af00fe090edfae48"
)

actual_rev = subprocess.check_output(
    [
        "git",
        "-C",
        str(repo),
        "rev-parse",
        "HEAD",
    ],
    text=True,
).strip()

if actual_rev != expected_rev:
    errors.append(
        f"revision={actual_rev}"
    )

prov = (
    obj.get("provenance")
    or {}
)

if (
    prov.get(
        "upstream_revision"
    )
    != expected_rev
):
    errors.append(
        "provenance_revision_mismatch"
    )

if (
    prov.get(
        "arbitrary_code_execution"
    )
    != "disabled"
):
    errors.append(
        "code_execution_not_disabled"
    )

if (
    prov.get(
        "experiment_subprocess_execution"
    )
    != "disabled"
):
    errors.append(
        "experiment_subprocess_not_disabled"
    )

if (
    prov.get(
        "upstream_runtime_import"
    )
    is not False
):
    errors.append(
        "upstream_runtime_import_not_false"
    )

if errors:
    print(
        "SAKANA_ACCEPTANCE=FAIL"
    )

    for error in errors:
        print(
            "ERROR:",
            error,
        )

    raise SystemExit(1)

print(
    "SAKANA_ACCEPTANCE=PASS"
)

print(
    "FINAL_HYPOTHESIS_CHARS=",
    len(hyp),
)

print(
    "LLM_CALLS=",
    usage.get("llm_calls"),
)

print(
    "PROMPT_TOKENS=",
    usage.get("prompt_tokens"),
)

print(
    "COMPLETION_TOKENS=",
    usage.get("completion_tokens"),
)

print(
    "TOTAL_TOKENS=",
    usage.get("total_tokens"),
)

print(
    "NODES_TOTAL=",
    search.get("nodes_total"),
)
PY

GATE_RC=$?

echo "SAKANA_GATE_RC=$GATE_RC"

if [ "$MERIT_RC" -eq 0 ] && \
   [ "$GATE_RC" -eq 0 ]
then
    touch "$RUN/PASS"

    echo
    echo "============================================================"
    echo "MERIT_SAKANA_GLIMMER_SMOKE=PASS"
    echo "============================================================"

    exit 0
fi

touch "$RUN/FAILED"

echo
echo "============================================================"
echo "MERIT_SAKANA_GLIMMER_SMOKE=FAIL"
echo "============================================================"

exit 40
