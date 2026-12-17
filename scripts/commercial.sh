#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
root="$(pwd -P)"
base="$root/.venv/commercial"
export PYTHONPATH="$root/src:$root" LITELLM_LOCAL_MODEL_COST_MAP=True
export UV_HTTP_TIMEOUT="${UV_HTTP_TIMEOUT:-300}" UV_HTTP_RETRIES="${UV_HTTP_RETRIES:-8}"
# On managed Macs include the trust roots configured in Keychain.
if [[ $(uname -s) == Darwin ]]; then export UV_SYSTEM_CERTS="${UV_SYSTEM_CERTS:-true}"; fi
if ! command -v uv >/dev/null; then
    bootstrap="$root/.venv/uv-bootstrap"
    if [[ ! -x "$bootstrap/bin/uv" ]]; then
        (
        unset GEMINI_API_KEY GOOGLE_API_KEY OPENALEX_API_KEY
        echo "Installing uv in .venv/uv-bootstrap (only needed once)."
        if [[ ! -x "$bootstrap/bin/python" ]]; then python3 -m venv "$bootstrap"; fi
        export PIP_TIMEOUT=300 PIP_RETRIES=8 PIP_DISABLE_PIP_VERSION_CHECK=1
        # Apple's bundled pip 21 cannot resume interrupted wheel downloads.
        "$bootstrap/bin/python" -m pip install 'pip==25.3'
        "$bootstrap/bin/python" -m pip install --resume-retries 10 'uv==0.13.17'
        )
    fi
    export PATH="$bootstrap/bin:$PATH"
fi
if [[ ! -e "$base/.ready" ]]; then
    (
    unset GEMINI_API_KEY GOOGLE_API_KEY OPENALEX_API_KEY
    echo "Setting up MERIT with Python 3.12 and the four native runners."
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
if [[ "${1:-}" == "--test-all" ]]; then
    mkdir -p runs
    exec "$base/env/bin/python" -m pytest -q tests --junitxml=runs/results.xml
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
