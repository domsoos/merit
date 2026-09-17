#!/bin/bash
#SBATCH -A m5216_g
#SBATCH -C gpu&hbm80g
#SBATCH -q shared
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 64
#SBATCH --gpus=2
#SBATCH -t 00:30:00
#SBATCH -J merit-glimmer-community
#SBATCH -o merit-glimmer-community-%j.out
#SBATCH -e merit-glimmer-community-%j.err

set -euo pipefail

MERIT="$HOME/merit"
RUNTIME="$PSCRATCH/merit"

source "$MERIT/config/models/glimmer.env"

MERIT_PY="$RUNTIME/envs/core/bin/python"

VENV="$MERIT_VLLM_VENV"
VLLM="$VENV/bin/vllm"
VLLM_PY="$VENV/bin/python"

MODEL="$MERIT_MODEL_PATH"
PORT=8000

RUN="$RUNTIME/runs/glimmer-community-smoke/job-${SLURM_JOB_ID}"

mkdir -p "$RUN"

export PYTHONPATH="$MERIT/src"

CACHE_ROOT="/tmp/merit-glimmer-community-${SLURM_JOB_ID}"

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
echo "MERIT COMMUNITY × GLIMMER REAL SMOKE"
echo "============================================================"
echo "job=$SLURM_JOB_ID"
echo "host=$(hostname)"
echo "date=$(date -Is)"
echo "run=$RUN"
echo "model=$MODEL"
echo "served_model=$MERIT_SERVED_MODEL"
echo "model_revision=$MERIT_MODEL_REVISION"
echo "vllm_env=$VENV"

echo
echo "===== GPU ====="

nvidia-smi \
    --query-gpu=index,name,memory.total,driver_version \
    --format=csv

echo
echo "===== SOFTWARE ====="

"$VLLM" --version
"$VLLM_PY" --version
"$MERIT_PY" --version

echo
echo "===== MERIT COMMUNITY IMPORT ====="

"$MERIT_PY" - <<'PY'
from merit.community.engine import run_community
from merit.community.normalize import normalize_result_file
from merit.orchestrator import build_request

print("MERIT_COMMUNITY_IMPORT=PASS")
PY

echo
echo "===== MODEL PROVENANCE ====="

{
    echo "profile=$MERIT_MODEL_PROFILE"
    echo "path=$MODEL"
    echo "served_model=$MERIT_SERVED_MODEL"
    echo "revision=$MERIT_MODEL_REVISION"
    echo "vllm_env=$VENV"
    echo "date=$(date -Is)"
} > "$RUN/model-provenance.txt"

sha256sum \
    "$MODEL/config.json" \
    "$MODEL/chat_template.jinja" \
    "$MODEL/model.safetensors.index.json" \
    >> "$RUN/model-provenance.txt"

echo
echo "===== HISTORICAL SOURCE PREFLIGHT ====="

DIRECT_RESULT="$RUNTIME/runs/merit-20260910T161041Z-f9e8db81/systems/direct/result.json"
COSCI_RESULT="$RUNTIME/runs/merit-20260910T161041Z-f9e8db81/systems/cosci/result.json"
ROBIN_RESULT="$RUNTIME/runs/merit-20260919T155226Z-69fc3e42/systems/robin/result.json"
SAKANA_RESULT="$RUNTIME/runs/merit-20260919T202728Z-0fa8b291/systems/sakana/result.json"

for F in \
    "$DIRECT_RESULT" \
    "$COSCI_RESULT" \
    "$ROBIN_RESULT" \
    "$SAKANA_RESULT"
do
    if [ ! -f "$F" ]; then
        echo "MISSING_NATIVE_RESULT=$F"
        echo "MISSING_NATIVE_RESULT=$F" > "$RUN/FAILED"
        exit 30
    fi

    sha256sum "$F"
done

echo
echo "===== VERIFY SOURCE SCIENTIFIC GOAL ====="

export DIRECT_RESULT
export COSCI_RESULT
export ROBIN_RESULT
export SAKANA_RESULT

"$MERIT_PY" - <<'PY'
import json
import os
from pathlib import Path

goal = (
    "Develop a physically testable hypothesis for improving "
    "solid-state lithium metal battery interface stability."
)

sources = {
    "direct": Path(os.environ["DIRECT_RESULT"]),
    "cosci": Path(os.environ["COSCI_RESULT"]),
    "robin": Path(os.environ["ROBIN_RESULT"]),
    "sakana": Path(os.environ["SAKANA_RESULT"]),
}

for system, path in sources.items():
    obj = json.loads(path.read_text())

    print(
        system,
        "status=",
        obj.get("status"),
        "goal=",
        repr(obj.get("goal")),
    )

    if obj.get("status") != "completed":
        raise RuntimeError(
            f"NATIVE_NOT_COMPLETED={system}"
        )

    observed = str(
        obj.get("goal") or ""
    ).strip()

    if observed != goal:
        raise RuntimeError(
            "NATIVE_GOAL_MISMATCH="
            f"{system}:"
            f"{observed!r}"
        )

print("NATIVE_SOURCE_PREFLIGHT=PASS")
PY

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

for I in $(seq 1 240); do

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
        echo "VLLM_DIED_DURING_STARTUP" > "$RUN/FAILED"
        exit 31
    fi

    sleep 5
done

if [ "$READY" -ne 1 ]; then
    echo "VLLM_READINESS_TIMEOUT"
    tail -300 "$RUN/vllm.log"
    echo "VLLM_READINESS_TIMEOUT" > "$RUN/FAILED"
    exit 32
fi

export MERIT_OPENAI_BASE_URL="http://127.0.0.1:${PORT}/v1"
export MERIT_SERVED_MODEL="$MERIT_SERVED_MODEL"

echo
echo "===== RUN REAL COMMUNITY ====="

set +e

"$MERIT_PY" - "$RUN" <<'PY'
from pathlib import Path
import json
import os
import sys

from merit.models import BackendResult
from merit.orchestrator import build_request
from merit.community.engine import run_community

run_dir = Path(sys.argv[1])

goal = (
    "Develop a physically testable hypothesis for improving "
    "solid-state lithium metal battery interface stability."
)

request = build_request(
    goal=goal,
    systems="community",
    mode="baseline",
    constraints=[],
    cutoff_year=None,
    use_mesh=False,
)

sources = {
    "direct":
        Path(os.environ["DIRECT_RESULT"]),

    "cosci":
        Path(os.environ["COSCI_RESULT"]),

    "robin":
        Path(os.environ["ROBIN_RESULT"]),

    "sakana":
        Path(os.environ["SAKANA_RESULT"]),
}

backend_results = []

for system, path in sources.items():
    backend_results.append(
        BackendResult(
            system=system,
            status="completed",
            output_dir=str(path.parent),
            return_code=0,
            result_file=str(path),
        )
    )

print(
    "COMMUNITY_REQUEST_RUN_ID=",
    request.run_id,
)

result = run_community(
    run_dir=run_dir,
    request=request,
    backend_results=backend_results,
)

print(
    "COMMUNITY_STATUS=",
    result["status"],
)

print(
    "COMMUNITY_ARCHITECTURE=",
    result["architecture"],
)

print(
    "COMMUNITY_LLM_CALLS=",
    result["usage"]["llm_calls"],
)

print(
    "COMMUNITY_TOTAL_TOKENS=",
    result["usage"]["total_tokens"],
)

print(
    "COMMUNITY_ALIAS_TO_SYSTEM=",
    result["provenance"]["alias_to_system"],
)

print(
    "COMMUNITY_FINAL_TITLE=",
    result["winner"]["title"],
)

print(
    "COMMUNITY_FINAL_HYPOTHESIS=",
    result["winner"]["hypothesis"],
)
PY

COMMUNITY_RC=$?

set -e

echo "COMMUNITY_RC=$COMMUNITY_RC"

if [ "$COMMUNITY_RC" -ne 0 ]; then
    echo "COMMUNITY_EXECUTION_FAILED_RC=$COMMUNITY_RC" \
        > "$RUN/FAILED"

    echo
    echo "===== COMMUNITY PARTIAL ARTIFACTS ====="

    find "$RUN/community" \
        -maxdepth 2 \
        -type f \
        -print \
        2>/dev/null \
        | sort || true

    exit "$COMMUNITY_RC"
fi

echo
echo "===== SCIENTIFIC / CONTRACT ACCEPTANCE ====="

set +e

"$MERIT_PY" - "$RUN" <<'PY'
from pathlib import Path
import hashlib
import json
import os
import sys

run_dir = Path(sys.argv[1])
community_dir = run_dir / "community"

result_path = (
    community_dir
    / "result.json"
)

result = json.loads(
    result_path.read_text()
)

errors = []


def require(
    condition,
    message,
):
    if not condition:
        errors.append(
            message
        )


require(
    result.get("system")
    == "community",
    "system",
)

require(
    result.get("status")
    == "completed",
    "status",
)

require(
    result.get("architecture")
    == "merit-community-v1",
    "architecture",
)

require(
    result.get("model")
    == "muse-glimmer",
    "model",
)

require(
    result.get("base_url")
    == "http://127.0.0.1:8000/v1",
    "base_url",
)

require(
    result.get("contributors")
    == [
        "direct",
        "cosci",
        "robin",
        "sakana",
    ],
    "contributors",
)

usage = (
    result.get("usage")
    or {}
)

require(
    usage.get("llm_calls")
    == 5,
    "usage.llm_calls",
)

require(
    usage.get("review_calls")
    == 4,
    "usage.review_calls",
)

require(
    usage.get("synthesis_calls")
    == 1,
    "usage.synthesis_calls",
)

require(
    usage.get(
        "token_counts_complete"
    )
    is True,
    "usage.token_counts_complete",
)

require(
    isinstance(
        usage.get(
            "total_tokens"
        ),
        int,
    )
    and usage[
        "total_tokens"
    ] > 0,
    "usage.total_tokens",
)

reviews = (
    result.get("reviews")
    or []
)

require(
    len(reviews) == 4,
    "reviews.count",
)

aliases = set()

score_fields = [
    "physical_plausibility",
    "mechanism_quality",
    "specificity",
    "falsifiability",
    "experimental_feasibility",
]

for review in reviews:

    alias = review.get(
        "focus_alias"
    )

    aliases.add(alias)

    for field in score_fields:
        score = review.get(
            field
        )

        require(
            isinstance(
                score,
                int,
            )
            and 1 <= score <= 5,
            f"review.{alias}.{field}",
        )

require(
    aliases
    == {
        "A",
        "B",
        "C",
        "D",
    },
    "review.aliases",
)

winner = (
    result.get("winner")
    or {}
)

for field in [
    "title",
    "hypothesis",
    "mechanism",
    "predicted_outcome",
    "falsification_test",
    "rationale",
]:
    value = winner.get(
        field
    )

    require(
        isinstance(
            value,
            str,
        )
        and bool(
            value.strip()
        ),
        f"winner.{field}",
    )

require(
    isinstance(
        result.get(
            "agreements"
        ),
        list,
    ),
    "agreements",
)

require(
    isinstance(
        result.get(
            "disagreements"
        ),
        list,
    ),
    "disagreements",
)

adopted = (
    result.get(
        "adopted_elements"
    )
    or []
)

require(
    len(adopted) >= 1,
    "adopted_elements.empty",
)

valid_systems = {
    "direct",
    "cosci",
    "robin",
    "sakana",
}

for item in adopted:
    require(
        item.get(
            "source_system"
        )
        in valid_systems,
        "adopted.source_system",
    )

provenance = (
    result.get(
        "provenance"
    )
    or {}
)

require(
    provenance.get(
        "protocol"
    )
    == "anonymous-equal-weight-v1",
    "provenance.protocol",
)

require(
    provenance.get(
        "blind_review"
    )
    is True,
    "provenance.blind_review",
)

alias_map = (
    provenance.get(
        "alias_to_system"
    )
    or {}
)

require(
    set(alias_map)
    == {
        "A",
        "B",
        "C",
        "D",
    },
    "alias_map.keys",
)

require(
    set(
        alias_map.values()
    )
    == valid_systems,
    "alias_map.values",
)

sources = {
    "direct":
        Path(
            os.environ[
                "DIRECT_RESULT"
            ]
        ),

    "cosci":
        Path(
            os.environ[
                "COSCI_RESULT"
            ]
        ),

    "robin":
        Path(
            os.environ[
                "ROBIN_RESULT"
            ]
        ),

    "sakana":
        Path(
            os.environ[
                "SAKANA_RESULT"
            ]
        ),
}

recorded_hashes = (
    provenance.get(
        "native_result_sha256"
    )
    or {}
)

for system, path in sources.items():

    actual = hashlib.sha256(
        path.read_bytes()
    ).hexdigest()

    require(
        recorded_hashes.get(
            system
        )
        == actual,
        f"sha256.{system}",
    )

required_artifacts = [
    "candidates.json",
    "reviews.json",
    "disagreements.json",
    "synthesis.json",
    "telemetry.jsonl",
    "result.json",
    "SUCCESS",
]

for name in required_artifacts:
    require(
        (
            community_dir
            / name
        ).exists(),
        f"artifact.{name}",
    )

require(
    not (
        community_dir
        / "FAILED"
    ).exists(),
    "community.FAILED_present",
)

normalized = sorted(
    p.name
    for p in (
        community_dir
        / "normalized"
    ).glob(
        "*.json"
    )
)

require(
    normalized
    == [
        "cosci.json",
        "direct.json",
        "robin.json",
        "sakana.json",
    ],
    "normalized.files",
)

telemetry_lines = [
    x
    for x in (
        community_dir
        / "telemetry.jsonl"
    ).read_text().splitlines()
    if x.strip()
]

require(
    len(
        telemetry_lines
    )
    == 5,
    "telemetry.count",
)

print(
    "ACCEPTANCE_ERRORS=",
    errors,
)

print(
    "COMMUNITY_STATUS=",
    result.get("status"),
)

print(
    "COMMUNITY_ARCHITECTURE=",
    result.get(
        "architecture"
    ),
)

print(
    "COMMUNITY_MODEL=",
    result.get("model"),
)

print(
    "COMMUNITY_LLM_CALLS=",
    usage.get("llm_calls"),
)

print(
    "COMMUNITY_PROMPT_TOKENS=",
    usage.get(
        "prompt_tokens"
    ),
)

print(
    "COMMUNITY_COMPLETION_TOKENS=",
    usage.get(
        "completion_tokens"
    ),
)

print(
    "COMMUNITY_TOTAL_TOKENS=",
    usage.get(
        "total_tokens"
    ),
)

print(
    "COMMUNITY_ALIAS_TO_SYSTEM=",
    alias_map,
)

print(
    "COMMUNITY_WINNER_TITLE=",
    winner.get("title"),
)

print(
    "COMMUNITY_WINNER_HYPOTHESIS=",
    winner.get(
        "hypothesis"
    ),
)

if errors:
    print(
        "MERIT_COMMUNITY_GLIMMER_SMOKE=FAIL"
    )
    raise SystemExit(1)

print(
    "MERIT_COMMUNITY_GLIMMER_SMOKE=PASS"
)
PY

GATE_RC=$?

set -e

echo "COMMUNITY_GATE_RC=$GATE_RC"

if [ "$GATE_RC" -ne 0 ]; then
    echo "COMMUNITY_GATE_FAILED_RC=$GATE_RC" \
        > "$RUN/FAILED"

    exit "$GATE_RC"
fi

touch "$RUN/SUCCESS"

echo
echo "============================================================"
echo "MERIT_COMMUNITY_GLIMMER_SMOKE=PASS"
echo "RUN=$RUN"
echo "============================================================"

