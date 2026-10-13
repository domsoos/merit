# MERIT science gateway — NERSC Spin development reference configuration

**Snapshot:** October 12, 2026. **Environment:** NERSC Spin `development`; project `m5216`; namespace `merit-gateway`.

This directory preserves a *sanitized reference* of the working Spin gateway for code review, incident recovery, and a future controlled deployment. It is **not an instruction to apply all manifests to the current live namespace**. In particular, Rancher generated the live `merit-gateway` Service from the Deployment's ClusterIP port configuration and gave it an owner reference to the Deployment. Creating/updating that Service independently could interfere with Rancher's reconciliation. Review NERSC Spin's supported deployment method before any live or recovery apply.

## Proven working state

- The gateway container successfully imports `services.gateway.app`, serves `/api/health` on TCP 8000 and responds through the in-cluster Service and public **HTTP** Ingress.
- The mounted token file exists at `/etc/merit-secrets/merit-tokens.json`, but **its contents must never be committed**.
- The CFS mount is accessible and supports writing temporary files in `/gateway/runs`.
- A nonexistent status endpoint returned HTTP **401** without auth and **404** with the pilot bearer token (expected).
- The public health URL works over HTTP: `http://ingress.merit-gateway.development.svc.spin.nersc.org/api/health`.
- The Berkeley Lab CNAME request for `merit-api.lbl.gov` was **submitted**, not yet confirmed approved/committed. The intended target is `ingress.merit-gateway.development.svc.spin.nersc.org`.
- HTTPS/TLS, real SFAPI credentials, web-submitted Slurm jobs, and live GitHub Pages wiring are still pending.

## Image version and upstream fix

The production-tested Spin image uses the original f6de6b72c1f3 image with a permission hotfix:

`registry.nersc.gov/m5216/domsoos/merit-gateway:f6de6b72c1f3-permfix1`

The original image's `/app/services/gateway` and `app.py` were root:root, mode `770`/`660`, so a non-root Spin UID couldn't import the module. The hotfix changed permissions using `chmod -R a+rX /app/services /app/src`. The permanent change to `services/gateway/Containerfile` was committed and pushed as `c583e5e` on `feat/glimmer-direct-backend`; it does **not** itself mean a new versioned release image has been deployed. `workingDir: /app` reflects the diagnostic Deployment edit and the image's built-in WORKDIR.

Before producing any subsequent image from the current Git checkout, audit the build context carefully: `COPY services /app/services` includes any untracked files under `services/` unless excluded. Confirm there are no secrets or unexpected untracked sources in the image.

## Resources and security

| Item | Value |
| --- | --- |
| Deployment / Service | `merit-gateway` |
| Ingress | `ingress` |
| Namespace / project | `merit-gateway` / `m5216` |
| Pull secret (reference only) | `registry-nersc` |
| Authentication Secret (reference only) | `merit-pilot-tokens` |
| Token path | `/etc/merit-secrets/merit-tokens.json` |
| CFS host path | `/global/cfs/cdirs/m5216/merit-gateway` |
| Container mount | `/gateway` (read/write) |
| UID / runAsGroup / fsGroup | `115007` / `112800` / `112800` |
| Service port | `8000/TCP` → `8000` |
| Ingress class / path | `nginx` / `Prefix /` |
| Current QoS | `shared` (batch submissions; not an interactive/warm-worker implementation) |

The secret data themselves are intentionally absent. The manifest declares Secret **references**, not credential contents. Do not add a Secret YAML containing tokens or keys. A future SFAPI key should be mounted at a safe path such as `/etc/merit-sfapi/sfapi-private-key.pem`, not `/run/secrets` (which conflicted with the Kubernetes serviceaccount mount during testing).

## Why the ingress routing matters

The initial Ingress retained only the host, lacked the `http.paths` backend and returned `default backend - 404`. NERSC's `nersc.gov/snIncident: ingress violation found` annotation was observed on an earlier Ingress revision, but its specific meaning was not independently diagnosed. Manually adding `http.paths` in YAML resulted in a successful public health response. Do not copy cluster-generated NERSC annotations, `status`, `managedFields`, object UIDs, `clusterIP` or owner references into the source-controlled manifests.

## Preflight checks inside the live Spin pod

Run inside **the Spin pod shell**, not the Perlmutter login node:

```bash
python -c "import services.gateway.app; print('MERIT IMPORT: PASS')"
python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/api/health').read().decode())"
python -c "import urllib.request as u; print(u.urlopen('http://merit-gateway:8000/api/health').read().decode())"
python -c "from pathlib import Path; print('AUTH_SECRET:', Path('/etc/merit-secrets/merit-tokens.json').is_file())"
```

None of these commands prints the bearer token or launches a scientific job. The endpoint `/api/health` is intentionally public, so HTTP is appropriate **for health-only diagnostics**. Never transmit bearer tokens, confidential questions or SFAPI credentials over public HTTP.

## Pending work / resume sequence

1. Wait for the LBLnet DNS acknowledgment and approval/commit; verify with `dig +short merit-api.lbl.gov CNAME`. Do not assume submission equals DNS activation.
2. Follow Berkeley Lab security/review requirements for the externally hosted `lbl.gov` hostname.
3. Obtain an approved TLS certificate/key for `merit-api.lbl.gov` through LBNL and put the key only into a Spin TLS Secret, not Git.
4. Add a **new custom-host Ingress rule** and TLS for `merit-api.lbl.gov` while retaining the current working health route until the new endpoint passes checks.
5. Verify a clean browser TLS chain for `https://merit-api.lbl.gov/api/health`, then validate authenticated requests over HTTPS.
6. Create a short-lived NERSC red SFAPI client with the Spin source-IP preset; mount the private key as a Secret; configure the SFAPI client ID; immediately test one bounded scientific job.
7. Reconcile SFAPI asynchronous task ID to Slurm job ID; confirm CFS `status.json`, `events.jsonl`, `result.json` updates; verify the HTTP results endpoint.
8. Integrate GitHub Pages (frontend `https://domsoos.github.io/merit/`) with an approved per-collaborator authentication flow, quotas, and abuse safeguards. Never embed a shared bearer token in public JavaScript.
9. Separately implement/test any high-priority interactive or warm-worker design. Changing `MERIT_SLURM_QOS` alone does not create an interactive allocation system.

## Git staging

Stage only these specific files (never `git add .`):

```bash
git add deploy/spin/deployment.yaml deploy/spin/service.yaml deploy/spin/ingress.yaml deploy/spin/README.md
git status --short
git commit -m "document working MERIT Spin gateway configuration"
git push origin feat/glimmer-direct-backend
```

Keep root-level `merit-token.json` and all SFAPI/TLS private keys outside the repository. Do not commit generated Kubernetes status sections or password/Secret values.
