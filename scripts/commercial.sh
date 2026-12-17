#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
root="$(pwd -P)"
base="$root/.venv/commercial"
export PYTHONPATH="$root/src:$root" LITELLM_LOCAL_MODEL_COST_MAP=True
if ! command -v uv >/dev/null; then
    echo 'Install uv first. On macOS with Homebrew run brew install uv.' >&2
    exit 1
fi
if [[ ! -e "$base/.ready" ]]; then
    (
    unset GEMINI_API_KEY GOOGLE_API_KEY OPENALEX_API_KEY
    mkdir -p "$base"
    if [[ ! -x "$base/env/bin/python" ]]; then uv venv --python 3.12 "$base/env"; fi
    src="$base/cosci"
    rev=cef5bcfec8820865855593b437a941005a9f961a
    patch="$root/third_party/cosci/patches/glimmer_backend_compatibility.patch"
    if [[ ! -d "$src" ]]; then
        git clone https://github.com/Kaimen-Inc/Co-Scientist.git "$src"
        git -C "$src" checkout --detach "$rev"
    fi
    [[ "$(git -C "$src" rev-parse HEAD)" == "$rev" ]]
    if ! git -C "$src" apply --reverse --check "$patch" 2>/dev/null; then git -C "$src" apply "$patch"; fi
    uv pip install --python "$base/env/bin/python" -e "$src" \
        "robin @ git+https://github.com/Future-House/robin.git@4a5cce310f3bc7663a67117db88af43b84733ffe" \
        "fhlmi==1.0.7" "fhaviary==0.37.0" "litellm==1.84.1" "choix==0.4.1" pytest
    "$base/env/bin/python" - <<'PY'
from co_scientist.storage import db
from merit.backends.robin import engine
assert len(db._discover_migrations()) == 5
assert (db.SCHEMA_PATH.parents[2]/"config/prompts/parse_goal.md").is_file()
PY
    touch "$base/.ready"
    )
fi
if [[ "${1:-}" == "--test" ]]; then
    exec "$base/env/bin/python" -m pytest -q tests/commercial
fi
if [[ " $* " == *" --demo "* ]]; then
    (
    unset GEMINI_API_KEY GOOGLE_API_KEY OPENALEX_API_KEY
    uv pip install --python "$base/env/bin/python" playwright
    if [[ -z "${MERIT_CHROMIUM:-}" ]]; then "$base/env/bin/python" -m playwright install chromium; fi
    )
fi
exec "$base/env/bin/python" -m services.commercial "$@"
