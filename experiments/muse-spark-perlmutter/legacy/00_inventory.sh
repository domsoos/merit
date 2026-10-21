#!/usr/bin/env bash
# No Slurm changes; runs on a Perlmutter login node.
set -euo pipefail
printf 'UTC=%s\n' "$(date -u +%FT%TZ)"
printf '\n=== USER ALLOCATIONS ===\n'
if command -v usage.sh >/dev/null 2>&1; then usage.sh; elif [[ -x "$HOME/usage.sh" ]]; then "$HOME/usage.sh"; else echo 'usage.sh not found'; fi
printf '\n=== ACTIVE/PENDING JOBS (READ ONLY) ===\n'
squeue -u "$USER" -o '%.24i %.28j %.2t %.19S %.30R' || true
printf '\n=== QOS AND ACCOUNT ASSOCIATIONS (READ ONLY) ===\n'
sacctmgr -n show assoc user="$USER" format=Account,QOS 2>/dev/null | head -20 || true
printf '\n=== AVAILABLE PARTITION DATA (READ ONLY) ===\n'
sinfo -o '%P %a %l %D %C' | head -30 || true
printf '\n=== STORAGE ===\n'
df -h "$PSCRATCH" || true
printf '\n=== CUDA / RUNTIME CANDIDATES ===\n'
for py in \
  "$PSCRATCH/mosaic/envs/glimmer-vllm/bin/python" \
  "$PSCRATCH/merit/envs/core/bin/python" \
  "$PSCRATCH/mesh/envs/literature-service-v0/bin/python"; do
  if [[ -x "$py" ]]; then
    echo "PY=$py"
    "$py" - <<'PY'
import importlib.util
for x in ('torch','vllm','ray','transformers','huggingface_hub'):
    print(x, bool(importlib.util.find_spec(x)))
PY
  fi
done
printf '\nINVENTORY_COMPLETE=YES (NO JOBS SUBMITTED)\n'
