# MERIT Gemini pilot

The pilot adds a separate service at `https://merit-api.lbl.gov/api/workspace/v1/gemini/`. This is the intended address after installation. The homepage, existing gateway, review portal, Glimmer runners and published reproduction stay in place. Never copy this checkout over the deployed gateway. The public development branch lacks its workspace router and release overlays.

## Update a running Spin pilot

Inside the existing commercial checkout on a Perlmutter login node, run

```bash
git pull --ff-only &&
bash scripts/commercial_nersc.sh --update
```

After a successful push, paste the three printed kubectl lines in the Rancher cluster shell. This changes only the merit-gemini image by digest. It retains the existing route, storage, Secret and model override. The single replica restarts and runs the live probe. Finish active investigations and turns before updating. Leave the gateway running. Do not reimport the original manifests. If the updated deployment cannot start, inspect logs and restore the previous working Gemini revision with Rancher.

## Model selection and cost confirmation

The form defaults to the deployment model. The server lists versioned Gemini text models from the key's catalog at startup. The key stays on the host. Models without rates are disabled. Google may list an inaccessible model. After confirmation, the first use of an alternate model checks JSON dialogue and a required tool call with synthetic messages before submitting any research text to Gemini. The server removes denied or mismatched models until restart. A failed check never substitutes another model. The run, retries and dialogue keep the original model and revision. **Try another model** copies the inputs into a fresh investigation with fresh retrieval.

**Review cost** performs local calculations only. It does not query OpenAlex, invoke Gemini or queue a run. **Confirm and run** submits the request. The server requires a single-use confirmation bound to the owner, request ID and form contents. Estimates expire after ten minutes or a restart. Edits require a fresh estimate. A duplicate submission with the same request ID and input returns its existing run.

The estimate covers the initial workflow through synthesis. MERIT uses the median input and output counts of up to ten recent completed runs for the same owner, model revision and protocol. It adjusts inputs for brief length. It excludes dialogue and adds a small allowance for an alternate model check when needed. Without matching history, the calculation in `services/commercial/pricing.py` uses a heuristic for six abstracts, four runners, repeated context and protocol stages. It estimates one token per four bytes of the submitted brief and pilot. The prediction is approximate, especially for models with different reasoning behavior. A pause may cost less. Retries and follow-ups can increase the bill.

The saved receipt includes the initial forecast for new investigations. Existing and new run pages use recorded input and completion tokens to estimate spending per stage including retries and dialogue. Output is the reported total minus the input for each call. This counts reasoning once even if Gemini includes it in completion tokens. Any excess over the completion count without a matching reasoning breakdown appears as inferred output. Saved runs use the same calculation from their original ledger. Historical forecasts also include this output. Missing usage or totals below the sum of input and completion produce a partial or unavailable estimate. Rates use a [Google Developer API pricing](https://ai.google.dev/gemini-api/docs/pricing) snapshot for standard uncached text. Check and update the snapshot when prices change. Free quotas, cache discounts, taxes and separate startup checks are excluded. To enforce spending limits use provider billing controls.

## Scientific dialogue and revisions

Open a saved investigation and scroll to **Scientific dialogue**. Choose **Reuse question** to copy an earlier prompt into the editor. The first three modes use the coordinator, the original model, saved sources and answered turns. Sending a follow-up spends from the current run’s remaining budget. Existing turns default to Discuss.

* **Discuss** asks about findings, conflicting predictions and sources.
* **Develop** asks for a proposed construction, explicit assumptions, calculations and an independent check. For example, ask for a small integer program and two feasible schedules with different costs.
* **Challenge** asks for a counterexample or decisive experiment and the strongest claim that survives. Check the arithmetic independently. MERIT checks quotation matches and citation IDs. It does not run a solver or certify the proof.
* **Reconvene** starts a separate C3 investigation from a completed run. Enter feedback and optionally attach one answered turn. All four native generators independently receive the original scope, frozen evidence, previous synthesis, feedback and any selected question, reply and check. Reviewers receive the same context. Four cross-reviews, four rebuttals, four revisions and one synthesis follow. New anonymous labels are assigned. Hypothesis A may come from a different generator in the new round.

Use **Review round cost** to estimate only the new work. MERIT estimates the extra context and uses previous revision runs separately from initial investigations. **Confirm and reconvene** starts a new run with its own usage ledger and budget. It skips OpenAlex and evidence review, keeping the same model revision, evidence hash and pilot scope. Use a fresh investigation to change evidence or scope. Links connect the two runs. The original synthesis and thread stay intact. Receipts include parent and selected turn identifiers and a hash of the revision context. The full feedback remains in the private workspace and goes to the model.

## Long briefs and evidence checks

The question field accepts up to 12,000 characters. Longer pastes remain editable and cannot be submitted until shortened. The run page shows a compact title and an expandable brief. Follow-ups remain limited to 2,000 characters. Give explicit OpenAlex terms up to 200 characters for long briefs. Use only public data approved for the external providers.

For a broad brief, enter an optional **Pilot question** of 3–1,000 characters. Pick one intervention, comparator and outcome, and adjust the search terms. BM25 and the evidence reviewer use the pilot alone. The generators, community and dialogue receive the original brief as context alongside the scoped question. The receipt records the review scope. An adequate pilot review makes no claim about the whole brief. A pilot can still pause. Leaving this field empty keeps the full-brief workflow.

Choose **Algorithms and systems** for Community review focused on invariants, cost models, proof obligations, counterexamples and baselines. The evidence reviewer in this mode asks whether a published method, constraint or baseline grounds a falsifiable comparison for a central research question. It records untested targets and missing benchmarks as gaps. Materials remains the default. Both modes use the same four runners, stage schedule, evidence checks and scientific validators. New receipts record the evidence review policy and chosen focus, plus the community policy hash when available. Neither mode executes proposed experiments or verifies mathematical proofs.

The evidence reviewer selects paper-specific passage IDs. The server resolves the OpenAlex ID and exact passage locally, then checks the passage against the original abstract with whitespace normalized. Invalid selections receive targeted feedback, with at most three structured review attempts. An invalid output fails closed. A valid review without qualifying evidence pauses generation. Exact source matching does not establish scientific entailment.

## Resume a community review after budget exhaustion

Reopen the same investigation. If all four proposals validated and community review exhausted its budget, check the saved stage count, estimated additional cost and new cumulative limits. **Confirm and resume community** continues with the original model, evidence, blinded proposals and usage ledger. MERIT checks saved requests and validated outputs before calling the model for unfinished work. A new receipt records each continuation in `community_resumes`. The initial commit still identifies the original investigation.

The forecast uses the larger of a planning allowance and recorded community usage per completed stage, including retries. The new token allowance includes twice the prediction and 250,000 tokens of reservation headroom above prior use. The request allowance includes four attempts per remaining stage and ten extra requests. Existing limits never decrease. These are cumulative resource limits. Actual cost can exceed the estimate.

## Resume a partial native run

Open the failed investigation and review the estimated additional charges and choose **Confirm and retry** next to the failed generator names. This action is available for `NATIVE_GENERATION_INCOMPLETE` with the same account, backend, model revision and protocol version. The server checks the saved request, frozen evidence, receipts, original native results and validated proposal hashes before continuing. The failed directories are archived within the run. Each failed generator restarts from the beginning. Previously validated generators make no new calls. Community review starts only after all four validate. The original usage ledger carries over. A confirmed retry may raise the cumulative limits to 1,500,000 tokens and 150 requests. The estimate uses the recorded failed stages and planning allowances for the community. Unpriced requests retain their reservations. The receipt keeps the original commit and records retry commits and previous failures under `native_retries`.

Robin requires five proposals and ten pairwise judgments. The commercial adapter accepts a bare JSON list of five valid candidates or the native wrapper and can map explicit candidate IDs to their exact labels. It rejects incomplete comparisons and duplicate or unknown winners. Validation failures trigger bounded retries with format feedback. No candidate, judgment or missing text is synthesized by the adapter.

## Publish on Perlmutter and deploy on Spin

Use a Perlmutter login node for this entire block. The Mac and gateway shell are unnecessary. Run from a new directory so the existing Glimmer and reproduction checkouts stay untouched.

```bash
cd "$HOME" &&
release=$(mktemp -d "$HOME/merit-spin.XXXXXXXX") &&
git clone --single-branch --branch feat/commercial-models https://github.com/domsoos/merit.git "$release" &&
cd "$release" &&
bash scripts/commercial_nersc.sh
```

The script logs in to registry.nersc.gov through podman-hpc. Use your own NERSC registry credentials there. It builds the committed files on that node, tests the four native generators with simulated responses, repeats the suite as UID 10001, pushes only m5216/domsoos/merit-gemini and saves the registry digest to runs/commercial-image.txt. Python 3.12 comes from the NERSC pull-through cache. The build does not need a Gemini key. Check for a **Published** line before continuing. Stay on the same node to reuse the build cache on retry.

Publishing stores the image. To serve the pilot, use **one** of these two installation paths in the existing merit-gateway namespace.

### Spin web interface

1. Open [Rancher](https://rancher2.spin.nersc.gov/), select the cluster containing merit-api.lbl.gov and the m5216 project. In Storage → Secrets create an Opaque secret named `merit-gemini-provider` with a field named `GEMINI_API_KEY`. Enter the value only in that secret editor.
2. On Perlmutter run `cat runs/gemini-workload.yaml`. Paste only that file into Rancher's Import YAML editor. The file contains a dedicated 2 GiB PVC, Deployment and Service, with NERSC defaults `registry-nersc` and `nfs-client-vast`. Verify these names against the namespace before importing. Confirm the new merit-gemini workload is ready and the log shows a successful Flash-Lite probe. Startup makes three small, potentially billable API calls.
3. On Perlmutter run `cat scripts/commercial_route.sh` and paste that whole block into the Rancher **cluster shell**. Spin requires the generated hostname on each Ingress (ING-002). MERIT already has an Ingress named `ingress` with the Spin hostname and the public hostname. The script locates the public rule by name, checks for a duplicate prefix and uses a server dry run before appending one route. A version or host change aborts the patch. Existing paths, certificates and deployment images stay in place. Ignore any old `runs/gemini-ingress.yaml` on Spin. A deployed pilot with a healthy pod only needs this routing step.
4. Follow the live verification steps below. The pilot accepts any authenticated MERIT workspace user. Set provider quotas before opening the route.

### Spin CLI with an existing Rancher login

On the same Perlmutter node, load Spin and verify the project, namespace and ingress first. If the CLI is not authenticated use the web interface above or follow the [Rancher CLI instructions](https://docs.nersc.gov/services/spin/cli/). Keep tokens private.

```bash
module load spin/2.0 &&
rancher project &&
rancher kubectl -n merit-gateway get ingress,svc,pvc &&
python3 scripts/commercial_deploy.py --rancher --storage-class nfs-client-vast
```

Review the rendered resources. When ready, run the following only for a first install. It validates the new objects, prompts privately for the key if the secret is missing and waits for readiness before appending the pilot route to the existing Ingress.

```bash
python3 scripts/commercial_deploy.py --rancher --storage-class nfs-client-vast --install
```

See the [NERSC registry](https://docs.nersc.gov/development/containers/registry/) and [Spin storage](https://docs.nersc.gov/services/spin/storage/) guides.

### Repair an existing Gemini deployment after FailedCreatePodSandBox

If Events says `runAsGroup is specified without a runAsUser`, the runtime rejected the pod sandbox before application startup. Keep `fsGroup: 112800` on the pod and set both process IDs on the Gemini container. In Rancher edit the **merit-gemini Deployment** YAML. Remove `runAsUser` and `runAsGroup` from `spec.template.spec.securityContext` if present. Under the existing `securityContext` of the `merit-gemini` container set `runAsUser: 115007` and `runAsGroup: 112800`. Preserve the remaining security settings.

Alternatively, with the Spin module loaded and Rancher already authenticated to the affected cluster, run this targeted patch once on Perlmutter.

```bash
rancher kubectl -n merit-gateway patch deployment merit-gemini --type=strategic \
  -p '{"spec":{"template":{"spec":{"securityContext":{"runAsUser":null,"runAsGroup":null},"containers":[{"name":"merit-gemini","securityContext":{"runAsUser":115007,"runAsGroup":112800}}]}}}}' &&
rancher kubectl -n merit-gateway rollout status deployment/merit-gemini --timeout=8m
```

The Deployment replaces the pod automatically. The image, Secret, storage claim and gateway stay in place. Check Events on the replacement pod if it fails. Wait for 1/1 Ready before adding the route. Any local manifests from before the fix should be regenerated with the updated script and the original digest.

### If a 2.5 Flash-Lite startup check returns GEMINI_HTTP_404

A model listing alone does not establish generation access. [Google documents a prior usage requirement for 2.5 Flash-Lite](https://ai.google.dev/gemini-api/docs/deprecations). For the existing pilot image, use the following in the Rancher cluster shell if 3.1 Flash-Lite is available to your project. Changing the environment restarts only the Gemini deployment and repeats the billable startup check. Use the same model and revision for subsequent turns on a saved run.

```bash
kubectl -n merit-gateway set env deployment/merit-gemini MERIT_GEMINI_MODEL=gemini-3.1-flash-lite
kubectl -n merit-gateway rollout status deployment/merit-gemini --timeout=120s
kubectl -n merit-gateway logs deployment/merit-gemini --tail=30
```

Wait for a passed probe and 1/1 Ready before adding the route. A connection refusal at /healthz is expected while the startup checks run. If the process exits, check the preceding failure in the pod logs.

## Mac or Linux workstation

Start in the root of a clean checkout of `feat/commercial-models`. Use Git and either uv or Python 3.9+ with venv and pip. If uv is missing the launcher installs it inside .venv/uv-bootstrap with longer network timeouts and download retries. This works with the Mac command line tools without Homebrew. Rerun the same command after a network interruption. The separate MERIT environment uses Python 3.12. Start with `bash scripts/commercial.sh` for manual use in your existing browser.

Use `bash scripts/commercial.sh --test-all` to save a full local test report to runs/results.xml. See the [55-test baseline](verification/f2aadf6/) for the archived results. The following commands run the smaller offline suite, list models, and probe Gemini respectively.

```bash
bash scripts/commercial.sh --test
bash scripts/commercial.sh --list
bash scripts/commercial.sh --probe-only
```

The key prompt is hidden. A preconfigured GEMINI_API_KEY also works. Do not put credentials in Git, browser code, command arguments, chat or screenshots. The model list is discovery only. The probe uses two short JSON completions and one required function call. Default selection prefers gemini-3.1-flash-lite, then gemini-3.5-flash-lite, then gemini-2.5-flash-lite in the model catalog. A failed probe stops startup without silently changing the model. Set MERIT_GEMINI_MODEL to change the default. Signed-in users can choose higher-priced models for individual investigations. Check your API quota, pricing and permitted data handling before launch. Paid calls are possible.

For a private rehearsal that asks for cost confirmation, then runs the example and two automated follow-ups, run

```bash
bash scripts/commercial.sh --demo
```

It opens Chromium, reloads during investigation, checks both acknowledgments and reloads after each reply. The browser stays open for further discussion. The sanitized receipt is saved to `runs/merit-<id>.json`. For manual local use, run `bash scripts/commercial.sh` and open http://127.0.0.1:8765/. Local mode binds only loopback, uses browser-scoped ownership and does not test Globus. Keep it off public networks. Local tests use synthetic responses. Production has no synthetic fallback.

## Alternative build on a Docker workstation

Use a Docker host authorized for the NERSC registry. The script builds for linux/amd64, runs the native fixture suite under the observed gateway UID/GID with container networking disabled, pushes only the separate image and records its immutable reference in runs/commercial-image.txt.

```bash
docker login registry.nersc.gov
bash scripts/commercial_publish.sh
```

## Alternative install with direct kubectl access outside Spin

Run the next commands on a workstation with kubectl configured for the right Rancher cluster and access to the merit-gateway namespace. The existing gateway container has no kubectl. Review the selected cluster, ingress class, host TLS configuration, registry pull secret name, UID/GID permissions and default storage class. Existing ingress rules must permit another resource with a more specific path for the same host. The pilot needs HTTPS egress to merit-api.lbl.gov, api.openalex.org and generativelanguage.googleapis.com. The storage must support POSIX locking and SQLite.

```bash
kubectl config current-context
kubectl -n merit-gateway get ingress,deploy,svc,pvc
python3 scripts/commercial_deploy.py
cat runs/gemini-workload.yaml runs/gemini-ingress.yaml
python3 scripts/commercial_deploy.py --install
```

The first Python command renders only. The second validates the new resources with server dry runs, prompts privately if the dedicated Secret is absent, creates a PVC, Deployment and Service, waits for readiness, and only then creates the new path. Use `--storage-class`, `--ingress-class`, `--pull-secret` and `--tls-secret` to specify names when discovery is insufficient. The installer uses create-only semantics. If a step fails, inspect the resources already created before resuming. Keep the PVC.

## Verify the live route

From any workstation without cookies, expect the login page, then HTTP 401 for config. The gateway homepage and review path must still reach their existing handlers.

```bash
base=https://merit-api.lbl.gov/api/workspace/v1/gemini
curl -fsS "$base/" | grep -F 'Sign in with NERSC / Globus'
curl -sS -o /dev/null -w '%{http_code}\n' "$base/config"
```

1. Open the pilot address in a browser. Sign in with the existing NERSC/Globus flow and return to the pilot tab. Each signed-in MERIT identity has separate records. No new passwords or identity headers are used. Authentication allows use of the pilot's Gemini budget by any signed-in MERIT user. It grants no GPU access.
2. Use only public questions. Start the prefilled sodium-ion question with C1, reload during generation and confirm the same run. C1 has four blind reviews, each covering three peers, then one synthesis. C0 has synthesis only. C2, C3 and C4 have 9, 13 and 22 stages respectively. All five website protocols include synthesis. The research ablations are separate.
3. Verify each generator completed, check quotes against the abstracts, and review the stated gaps. NEEDS_EVIDENCE may permit discussing the retained sources. Empty evidence cannot support a cited answer. Use **Refine in a new investigation** to copy the brief, query, focus and protocol. Narrow the question or change the search, then submit to run a fresh review. The earlier record remains unchanged. Never override a scientific pause.
4. Ask "Which two hypotheses disagree most about the expected measurement? Cite the underlying papers and identify one unresolved assumption." Reload and ask "For that disagreement, what control would resolve the assumption? Cite the evidence." Check the answers, inline references and excerpts. Confirm two turns in the same thread, no extra run and the same revision. Use Save receipt. A second user's session must not list or access the first user's runs.
5. A live pass requires backend live, the selected Gemini model, four validated zero exits with matching observed evidence hashes, completed Community stages, a revision ID and two answered turns with source IDs. Review scientific correctness separately. Do not share cookies, raw runner logs or private transcripts.

## Scope and operating limits

* The separate service validates the existing session via a fixed HTTPS GET to /api/workspace/v1/auth/session. It refuses redirects, verifies origin and CSRF on writes, and derives ownership on the server. It never sends the session cookie to Google, OpenAlex or runner children.
* The service requires one replica and a private writable data directory. Completed investigations persist across process restarts. Reloading a browser reconnects to active work. Interrupted jobs retain checkpoints and are marked interrupted. In-flight turns are marked failed for explicit resubmission. A restart does not silently repeat paid inference.
* This portable experiment pulls up to 40 OpenAlex results, reconstructs abstracts, deduplicates and uses local BM25 with doubled titles to select six. Optional OPENALEX_API_KEY applies to OpenAlex. This differs from the deployed MESH/Qwen stack. Gemini screens sources, with exact passage checks and the existing Community validators. Source identity and quotation matches cannot verify entailment, novelty or experimental validity.
* The existing Direct, CoSci, Robin and Sakana commands run concurrently through per-runner loopback endpoints. CoSci uses its pinned patched source with five migrations and a single initial generation, reflection and native overview. Its tool set is restricted to recording functions. The blind proposal comes from its reviewed hypothesis table. Robin uses five candidates and ten pair comparisons. Sakana uses three roots and three expansions. No full-scale benchmark equivalence is claimed.
* The provider uses Google's OpenAI-compatible endpoint. It drops seeds, uses default provider reasoning, records reported token counts, and bounds concurrency at three. The standard limits are 100 attempts and 650,000 tokens. Neon and forecasts above 650,000 tokens use 150 attempts and 1,500,000 tokens. The investigation deadline is 40 minutes. CoSci has 360 seconds for its native workflow. With no matching history the Neon forecast includes an approximate reasoning allowance. Missing usage retains the reservation. The UTF-8 input estimate is conservative. These controls are per run, not a dollar cap. Configure provider project quotas separately. Startup probes count separately and may incur charges after restarts.
* To disable the pilot on Spin, remove only the `/api/workspace/v1/gemini` path under `merit-api.lbl.gov` from the shared Ingress and scale only the merit-gemini Deployment to zero. Never delete the shared Ingress. Retain its PVC for recovery. No changes to the production gateway or Glimmer are required.
