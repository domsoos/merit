# MERIT Gemini pilot

The pilot adds a separate service at `https://merit-api.lbl.gov/api/workspace/v1/gemini/`. This is the intended address after installation. The homepage, existing gateway, review portal, Glimmer runners and published reproduction stay in place. Never copy this checkout over the deployed gateway. The public development branch lacks its workspace router and release overlays.

## Mac or Linux workstation

Start in the root of a clean checkout of `feat/commercial-models`. Use Git and either uv or Python 3.9+ with venv and pip. If uv is missing the launcher installs it inside .venv/uv-bootstrap with longer network timeouts and download retries. This works with the Mac command line tools without Homebrew. Rerun the same command after a network interruption. The separate MERIT environment uses Python 3.12. Start with `bash scripts/commercial.sh` for manual use in your existing browser.

Use `bash scripts/commercial.sh --test-all` to save a full local test report to runs/results.xml. See the [55-test baseline](verification/f2aadf6/) for the archived results. The following commands run the smaller offline suite, list models, and probe Gemini respectively.

```bash
bash scripts/commercial.sh --test
bash scripts/commercial.sh --list
bash scripts/commercial.sh --probe-only
```

The key prompt is hidden. A preconfigured GEMINI_API_KEY also works. Do not put credentials in Git, browser code, command arguments, chat or screenshots. The model list is discovery only. The probe uses two short JSON completions and one required function call. Default selection prefers gemini-2.5-flash-lite and then gemini-3.1-flash-lite if listed. Set MERIT_GEMINI_MODEL to a specific accessible Flash-Lite ID to override the order. The hosted service refuses a more expensive model family. Check your API quota, pricing and permitted data handling before launch. Paid calls are possible.

For a private rehearsal that submits the example and two questions automatically, run

```bash
bash scripts/commercial.sh --demo
```

It opens Chromium, reloads during investigation, checks both acknowledgments and reloads after each reply. The browser stays open for further discussion. The sanitized receipt is saved to `runs/merit-<id>.json`. For manual local use, run `bash scripts/commercial.sh` and open http://127.0.0.1:8765/. Local mode binds only loopback, uses browser-scoped ownership and does not test Globus. Keep it off public networks. Local tests use synthetic responses. Production has no synthetic fallback.

## Publish from a Docker workstation

Use a Docker host authorized for the NERSC registry. The script builds for linux/amd64, runs the native fixture suite under the observed gateway UID/GID with container networking disabled, pushes only the separate image and records its immutable reference in runs/commercial-image.txt.

```bash
docker login registry.nersc.gov
bash scripts/commercial_publish.sh
```

## Install on the cluster

Run the next commands on a workstation with kubectl configured for the right Rancher cluster and access to the merit-gateway namespace. The existing gateway container has no kubectl. Review the selected cluster, ingress class, host TLS configuration, registry pull secret name, UID/GID permissions and default storage class. Existing ingress rules must permit another resource with a more specific path for the same host. The pilot needs HTTPS egress to merit-api.lbl.gov, api.openalex.org and generativelanguage.googleapis.com. The storage must support POSIX locking and SQLite.

```bash
kubectl config current-context
kubectl -n merit-gateway get ingress,deploy,svc,pvc
python3 scripts/commercial_deploy.py
cat runs/gemini-workload.yaml runs/gemini-ingress.yaml
python3 scripts/commercial_deploy.py --install
```

The first Python command renders only. The second validates the new resources with server dry runs, prompts privately if the dedicated Secret is absent, creates a PVC, Deployment and Service, waits for readiness, and only then creates the new path. Use `--storage-class`, `--ingress-class`, `--pull-secret` and `--tls-secret` to specify names when discovery is insufficient. The installer uses create-only semantics. If a step fails, inspect the resources already created before resuming. Keep the PVC.

### Rancher UI without kubectl

From the checkout on the publishing workstation run

```bash
python3 scripts/commercial_deploy.py --offline
```

Supply the same optional class and secret name flags if required by the existing ingress or registry. The two output files are YAML streams using JSON syntax. Under the merit-gateway namespace, create a separate opaque Secret named merit-gemini-provider with one key named GEMINI_API_KEY. Enter the value only in the secret editor. Import runs/gemini-workload.yaml first. Confirm merit-gemini is ready and logs show a passed Flash-Lite probe. Then import runs/gemini-ingress.yaml. Leave the existing ingress unchanged. If the cluster rejects a second ingress for the same host, stop before changing the production route and consult the ingress owner.

## Verify the live route

From any workstation without cookies, expect the login page, then HTTP 401 for config. The gateway homepage and review path must still reach their existing handlers.

```bash
base=https://merit-api.lbl.gov/api/workspace/v1/gemini
curl -fsS "$base/" | grep -F 'Sign in with NERSC / Globus'
curl -sS -o /dev/null -w '%{http_code}\n' "$base/config"
```

1. Open the pilot address in a browser. Sign in with the existing NERSC/Globus flow and return to the pilot tab. Each signed-in MERIT identity has separate records. No new passwords or identity headers are used. Authentication allows use of the pilot's Gemini budget by any signed-in MERIT user. It grants no GPU access.
2. Use only public questions. Start the prefilled sodium-ion question with C1, reload during generation and confirm the same run. C1 has four blind reviews, each covering three peers, then one synthesis. C0 has synthesis only. C2, C3 and C4 have 9, 13 and 22 stages respectively. All five website protocols include synthesis. The research ablations are separate.
3. Verify each generator completed, check quotes against the abstracts, and review the stated gaps. NEEDS_EVIDENCE may permit discussing the retained sources. Empty evidence cannot support a cited answer. Never override a scientific pause.
4. Ask "Which two hypotheses disagree most about the expected measurement? Cite the underlying papers and identify one unresolved assumption." Reload and ask "For that disagreement, what control would resolve the assumption? Cite the evidence." Check the answers, inline references and excerpts. Confirm two turns in the same thread, no extra run and the same revision. Use Save receipt. A second user's session must not list or access the first user's runs.
5. A live pass requires backend live, a Flash-Lite model, four validated zero exits with matching observed evidence hashes, completed Community stages, a revision ID and two answered turns with source IDs. Review scientific correctness separately. Do not share cookies, raw runner logs or private transcripts.

## Scope and operating limits

* The separate service validates the existing session via a fixed HTTPS GET to /api/workspace/v1/auth/session. It refuses redirects, verifies origin and CSRF on writes, and derives ownership on the server. It never sends the session cookie to Google, OpenAlex or runner children.
* The service requires one replica and a private writable data directory. Completed investigations persist across process restarts. Reloading a browser reconnects to active work. Interrupted jobs retain checkpoints and are marked interrupted. In-flight turns are marked failed for explicit resubmission. A restart does not silently repeat paid inference.
* This portable experiment pulls up to 40 OpenAlex results, reconstructs abstracts, deduplicates and uses local BM25 with doubled titles to select six. Optional OPENALEX_API_KEY applies to OpenAlex. This differs from the deployed MESH/Qwen stack. Gemini screens sources, with exact passage checks and the existing Community validators. Source identity and quotation matches cannot verify entailment, novelty or experimental validity.
* The existing Direct, CoSci, Robin and Sakana commands run concurrently through per-runner loopback endpoints. CoSci uses its pinned patched source with five migrations and a single initial generation, reflection and native overview. Its tool set is restricted to recording functions. The blind proposal comes from its reviewed hypothesis table. Robin uses five candidates and ten pair comparisons. Sakana uses three roots and three expansions. No full-scale benchmark equivalence is claimed.
* The provider uses Google's OpenAI-compatible endpoint. It drops seeds, uses default provider reasoning, records reported token counts, and bounds concurrency at three. A run including dialogue has a 100-attempt ceiling, a 650,000-token reservation budget and a 20-minute investigation deadline. Missing usage retains the reservation. The UTF-8 input estimate is conservative. These controls are per run, not a dollar cap. Configure provider project quotas separately. Startup probes count separately and may incur charges after restarts.
* To disable the pilot, remove only its dedicated ingress and scale only the merit-gemini Deployment to zero. Retain its PVC for recovery. No changes to the production gateway or Glimmer are required.
