#!/usr/bin/env bash
# On a single Perlmutter login node. No model key, cluster login or local venv required.
set -euo pipefail
umask 077
if [[ $# -gt 1 || ( $# == 1 && "$1" != --update ) ]]; then
    echo "Usage: bash scripts/commercial_nersc.sh [--update]" >&2
    exit 2
fi
cd "$(dirname "$0")/.."
for tool in podman-hpc git tar python3; do
    command -v "$tool" >/dev/null || { echo "Missing $tool. Run on Perlmutter." >&2; exit 1; }
done
if [[ $(git rev-parse --abbrev-ref HEAD) != feat/commercial-models ]] || ! git diff --quiet HEAD --; then
    echo 'Publish from a clean feat/commercial-models checkout.' >&2
    exit 1
fi
sha=$(git rev-parse HEAD)
repo=registry.nersc.gov/m5216/domsoos/merit-gemini
image="$repo:$sha"
stage=$(mktemp -d "${TMPDIR:-/tmp}/merit-gemini.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
# Only committed build inputs. Exclude ignored files, local environments and run data.
mkdir "$stage/context"
git archive "$sha" src/merit third_party/cosci scripts/runners scripts/commercial.sh \
    services/gateway/live/live_store.py services/commercial tests/commercial |
    tar -x -C "$stage/context"
podman-hpc login registry.nersc.gov
echo "Building $image"
(
    cd "$stage/context"
    podman-hpc build --build-arg "MERIT_BUILD_COMMIT=$sha" \
        -f services/commercial/Containerfile -t "$image" .
)
podman-hpc push --digestfile "$stage/digest" "$image"
digest=$(cat "$stage/digest")
if [[ ! "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]; then
    echo 'No valid push digest. Do not deploy from an old receipt.' >&2
    exit 1
fi
mkdir -p runs
printf '%s\n' "$repo@$digest" > "runs/commercial-image-$sha.txt"
cp "runs/commercial-image-$sha.txt" runs/commercial-image.txt
echo "Published $repo@$digest"
if [[ "${1:-}" == --update ]]; then
    # The cluster shell is separate from Perlmutter. Print the already
    # validated digest as a literal, with no credentials or shell variables.
    cat > "runs/gemini-update-$sha.sh" <<EOF
kubectl -n merit-gateway set image deployment/merit-gemini merit-gemini=$repo@$digest &&
kubectl -n merit-gateway rollout status deployment/merit-gemini --timeout=5m &&
kubectl -n merit-gateway logs deployment/merit-gemini --tail=15
EOF
    echo 'Published only. After active investigations finish, paste these lines in the Rancher cluster shell:'
    cat "runs/gemini-update-$sha.sh"
    exit 0
fi
python3 scripts/commercial_deploy.py --rancher --offline --image "$repo@$digest" \
    --storage-class nfs-client-vast --ingress-class nginx --pull-secret registry-nersc
echo 'Import runs/gemini-workload.yaml first. After readiness paste scripts/commercial_route.sh into the Rancher cluster shell. No changes made to Spin.'
