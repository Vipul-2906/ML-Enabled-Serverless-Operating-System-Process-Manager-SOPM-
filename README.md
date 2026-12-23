# SOPM — Serverless Operating System Process Manager

SOPM runs JSON requests as asynchronous function jobs. An authenticated web console lets you submit work, follow it through the queue, and inspect results. The default catalog exposes **80 local operations**, including language detection, sentiment analysis, CSV processing, and numerical utilities. You can save a workflow of up to five registered functions and pass fields between steps.

![SOPM public demo showing a real language detection result and its source](docs/dashboard.png)

## Run the demo

Start Docker Desktop in Linux container mode, then run this from the repository root in PowerShell.

```powershell
.\backend\scripts\start-demo.ps1
```

Open [the local console](http://127.0.0.1:8080). Enter the value of `SOPM_API_TOKEN` from the generated `.env` file. The launcher generates credentials on first run and reuses them on restart. Pass `-Port 8082` on the first run if port 8080 is occupied, or edit `SOPM_PORT` in your existing `.env`.

On Linux or macOS, create the credentials with OpenSSL, then start Compose from the repository root.

```bash
if [ ! -e .env ]; then
  (umask 077
   printf 'SOPM_API_TOKEN=%s\nSOPM_INTERNAL_TOKEN=%s\nPOSTGRES_PASSWORD=%s\n' \
     "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" > .env)
fi
docker compose up --build --detach --wait
```

Use `docker compose ps` to inspect health and `docker compose down` to stop the demo while retaining the PostgreSQL volume.

### Three-minute interview demo

1. Run **language detector** with the prefilled French sample. Open the job result to show the language code and model score. Run **sentiment analysis** with the supplied example to show polarity and subjectivity.
2. Select **Reverse and count** if it is already saved, or expand **Create a workflow** and save the prefilled example. Use `{"text":"hello world"}` in **Input JSON** and run the workflow. Inspect both step outputs in the result.
3. Run **factorial calculator** with `{"number":1001}`. Show the failed job and explain how a validation failure differs from a dispatcher interruption.

## Public website

The public profile offers live, no-sign-in examples drawn from published sources. Optional Google sign-in opens a private workspace for custom inputs and saved workflows. The public deployment guide covers HTTPS, configuration, retention, and verification. [Public deployment guide](docs/public-deployment.md)

## Architecture

```mermaid
flowchart LR
    UI[Dashboard or API client] -->|Bearer token| G[Flask gateway]
    G -->|Authenticated owner| S[Scheduler and dispatcher]
    S -->|Jobs, leases, and workflows| P[(PostgreSQL)]
    S -->|Registered operation| W[Warm worker]
```

- **Gateway** serves the console and resolves bearer tokens to workspace owners. The scheduler scopes job and workflow queries to that owner. You can add identities using `SOPM_API_TOKENS`, a JSON mapping from owner names to separate tokens.
- **Scheduler** uses PostgreSQL as both queue and system of record. It claims available jobs with `FOR UPDATE SKIP LOCKED`, commits the claim before calling the worker, and fences writes with a unique claim ID. An interrupted job becomes eligible again after a 45-second lease, with up to three claims. Execution attempts can repeat, so workflows use local functions with no external side effects. [PostgreSQL queue locking behavior](https://www.postgresql.org/docs/current/sql-select.html)
- **Worker** preloads registered Python functions. Language detection uses pretrained `langdetect` profiles locally, and sentiment uses TextBlob's lexicon-based analyzer. Model scores are estimates, particularly on short or ambiguous text. Scheduling uses database order and availability.
- **Deployment** keeps PostgreSQL and worker ports private and binds the gateway to loopback. The local profiles use warm services, a single database, and operator-issued tokens. Public mode runs behind an HTTPS reverse proxy and applies guest quotas, browser authentication, and job retention.

### NLP models and data provenance

- **Language detection.** `langdetect==1.0.9` ships pretrained character n-gram profiles from Nakatani Shuyo's language detector. The upstream profiles were generated from Wikipedia article abstracts. SOPM loads the bundled profiles for inference. [Package documentation](https://pypi.org/project/langdetect/1.0.9/) · [Training corpus reference, section 5.1](https://aclanthology.org/P12-3005.pdf#page=3)
- **Sentiment analysis.** `textblob==0.20.1` uses the default `PatternAnalyzer` and its bundled English sentiment lexicon to calculate polarity and subjectivity. [TextBlob analyzer documentation](https://textblob.readthedocs.io/en/latest/advanced_usage.html#sentiment-analyzers)
- **Training and evaluation.** SOPM uses the packaged artifacts for inference only. Local dashboard presets and smoke tests use hand-written examples. The public demo uses attributed published text and census data. A labeled NLP accuracy benchmark is pending.
- **Operational storage.** PostgreSQL stores job inputs, results, queue state, and saved workflows. The worker reads the NLP artifacts from the installed packages.

### API

Send `Authorization: Bearer <SOPM_API_TOKEN>` with all `/api/` requests.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/functions` | List enabled functions and descriptions |
| POST | `/api/execute` | Queue a function with `function_name` and a JSON-object `payload` |
| GET | `/api/status/<job_id>` | Read an owned job, its result, and attempt count |
| GET | `/api/jobs?limit=25&status=completed` | List recent jobs, optionally filtered by status |
| GET | `/api/stats` | Read workspace counts and average execution time |
| GET, POST | `/api/user-functions` | List or create saved workflows |
| GET, DELETE | `/api/user-functions/<uuid>` | Read or delete an owned workflow |
| POST | `/api/user-functions/<uuid>/execute` | Queue a saved workflow with a JSON-object `payload` |

A workflow definition contains `name` and `steps`. The first step receives the request payload plus any configured fields. A later step receives only its configured fields and the previous result fields named in `from_previous`. For example, `{"text":"reversed"}` maps the previous step's `reversed` result into the next step's `text` argument. Each queued job stores a snapshot of its workflow.

The dashboard reports scheduler-to-worker elapsed time in milliseconds. The result body also includes time spent executing inside the worker. Queue wait, client polling, and container startup are separate measurements.

## Kubernetes on Minikube

Use a dedicated Docker-backed profile with a network-policy-capable CNI. Create `.env` as in the Compose quick start. The script loads content-tagged local images, installs the manifests and secrets, and waits for rollouts. [Minikube image loading](https://minikube.sigs.k8s.io/docs/commands/image/)

```powershell
minikube start --profile sopm-demo --driver docker --cpus 2 --memory 2600 --cni=calico
.\backend\scripts\deploy-kubernetes.ps1
kubectl --context sopm-demo -n sopm port-forward svc/gateway-service 8081:80
```

Open [the Minikube console](http://127.0.0.1:8081). The cluster uses its own PostgreSQL volume. The deployment uses a ClusterIP service and port forwarding for access. Run `minikube stop --profile sopm-demo` to stop the cluster while retaining its volume.

## Verification

With Node.js 22 or newer and the demo running, execute the smoke test from the repository root.

```powershell
node --env-file=.env backend/scripts/smoke.mjs
```

The test checks gateway health, dashboard assets, request validation, language detection, sentiment, CSV processing, job failure, and workflow execution. Set `SOPM_URL` for Minikube and `SOPM_SMOKE_SECOND_TOKEN` to a token configured for a second owner to include isolation checks. The smoke test passed on Docker Compose and Minikube. In Compose, the browser test also covered sign-in, job submission, workflow creation and deletion, and a mobile viewport. An interrupted job recovered on its second attempt after a scheduler restart. GitHub Actions runs the local API smoke test with two owners and verifies public sessions, origin checks, the published examples, submission limits, and Python dependency advisories.

See [Security review](SECURITY.md) for findings, fixes, and deployment boundaries.

## Resume

> Built and locally deployed SOPM, an asynchronous function-execution platform with 80 warm operations, offline NLP, and a live dashboard. Implemented owner-scoped job and workflow APIs and a PostgreSQL queue that recovers interrupted executions.

Interview topics include why the queue and job state share a database, how claim IDs prevent stale dispatchers from overwriting results, and why user-defined workflows compose registered operations. The original prototype is preserved in Git history.
