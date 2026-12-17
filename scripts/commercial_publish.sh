#!/usr/bin/env bash
# Run from a Docker host with NERSC registry push rights.
set -euo pipefail
cd "$(dirname "$0")/.."
test "$(git branch --show-current)" = feat/commercial-models
if [[ -n "$(git status --porcelain --untracked-files=normal)" ]]; then
    echo 'Build a clean commercial checkout so receipts identify the exact source.' >&2
    exit 1
fi
sha=$(git rev-parse HEAD)
repo=registry.nersc.gov/m5216/domsoos/merit-gemini
image="$repo:$sha"
docker build --platform linux/amd64 -f services/commercial/Dockerfile --build-arg "MERIT_BUILD_COMMIT=$sha" -t "$image" .
docker run --platform linux/amd64 --rm --network none --user 115007:112800 \
    --entrypoint /app/.venv/commercial/env/bin/python "$image" \
    -m pytest -p no:cacheprovider -q tests/commercial
docker push "$image"
ref=$(docker image inspect "$image" --format '{{range .RepoDigests}}{{println .}}{{end}}' | grep -F "$repo@sha256:" | head -1)
mkdir -p runs
printf '%s\n' "$ref" > runs/commercial-image.txt
printf 'Published %s\n' "$ref"
