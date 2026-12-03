# Design Document

## Overview

This design packages the WhispHand demo backend as one non-root container, deploys it to a single Cloud Run instance with the Gemini key injected from Secret Manager, and proves each deploy with an image inspection, a deployed smoke test and a short list of manual checks. It follows `docs/architecture-plan.md` v2.1 (§2.4, §3.12, §6, §7.3, §7.11, §8.7, §11.3, §12) and adds no endpoint, no configuration key and no dependency.

Design decisions (D) used throughout:

| # | Decision | Why |
|---|---|---|
| D1 | `python:3.11-slim` (pinned Debian suite), single stage, wheels only, install from committed `requirements.txt` | The tests run on 3.11; every core dependency has a Linux x86_64 wheel, so no compiler stage is needed. A second stage would only copy a virtual environment. |
| D2 | No `uv`, no `apt-get`, no build tools in the image | Plan D18 (Docker builds need no uv); smaller attack surface. |
| D3 | Selective copy (`backend/` minus a deny list, `demo/`, `assets/`) instead of copy-all with lazy imports | The plan's import isolation (§7.8 rule 10) is enforced by three independent layers: the static import-graph test and runtime blocker (`demo-mode`), the absence of hardware packages (requirements.txt), and now the absence of hardware source files. Copy-all would leave source such as `vision/` in a public image for no benefit. The residual risk of selective copy is a demo-path import of an excluded file; the container tests (Requirement 13) start the app and run the full flow, so that failure appears before deploy. |
| D4 | No hashes in `requirements.txt` | Scaffold fixed `--no-hashes` and left the decision here. Exact pins plus a recorded image digest give reproducibility; hashes would force a scaffold change and add install failures for little gain at MVP scale. Revisit only with a joint change. |
| D5 | Local `docker build` and inspect, then push, deploy by digest. Cloud Build is a fallback | The image must be inspected (layer canary scan, hardware check) before it is public, and the deployed image must be the inspected one. A digest reference guarantees that. |
| D6 | `--max=1`, instance-based billing, concurrency 500, timeout 900, no session affinity | Single in-memory state; see Requirement 6 and the rationale table below. |
| D7 | Secret as pinned-version env reference, dedicated service account with `secretAccessor` on one secret | Verified Secret Manager behaviour (V9). |
| D8 | Env values via a temporary `--env-vars-file` | Comma-containing values; keeps values out of history. |
| D9 | In-place deploy, rollback by traffic to the previous Revision; no candidate tag flow | A tagged candidate has its own host that would have to be added to `ALLOWED_HOSTS`, and a second instance would split the in-memory limiter. Brief downtime during a deploy is accepted. |
| D10 | Burst test uses invalid bodies | The limiter runs before validation and counts admitted requests (demo-mode 9.12, 9.13), so the burst proves the limit with zero Gemini calls. |
| D11 | Probes use `/healthz`, lenient liveness | A liveness restart loses all state; `/healthz` has no external dependency. |
| D12 | Docs and OpenAPI routes are disabled in demo mode (plan X7, adopted G3) | `project-scaffold` disables `/docs`, `/redoc` and `/openapi.json`; this spec tests the result on the image and on the deployed Service. |

Out of scope: a custom domain (allowed, not planned), Cloud Armor or a load balancer, multi-region, CI/CD from GitHub (nothing is pushed automatically), Terraform, programmatic budget shutdown, vulnerability scanning service.

## Architecture

### Build and deploy pipeline

```mermaid
flowchart LR
  subgraph Local["User's Windows machine (PowerShell)"]
    UV[uv.lock + pyproject.toml] -->|uv export core only| REQ[requirements.txt committed]
    REQ --> DF[Dockerfile + .dockerignore]
    DF -->|docker build --platform linux/amd64| IMG[(local image)]
    IMG --> INS{Inspection and canary tests}
    INS -->|pass| PUSH[docker push to Artifact Registry]
    INS -->|fail| STOP[fix, no push]
  end
  PUSH --> AR[(Artifact Registry image by digest)]
  SM[(Secret Manager GEMINI_API_KEY, pinned version)] --> RUN
  AR --> RUN[Cloud Run Service: max 1 instance, runtime SA]
  RUN --> URL[(Service URL https run.app)]
  URL --> SMK[deploy/smoke_test.py]
  SMK -->|pass| OK[record deploy log]
  SMK -->|fail| RB[rollback to previous Revision]
```

### Runtime topology

```mermaid
flowchart TB
  J[Judge browser] -->|HTTPS and WSS| GFE[Google front end: TLS, Host routing, X-Forwarded-For]
  GFE -->|HTTP/1 on PORT| C
  subgraph C["Container: one uvicorn process, PID 1, non-root"]
    A[FastAPI app, backend.main:app, demo mode] --> S[Security: sessions, CSRF, Origin, Host, headers]
    S --> L[DemoLimiter in memory]
    L --> O[Orchestrator and SafetyGate]
    O --> T[Simulated tools, per-session store]
    O --> G[GeminiClient]
    A --> ST[Static: demo/ and assets/]
  end
  G -->|HTTPS, API key from env| GEM[(Gemini API)]
  SM[(Secret Manager)] -.->|resolved at instance start| C
  PR[Cloud Run probes] -->|GET /healthz| A
  C -->|stdout JSON| LOG[(Cloud Logging)]
```

### Smoke test sequence (AT-24)

```mermaid
sequenceDiagram
  participant S as smoke_test.py
  participant R as Cloud Run Service
  S->>R: GET /healthz
  S->>R: POST /api/session (Origin allowed)
  R-->>S: cookie (Secure) + csrf_token
  S->>R: POST /api/settings/consent x2 (CSRF)
  S->>R: GET status, settings, browser/status
  R-->>S: 200 demo-safe, browser state not_initialized
  S->>R: POST settings, estop, browser/setup
  R-->>S: 403
  S->>R: WSS /ws/events + hello(csrf)
  S->>R: POST /api/task {text, selected_email_id}
  R-->>S: 202 {correlation_id}
  R-->>S: WS task_update ... permission_request (full preview)
  S->>R: POST /api/task/confirm approved=true
  R-->>S: WS task_update completed, draft_state saved_unsent
  S->>R: second session GET /api/task/{id}
  R-->>S: 404
  S->>R: burst: N invalid POST /api/task
  R-->>S: 422 x limit, then 429 + Retry-After
  S->>S: scan all captured traffic for key patterns
```

### Test tiers

```mermaid
flowchart LR
  T1[Tier 1 static: no Docker, no network] --> T2[Tier 2 image: Docker, network none]
  T2 --> T3[Tier 3 deployed: smoke_test.py]
  T3 --> T4[Tier 4 manual: XFF two-network check, API metrics, drills, judge checklist]
```

## Verified Facts

Checked on the dates of writing (Wed 11 Nov 2026 plan state) in official documentation. Documentation moved to `docs.cloud.google.com`; `cloud.google.com` URLs redirect there.

| ID | Fact | Source |
|---|---|---|
| V1 | WebSockets work on Cloud Run with no additional configuration. | https://docs.cloud.google.com/run/docs/triggering/websockets |
| V2 | Request timeout default 300 s, maximum 3600 s; exceeded requests close with `504`. Timeouts over 15 minutes call for reconnect-tolerant clients. Flag `--timeout`. | https://docs.cloud.google.com/run/docs/configuring/request-timeout |
| V3 | Containers must listen on `0.0.0.0` on the injected `PORT` (default 8080). Cloud Run terminates TLS and proxies HTTP/1. Linux x86_64 only. The filesystem is in memory and not persistent. On shutdown Cloud Run sends `SIGTERM`, then `SIGKILL` after 10 s. Cloud Run reserves env names such as `PORT`, `K_SERVICE`, `K_REVISION`. | https://docs.cloud.google.com/run/docs/reference/container-contract |
| V4 | WebSocket streams are subject to the request timeout; clients must reconnect; session affinity is best effort; do not enable HTTP/2 end to end; an instance with any open WebSocket is active, CPU is allocated and billed as instance-based; concurrency up to 1000 per container; multi-instance state needs external storage. | https://docs.cloud.google.com/run/docs/triggering/websockets |
| V5 | Default concurrency 80; flag `--concurrency`; the maximum is 1000. | https://docs.cloud.google.com/run/docs/configuring/concurrency and V4 |
| V6 | Service-level `--max` accepts integers from 1; `--min` keeps idle instances warm and they can be restarted at any time; instance-based billing is set with `--no-cpu-throttling` and needs at least 512 MiB; the docs suggest starting with a low `--max` as a cost safeguard. | https://docs.cloud.google.com/run/docs/configuring/max-instances , https://docs.cloud.google.com/run/docs/configuring/min-instances , https://docs.cloud.google.com/run/docs/configuring/billing-settings |
| V7 | Session affinity is optional (`--session-affinity` / `--no-session-affinity`), uses a cookie with a 30-day TTL, and is best effort. | https://docs.cloud.google.com/run/docs/configuring/session-affinity |
| V8 | `gcloud run deploy --source` builds with Cloud Build and stores images in Artifact Registry (repository `cloud-run-source-deploy`); a Dockerfile in the source is used; `--image` deploys a prebuilt image; the deployment health check starts an instance and waits for the startup probe (`--no-deploy-health-check` disables it); a domain-restriction organisation policy can block unauthenticated invocation. `gcloud builds submit --tag` builds with a Dockerfile; `.gcloudignore` (or a generated one from `.gitignore`) limits the upload; `--ignore-file` exists. `gcloud auth configure-docker HOST` configures Docker for Artifact Registry; Cloud Shell includes gcloud and Docker. `gcloud artifacts repositories create REPO --repository-format=docker --location=LOC`. Enabling the Container Scanning API starts billing and scans on push. | https://docs.cloud.google.com/run/docs/deploying-source-code , https://docs.cloud.google.com/sdk/gcloud/reference/builds/submit , https://docs.cloud.google.com/sdk/gcloud/reference/topic/gcloudignore , https://docs.cloud.google.com/artifact-registry/docs/docker/authentication , https://docs.cloud.google.com/artifact-registry/docs/repositories/create-repos |
| V9 | Secrets as env vars are resolved at instance start (the instance does not start if retrieval fails), so Google recommends pinning a version, not `latest`. The service identity needs `roles/secretmanager.secretAccessor`. Deployment checks access. Flags `--set-secrets=ENV=SECRET:VERSION`, `--update-secrets`, `--remove-secrets`, `--clear-secrets`. Regional secrets are unsupported. | https://docs.cloud.google.com/run/docs/configuring/services/secrets |
| V10 | `gcloud run deploy` flags confirmed in the reference: `--image`, `--allow-unauthenticated`, `--ingress` (default `all`), `--port`, `--max`, `--max-instances`, `--min`, `--min-instances`, `--concurrency`, `--[no-]cpu-boost`, `--[no-]cpu-throttling`, `--cpu`, `--memory`, `--timeout`, `--[no-]session-affinity`, `--service-account`, `--startup-probe`, `--liveness-probe`, `--readiness-probe`, `--set-secrets`, `--env-vars-file`, `--set-env-vars`, `--update-env-vars`, `--region`, `--no-traffic`, `--tag`, `--[no-]deploy-health-check`, `--[no-]use-http2`. `--max` is service-level and changes without a new Revision; `--max-instances` is revision-level and immutable per Revision. | https://docs.cloud.google.com/sdk/gcloud/reference/run/deploy |
| V11 | Probe syntax: `--startup-probe httpGet.path=PATH,httpGet.port=PORT,initialDelaySeconds=,failureThreshold=,timeoutSeconds=,periodSeconds=`; defaults delay 0, period 10, timeout 1, threshold 3; `timeoutSeconds` must not exceed `periodSeconds`; with a startup probe, liveness and readiness start only after it passes; the HTTP endpoint is externally reachable; CPU is always allocated while probes run. | https://docs.cloud.google.com/run/docs/configuring/healthchecks |
| V12 | Every service has a hash-based URL and, if the name is short enough, a deterministic URL `https://SERVICE_NAME-PROJECT_NUMBER.REGION.run.app`. | https://docs.cloud.google.com/run/docs/triggering/https-request , https://docs.cloud.google.com/run/docs/custom-urls |
| V13 | Public access is `allUsers` with `roles/run.invoker` (`gcloud run services add-iam-policy-binding SERVICE --member=allUsers --role=roles/run.invoker`), or `--allow-unauthenticated` at deploy. `remove-iam-policy-binding` exists for services. | https://docs.cloud.google.com/run/docs/authenticating/public , https://docs.cloud.google.com/sdk/gcloud/reference/run/deploy (command list) |
| V14 | Budgets send email alerts by threshold; they do not cap usage; programmatic notifications can drive automated responses. | https://docs.cloud.google.com/billing/docs/how-to/budgets , https://docs.cloud.google.com/billing/docs/how-to/budgets-programmatic-notifications , https://docs.cloud.google.com/billing/docs/how-to/control-usage |
| V15 | Rollback: `gcloud run services update-traffic SERVICE --to-revisions=REVISION=100`; `--to-latest` returns traffic to the newest Revision. | https://docs.cloud.google.com/sdk/gcloud/reference/run/services/update-traffic |
| V16 | uvicorn `--proxy-headers/--no-proxy-headers` populate the remote address from `X-Forwarded-For`, trusted only from `--forwarded-allow-ips` (default `127.0.0.1`, `::1`; `*` trusts everything). | https://uvicorn.dev/settings/ |
| V17 | uvicorn `--no-server-header`, `--timeout-graceful-shutdown`, `--limit-max-requests` (terminates the process after N requests), `--limit-concurrency` (503 beyond the limit). | https://uvicorn.dev/settings/ |
| V18 | Cloud Logging stores a JSON object written to stdout in `jsonPayload` (structured log). The `_Default` bucket retention of 30 days comes from a secondary source only (G11). | https://docs.cloud.google.com/logging/docs/structured-logging |
| V19 | `X-Forwarded-For` is documented for Cloud Functions as a comma-delimited list whose first entry is generally the client. No equivalent statement was found in the Cloud Run pages consulted (G4). | https://docs.cloud.google.com/functions/docs/reference/headers |
| V20 | `uv export` writes to stdout by default and accepts `--output-file`; the requirements.txt header and annotation format is not documented on the page consulted (G14). | https://docs.astral.sh/uv/concepts/projects/export/ |

## Plan Gaps and Interim Rules

| # | Gap or conflict | Interim rule adopted here |
|---|---|---|
| G1 | Kill switch. Plan §8.7 item 7 and X15 fix it as: remove public invoker access first, then disable the secret version. | **Adopted.** Order: (1) remove the `allUsers` invoker binding, (2) disable the secret version and revoke the key at its source, (3) delete the Service if needed. The runbook adds, as explanation only, that scaling to zero is not available while the Service receives requests (`--max` cannot be set below 1) and that disabling a secret version does not stop a running instance because env secrets are read at instance start (V6, V9). |
| G2 | Service maximum of one instance. Plan §7.11, §8.7 item 7 and X15 state it as the documented service-level setting. | **Adopted.** Set with the verified service-level flag `--max=1` (V10) and verify `Max: 1` with `describe` after every deploy. The revision-level `--max-instances` flag is not used. |
| G3 | `/docs`, `/redoc` and `/openapi.json` in demo mode. Plan X7 disables them. | **Adopted.** Owned by `project-scaffold`. This spec tests the result (Requirement 12.2, 11.7, smoke check 10). |
| G4 | The `X-Forwarded-For` layout on Cloud Run is not in the Cloud Run docs consulted (V19). The rule itself is the plan's (§7.6 rule 7): take the entry at position `len − TRUSTED_PROXY_HOPS`; if the header is absent or shorter use the socket peer address; otherwise `"unknown"`. | The rule is not redefined here. The two-network verification (Requirement 9.2) stays as the deploy-time check that may change `TRUSTED_PROXY_HOPS` (plan default 1). |
| G5 | `ALLOWED_HOSTS` and `ALLOWED_ORIGINS` must be non-empty at startup but the URL is known only after the first deploy. | Use the deterministic URL (V12) computed beforehand; fallback is a placeholder host and a second Revision. |
| G6 | The container passes the host to uvicorn on the command line, which `Settings` does not see, so the guard "non-local mode only may bind 0.0.0.0" could be bypassed. | The image sets `BIND_HOST=0.0.0.0` and the command reads `$BIND_HOST`, so the validated value and the bound value are the same variable. |
| G7 | The plan and scaffold do not state that `logging_setup.py` emits JSON lines with `severity` and `message`. | Required for structured Cloud Logging entries; otherwise logs are plain text lines. The runbook states the actual format. |
| G8 | No endpoint exposes Gemini call counts, so "zero extra Gemini calls" cannot be read from outside (an endpoint would be new and forbidden). | Burst with invalid bodies, latency assertion, unit-level AT-19 (authoritative), and a manual API-metrics cross-check. Not fully automatable. |
| G9 | Plan §6: the startup preflight "calls `models.list` and fails fast with `llm_unavailable`". It does not say whether a failed preflight aborts startup in demo mode. An abort would crash-loop the Revision during a Gemini outage and make offline image tests impossible. | In demo mode the preflight failure is non-fatal: the `llm` module reports `degraded`, `/healthz` stays `ok`, tasks fail with `llm_unavailable` or `503`. A wrong `GEMINI_MODEL` is then caught by smoke check 8. Request to `ai-orchestrator`. |
| G10 | Gemini tier, spend cap and quota values, the region pricing tier, and automatic budget shutdown are not in the plan and were not verified. | The user reads the key project's quota and tier before the first deploy and sets `GEMINI_MAX_RPM` and the `DEMO_*` ceilings to fit; budget alerts are email only (V14). |
| G11 | The privacy policy says there is no log of what a judge types; Cloud Run request logs still record client addresses, paths and user agents. Log retention default is from a secondary source. | Documented in the runbook; user decides whether to amend the policy; user confirms retention in the console. |
| G12 | Which Docker route the user has (Docker Desktop on Windows or Cloud Shell) is unknown. | User confirms before Wed 18 Nov; Cloud Shell has gcloud and Docker (V8). |
| G13 | The exact `python:3.11-slim-<suite>` tag and Python 3.11's support window up to the deadline were not verified. | Pin the suite and record the base digest at build; the user checks the tag exists and 3.11 is still supported on the build day. |
| G14 | The `uv export` header and annotation format is not documented on the page consulted (V20). | The drift test ignores comment and blank lines and compares the requirement lines. |
| G15 | The plan does not state the billing mode. An accepted task keeps running after `202`, so CPU must stay allocated if no WebSocket is open. | Instance-based billing (`--no-cpu-throttling`). |
| G16 | The plan has no dependency vulnerability scan. | Manual review of the dependency list before the final deploy; Artifact Analysis scanning is optional and billed (V8), left off. |
| G17 | The `docker` pytest marker is not registered in the scaffold `pyproject.toml`. | Request to `project-scaffold`; until then the marker is registered in `backend/tests/conftest.py` of this spec's tests. |
| G18 | No endpoint lists mock drafts (demo-mode G8); the plan has no HSTS requirement. | The smoke test asserts `draft_state` from the task result and the labels in the page. HSTS is not required; Cloud Run terminates TLS. |
| G19 | Several `gcloud` commands used in the runbook were not fetched from the reference: `services enable`, `secrets create`, `secrets add-iam-policy-binding`, `secrets versions disable`, `iam service-accounts create`, `run revisions list`, `artifacts docker images describe`, `logging read`, `projects describe`. They are standard commands but unconfirmed. | Task 4.2 runs `--help` for each and corrects flags before the runbook is final; the static test keeps a list of confirmed flags. |

## Components and Interfaces

### Component 1: `Dockerfile` (illustrative skeleton, not a file)

```
FROM python:3.11-slim-bookworm            # digest recorded per build (G13)
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    WHISPHAND_MODE=demo TOOL_MODE=simulated BIND_HOST=0.0.0.0
WORKDIR /app                              # backend/ is copied below, so backend.main:app resolves from /app (plan X14)
COPY requirements.txt .                   # repository-root file; the build context root is the repository root
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt
COPY backend/ backend/                    # minus .dockerignore deny list
COPY demo/ demo/
COPY assets/ assets/
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER 10001:10001
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn backend.main:app --host \"$BIND_HOST\" --port \"${PORT:-8080}\" --no-proxy-headers --no-server-header --no-access-log --timeout-graceful-shutdown 8"]
```

Notes. `useradd` is in the slim image; if the base lacks it, `adduser` or numeric `USER` alone is used (the UID need not exist in `/etc/passwd`). Files copied by `COPY` are root-owned and read-only to UID 10001. `exec` makes uvicorn PID 1. The command has no literal `0.0.0.0`; the host comes from `$BIND_HOST` (G6). There is no `HEALTHCHECK`. Cloud Run's reserved `PORT` is read by both the command and `Settings`.

Expected image tree under `/app`:

| Path | Present | Reason |
|---|---|---|
| `requirements.txt` | yes | copied for the install layer; harmless |
| `backend/{__init__, main, config, launcher}.py`, `backend/core/*` except `dpi.py`, `security/`, `voice/`, `fusion/`, `llm/`, `orchestrator/`, `mcp_server/`, `demo/` (with `data/emails.json`) | yes | demo runtime |
| `backend/execution/__init__.py`, `backend/execution/email_content.py` | yes, only these | shared pure helpers (plan §3.6) |
| `backend/{tests, devtools, tools, vision}/`, `backend/core/dpi.py`, `backend/execution/{browser, gmail, coordinates, screen_context, desktop}.py` | no | hardware, dev |
| `pyproject.toml`, `uv.lock` (repository root) | no | in the build context, excluded by `.dockerignore`; only `requirements.txt` is copied |
| `demo/`, `assets/` | yes | judge page and shared tokens |
| `frontend/`, `overlay/`, `docs/`, `.kiro/`, `deploy/`, `.env*`, `.git` | no | not needed or sensitive |

Voice code stays: `voice/command_schema.py` is imported in demo mode and `voice_gateway.py` is hardware-free (G16 of demo-mode). Any live handler module under `mcp_server/` that imports a forbidden-set package at module level must be added to the deny list when it appears (P8); the static test below fails when a copied file imports a forbidden name at module level.

### Component 2: `.dockerignore` and `.gcloudignore`

Same pattern list (Requirement 3.1), written deny-list style:

```
.env
.env.*
.git
.gitignore
.gitattributes
.kiro/
docs/
deploy/
frontend/
overlay/
**/node_modules/
dist/
**/__pycache__/
*.pyc
.venv/
.pytest_cache/
.ruff_cache/
.hypothesis/
coverage/
*.log
logs/
chrome-profile/
settings.json
security_audit.log
**/*.md
LICENSE
uv.lock
pyproject.toml
backend/tests/
backend/devtools/
backend/tools/
backend/vision/
backend/core/dpi.py
backend/execution/*
!backend/execution/__init__.py
!backend/execution/email_content.py
Dockerfile
.dockerignore
.gcloudignore
Thumbs.db
```

`requirements.txt` and the `backend/`, `demo/`, `assets/` directories are never excluded.

### Component 3: `requirements.txt` export and drift check

| Item | Rule |
|---|---|
| Command | `uv export --no-dev --no-hashes --no-emit-project --locked -o requirements.txt`, run from the repository root where `pyproject.toml` and `uv.lock` live (plan X14, scaffold 2.5 flags) |
| When to regenerate | Any change to `[project].dependencies`, `uv lock --upgrade`, `uv.lock` change that affects core packages. Same commit as the lock. |
| Drift test | Export to a temp file; compare requirement lines (comments and blanks dropped, CRLF normalised). `--locked` makes `uv` fail instead of silently relocking when `uv.lock` is stale; that failure is also a test failure with a clear message. |
| Content test | Core names present; forbidden set and banned libraries absent; no index URL, no path, no credential. |
| Hashes | Off (D4). |
| Reproducibility | Deterministic set; image not bit-reproducible; digests recorded. |

### Component 4: Service configuration

Environment of the Revision (key set allowed in the temporary env file; secrets are references only). Key names and defaults are those of plan §6 and §7.11. `MAX_INPUT_CHARS` is local-only and is not set; the demo cap is `DEMO_MAX_INPUT_CHARS`. `PORT` is injected by Cloud Run. Service name, region, repository, image name, runtime service account and secret name and version are deployment-only `deploy.ps1` parameters, not application keys, and never enter the env file:

| Key | Value | Plan source | Secret |
|---|---|---|---|
| `WHISPHAND_MODE` | `demo` | §7.11 | no |
| `TOOL_MODE` | `simulated` | §7.11 | no |
| `INPUT_PATH` | code default of the deployed commit (`direct` at the first deploy; `fusion` after P7 if it passes the demo e2e) | §2.4, §7.11 | no |
| `BIND_HOST` | `0.0.0.0` (image default) | §7.11 | no |
| `PORT` | injected by Cloud Run (8080), not set by us | §7.11, V3 | no |
| `ALLOWED_HOSTS` | `<service host>` | §7.11 | no |
| `ALLOWED_ORIGINS` | `https://<service host>` | §7.11 | no |
| `TRUSTED_PROXY_HOPS` | `1`, confirmed by Requirement 9.2 | §7.11 | no |
| `GEMINI_MODEL` | model id chosen at P1 | §6 | no |
| `GEMINI_API_KEY` | `--set-secrets=GEMINI_API_KEY=<secret>:<pinned version>` | §7.11, §8.7 | yes, reference |
| `GEMINI_TIMEOUT_S` | plan values 20 / 30 / 15 s, written in the scaffold format `interpret=20,compose=30,vision=15` | §6 | no |
| `GEMINI_MAX_RPM` | `10` or lower than the key's real quota | §6 | no |
| `GEMINI_MAX_RETRIES` | `2` | §6 | no |
| `GEMINI_SCHEMA_REPAIR_RETRIES` | `1` | §6 | no |
| `MAX_LLM_CALLS_PER_TASK` | `3` | §6 | no |
| `DEMO_MAX_INPUT_CHARS` | `500` | §7.11 | no |
| `DEMO_SESSIONS_PER_IP_PER_HOUR` | `20` (`3` only in the XFF verification Revision) | §7.11 | no |
| `DEMO_TASKS_PER_SESSION_PER_10MIN` | `6` | §7.11 | no |
| `DEMO_TASKS_PER_IP_PER_10MIN` | `12` | §7.11 | no |
| `DEMO_GLOBAL_TASKS_PER_HOUR` | `120` | §7.11 | no |
| `DEMO_GLOBAL_TASKS_PER_DAY` | `1000` | §7.11 | no |
| `DEMO_GLOBAL_GEMINI_CALLS_PER_DAY` | `2000` (lower if the key's budget needs it) | §7.11 | no |
| `DEMO_MAX_ACTIVE_TASKS_GLOBAL` | `5` | §7.11 | no |
| `DEMO_MAX_SESSIONS` | `200` | §7.11 | no |
| `DEMO_SESSION_IDLE_MIN`, `DEMO_SESSION_MAX_MIN` | `30`, `120` | §7.11 | no |
| `DEMO_TASK_TTL_MIN` | `30` | §7.11 | no |
| `DEMO_MAX_WS_PER_SESSION` | `2` | §7.11 | no |
| `DEMO_MAX_DRAFTS_PER_SESSION` | `10` | §7.11 | no |
| `DEMO_ACCESS_CODE` | unset by default; if used, `--set-secrets` reference | §7.11 | yes, reference |

`TRUSTED_PROXY_HOPS`, `ALLOWED_*` and the two `DEMO_*` values changed for the XFF check are the only values that differ between Revisions during the first deploy day.

Cloud Run flags and rationale (all flags in V10 unless noted):

| Flag | Value | Rationale |
|---|---|---|
| `--image` | `REGION-docker.pkg.dev/PROJECT/REPO/NAME@sha256:...` | deploy exactly the inspected image |
| `--region` | user's choice, suggestion `us-central1` | criteria in Requirement 6.9 |
| `--allow-unauthenticated`, `--ingress=all` | public | judges must reach it (V13) |
| `--port` | `8080` | matches the probe port and the default `PORT` |
| `--max` | `1` | in-memory limiter, sessions, store, hub (G2) |
| `--min` | `0`; `1` in the Judging window | cost versus cold start and state loss (V6) |
| `--concurrency` | `500` | `200 sessions × 2 sockets = 400` plus headroom; below the 1000 platform maximum (V4, V5) |
| `--timeout` | `900` | WebSocket streams end at the timeout and the page reconnects (V2, V4); 15 minutes is the point past which Google asks for reconnect-tolerant clients |
| `--cpu`, `--memory` | `1`, `512Mi` | one vCPU for an asyncio server; 512 MiB is the minimum for instance-based billing (V6); raise to `1Gi` if peak utilisation exceeds 70% |
| `--no-cpu-throttling` | set | G15 |
| `--cpu-boost` | set | faster cold start; effect measured, not assumed |
| `--no-session-affinity` | set | single instance (V7) |
| `--service-account` | dedicated SA | least privilege (V9) |
| `--set-secrets` | `GEMINI_API_KEY=NAME:N` | V9 |
| `--env-vars-file` | temp YAML | D8 |
| `--startup-probe`, `--liveness-probe` | Requirement 7 | V11 |
| Not used | `--use-http2`, `--no-deploy-health-check`, `--set-env-vars` for secrets, `--vpc-*`, `--tag`, `--no-traffic` | V4, V8, D9 |

Concurrency and timeouts in context: Cloud Run counts an open WebSocket as an in-flight request for its whole life (V4), so a judge consumes up to two of the 500 slots; the 900 s timeout makes every socket reconnect at least every 15 minutes, which also exercises the reconnect path (session survives, plan §7.3).

### Component 5: Runbook commands (illustrative PowerShell; `deploy.ps1` wraps them)

```
# [USER] one-time setup (variables: $Project $Region $Repo $Service $RunSa $Secret)
gcloud auth login
gcloud config set project $Project
$ProjectNumber = gcloud projects describe $Project --format="value(projectNumber)"
gcloud services enable run.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
gcloud artifacts repositories create $Repo --repository-format=docker --location=$Region
gcloud secrets create $Secret --replication-policy=automatic        # then add the key value in the console
gcloud iam service-accounts create $RunSa --display-name="WhispHand demo runtime"
gcloud secrets add-iam-policy-binding $Secret --member="serviceAccount:$RunSa@$Project.iam.gserviceaccount.com" --role="roles/secretmanager.secretAccessor"
gcloud auth configure-docker "$Region-docker.pkg.dev"

# build, inspect, push (no secrets involved)
docker build --platform linux/amd64 -t whisphand-demo:local .
uv run pytest backend/tests/test_requirements_drift.py backend/tests/test_deploy_static.py backend/tests/test_deploy_image.py
docker tag whisphand-demo:local "$Region-docker.pkg.dev/$Project/$Repo/whisphand-demo:$Tag"
docker push "$Region-docker.pkg.dev/$Project/$Repo/whisphand-demo:$Tag"      # note the digest it prints

# [USER] deploy by digest
gcloud run deploy $Service --region=$Region --image="$Image@$Digest" `
  --allow-unauthenticated --ingress=all --port=8080 --max=1 --min=0 --concurrency=500 --timeout=900 `
  --cpu=1 --memory=512Mi --no-cpu-throttling --cpu-boost --no-session-affinity `
  --service-account="$RunSa@$Project.iam.gserviceaccount.com" `
  --set-secrets="GEMINI_API_KEY=${Secret}:$SecretVersion" --env-vars-file=$EnvFile `
  --startup-probe="httpGet.path=/healthz,httpGet.port=8080,periodSeconds=3,timeoutSeconds=1,failureThreshold=20" `
  --liveness-probe="httpGet.path=/healthz,httpGet.port=8080,periodSeconds=30,timeoutSeconds=5,failureThreshold=3"

# post-deploy
gcloud run services describe $Service --region=$Region --format="value(status.url)"
uv run python deploy/smoke_test.py --base-url "https://$Host"

# rollback and kill switch [USER]
gcloud run revisions list --service=$Service --region=$Region
gcloud run services update-traffic $Service --region=$Region --to-revisions="$PreviousRevision=100"
gcloud run services remove-iam-policy-binding $Service --region=$Region --member=allUsers --role=roles/run.invoker
gcloud secrets versions disable $SecretVersion --secret=$Secret      # second step; does not stop a running instance, so also revoke the key at its source
```

Probe flag strings are quoted because they contain commas. `$EnvFile` is created in `$env:TEMP` with ACL limited to the user, deleted in a `finally` block, and never printed.

`deploy.ps1` sub-commands:

| Sub-command | Does | Changes cloud state |
|---|---|---|
| `check` | tool presence (`gcloud`, `docker`, `uv`), `gcloud config` project and region, pre-deploy checklist tests | no |
| `build` | `docker build`, static and image tests, prints size | no |
| `push` | tag, `docker push`, prints and records digest | yes, asks |
| `deploy` | writes env file, prints the command, asks, runs, then `describe` and checks `Max: 1`, host equals `ALLOWED_HOSTS` | yes, asks |
| `describe` | prints Service URL, Revisions, traffic, scaling, probes, secret references (never values) | no |
| `rollback` | lists Revisions, asks which, runs `update-traffic` | yes, asks |
| `killswitch` | `on` removes `allUsers`; `off` restores; asks; prints the follow-up steps (revoke key) | yes, asks |
| `cost` | opens the Billing reports URL and prints the metric checklist | no |

### Component 6: `deploy/smoke_test.py` (described, not written)

Interface: `--base-url`, `--full`, `--no-burst`, `--report PATH` (JSON summary, no secrets). Environment inputs: `DEMO_ACCESS_CODE`, `GEMINI_API_KEY` (scan only). Exit code 0 only if all executed checks pass. Libraries: `httpx`, `websockets` (already in the stack).

| # | Check | Pass condition | AT |
|---|---|---|---|
| 1 | health | `200`, keys exactly `status`, `mode`, `version`; `mode=="demo"` | AT-24 |
| 2 | headers | CSP equal to plan X8 verbatim (`default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`); `nosniff`; `Referrer-Policy: no-referrer`; `Cache-Control: no-store` on `/api/*`; no ACAO `*`; evil Origin gets no ACAO | AT-24 |
| 3 | session | `200`; `role=="demo"`; cookie flags `HttpOnly`, `SameSite=Strict`, `Secure`; bad Origin `403` | AT-24 |
| 4 | consent | the two demo flags succeed; `cloud_speech` `403` | AT-24 |
| 5 | roles | `GET /api/status`, `GET /api/settings`, `GET /api/browser/status` give `200` with demo-safe values and `state == "not_initialized"` for browser status; `POST /api/settings`, `POST /api/estop`, `POST /api/browser/setup` give `403`; `/api/status` without cookie `401` | AT-24 |
| 6 | websocket | `hello` accepted; no `hello` closes with `4401`; reconnect keeps the session | R15 |
| 7 | task flow | as Requirement 11.4 | AT-24, AT-21 |
| 8 | isolation | foreign task id `404`; no cross-session WS message | AT-20 |
| 9 | error hygiene | statuses as Requirement 11.6; no stack trace markers | AT-18 |
| 10 | public surface | no OpenAPI or docs (plan X7); no `Server: uvicorn` | AT-24 |
| 11 | key scan | no `AIza...` pattern, no key forms | AT-18 |
| 12 | burst | `422`×limit then `429` with integer `Retry-After ≥ 1`; median `429` latency < 1 s | AT-19 |
| 13 | cleanup | `DELETE /api/session` for each session | AT-20 |

Fixture email ids come from `backend/demo/data/emails.json` read from the repository, so the script must run from a checkout. The injection email is skipped for the approval flow and used only in `--full` to assert that the preview recipient is unchanged (`to` still derived from headers).

### Component 7: Tests (files)

| File | Tier | Covers |
|---|---|---|
| `backend/tests/test_requirements_drift.py` | 1 | AT-22 drift, content, no forbidden names |
| `backend/tests/test_deploy_static.py` | 1 | Dockerfile, `.dockerignore`, `.gcloudignore`, env-file generator, `deploy.ps1` and `cloudrun.md` flag list, no `git push` |
| `backend/tests/test_deploy_image.py` | 2 | AT-17 image part, AT-18 layers and runtime canary, guards, PORT, SIGTERM, filesystem, single process, non-root |
| `backend/tests/test_smoke_offline.py` | 1 | `smoke_test.py` against a local demo-mode server with mocked Gemini |
| `deploy/smoke_test.py` | 3 | AT-24, AT-19 burst |

The Docker-tier tests use `subprocess` with fixed argument lists (no shell string interpolation of untrusted values), a random container name, `--rm`, and always remove containers and temporary canary files in `finally`.

## Data Models

### EnvFile (temporary, YAML mapping of string to string)

```
allowed keys: the non-secret rows of the Component 4 table
forbidden: GEMINI_API_KEY, DEMO_ACCESS_CODE, any key whose name contains KEY, SECRET, TOKEN, PASSWORD
values: strings only; ALLOWED_HOSTS has no scheme or port or wildcard; ALLOWED_ORIGINS entries start with https://
```

### DeployLogRecord (table row in `deploy/cloudrun.md`)

```
date_ist, who, phase (first | verification | final | rollback | hotfix)
commit_sha (informational), base_image_digest, image_digest, image_size_mb
revision_name, service_url, region, min_instances
smoke_result (pass | fail + failing checks), measured_cold_start_s, peak_memory_pct
xff_verification (not run | pass | fixed: TRUSTED_PROXY_HOPS=n)
notes, open_gaps
```

### SmokeReport (JSON, no secrets)

```
{ base_url, started_at, finished_at, checks: [{id, name, status: pass|fail|skip, detail_code}],
  burst: {admitted, limited, retry_after_min, median_429_latency_ms}, passed: bool }
```
`detail_code` is a short fixed string (for example `status_mismatch`, `header_missing`), never response content.

### ImageManifest (expected tree and package set, used by tests)

```
required_present: paths of the Components 1 table marked yes
required_absent: paths marked no, plus every forbidden-set distribution and module
required_packages: names in requirements.txt
```

### VerifiedFlagList (test fixture)

Flags confirmed in V10, V11, V13, V15 and the Artifact Registry and Cloud Build pages, one per line. `test_deploy_static.py` fails when `deploy.ps1` or `cloudrun.md` uses a `gcloud` flag outside the list; adding a flag means confirming it in the reference first (G19).

## Correctness Properties

### Property 1: The image contains no hardware package or source

*For any* name in the forbidden set (`opencv-python`/`cv2`, `mediapipe`, `pyautogui`, `pywinauto`, `playwright`, `pillow`/`PIL`), the built image has no installed distribution and no importable module of that name, `requirements.txt` has no entry for it, and none of the excluded source paths exists under `/app`.

**Validates: Requirements 1.4, 1.5, 2.6, 13.4, 13.12**

### Property 2: `requirements.txt` equals a fresh export

*For any* committed state of the root `pyproject.toml` and `uv.lock`, the requirement lines of the committed `requirements.txt` equal the requirement lines of a fresh `uv export` with the fixed flags (comments, blank lines and line endings aside). A dependency change without regeneration fails the test.

**Validates: Requirements 2.1, 2.2, 2.4, 2.5**

### Property 3: Dependencies enter the image only from the committed file

*For any* `Dockerfile` accepted by the static test, the only package installation is `pip install --only-binary=:all: -r requirements.txt`, and there is no `uv`, `apt`, `ADD`, `COPY .`, `ARG` or secret-named `ENV`.

**Validates: Requirements 1.2, 1.3, 1.4, 1.7, 3.5, 13.2**

### Property 4: The Gemini key never appears in the image, logs or responses

*For any* canary key value and any of its derived forms, the canary appears in no image layer, image config, build history, container environment of the image, container log line, response header, response body or WebSocket message produced by the container exercising health, session, consent, task, error and static paths. On the deployed Service, no response captured by the smoke test matches the Google API key pattern or the caller's key.

**Validates: Requirements 3.4, 5.5, 11.8, 13.5, 13.6, 14.2**

### Property 5: The container starts only in a safe demo configuration

*For any* combination of `WHISPHAND_MODE`, `TOOL_MODE`, `BIND_HOST`, `ALLOWED_HOSTS`, `ALLOWED_ORIGINS` and `GEMINI_API_KEY` presence, the container serves `/healthz` if and only if mode is `demo`, tool mode is `simulated`, both lists are non-empty and the key is non-empty; otherwise it exits non-zero without listening and its message names the field and not the key.

**Validates: Requirements 4.8, 1.8, 13.7**

### Property 6: The injected port is honoured

*For any* `PORT` value in the tested set, the container answers `/healthz` with `200` on that port on all interfaces and listens on no other port; with `PORT` unset it uses 8080.

**Validates: Requirements 1.8, 13.8**

### Property 7: The process is non-root and cannot modify the application

*For any* file under `/app`, the runtime user (UID 10001) cannot write or delete it; after the full smoke flow no file outside the temporary directory differs from the image.

**Validates: Requirements 1.6, 7.7, 13.4, 13.10**

### Property 8: SIGTERM ends the process cleanly and in time

*For any* container state with at least one open WebSocket, `SIGTERM` ends the container with exit code 0 within 9 s, before Cloud Run's `SIGKILL` at 10 s.

**Validates: Requirements 7.6, 13.9**

### Property 9: Exactly one server process, effective maximum one instance

*For any* running container, PID 1 is a single `uvicorn` process with no worker children and no reload; *for any* deployed Revision, the effective maximum instance count is 1.

**Validates: Requirements 1.8, 1.9, 6.2, 13.11**

### Property 10: The unauthenticated surface is exactly the plan's surface

*For any* path outside `{/healthz, POST /api/session, static page assets}`, an unauthenticated request does not return application data, and `/docs`, `/redoc` and `/openapi.json` expose no schema or documentation page.

**Validates: Requirements 7.4, 11.2, 11.7, 12.2**

### Property 11: Security headers on every response class

*For any* response class sampled by the smoke test (`200`, `401`, `403`, `404`, `405`, `422`, `429`, static asset), the CSP equals plan X8 verbatim, `nosniff` and `Referrer-Policy: no-referrer` are present, the session cookie carries `Secure`, API responses are `no-store`, no `Access-Control-Allow-Origin: *` appears, and no body or header contains a stack-trace marker.

**Validates: Requirements 11.3, 11.6, 12.1**

### Property 12: Burst beyond the limit is limited before any Gemini call

*For any* number of rapid requests `k` from one session with `k` above `DEMO_TASKS_PER_SESSION_PER_10MIN`, requests after the limit receive `429` `rate_limited` with an integer `Retry-After ≥ 1`, answered faster than a Gemini call, and the burst requests are invalid so none can start a Gemini call.

**Validates: Requirements 11.9, 11.10**

### Property 13: The deployed task flow shows the full preview before any draft

*For any* task run by the smoke test, `create_email_draft` is not `done` before the approval request, the `permission_request` preview contains recipient, subject and non-empty body, an approved task ends with `draft_state` `saved_unsent`, and a rejected task creates no draft.

**Validates: Requirements 11.4**

### Property 14: Sessions are isolated on the deployed Service

*For any* two sessions, a task id owned by one returns `404` to the other, and the other's WebSocket receives no message about it.

**Validates: Requirements 11.5**

### Property 15: Secrets are references and the runtime account is least-privilege

*For any* exported Service configuration, `GEMINI_API_KEY` (and `DEMO_ACCESS_CODE`) appear only as secret references to a pinned numeric version, no plain environment value contains a secret-like name, and the runtime service account has exactly one relevant role binding, `secretAccessor`, on the named secret(s).

**Validates: Requirements 4.9, 5.2, 5.3, 5.5**

### Property 16: The environment file contains only allowed keys with safe values

*For any* generated environment file, its keys are a subset of the allowed set, `ALLOWED_HOSTS` is the Service host without scheme, port or wildcard, `ALLOWED_ORIGINS` is `https://` plus that host, and no secret key is present.

**Validates: Requirements 4.1, 4.4, 4.5, 4.9**

### Property 17: Rollback restores the previous Revision

*For any* Revision pair (previous healthy, current), `update-traffic --to-revisions=PREVIOUS=100` leaves 100% of traffic on the previous Revision and the smoke test passes against it.

**Validates: Requirements 10.1, 10.2**

### Property 18: The kill switch stops anonymous access and is reversible

*For any* state in which the Service is public, removing the `allUsers` invoker binding makes every unauthenticated request fail with `403` and adding it back restores access.

**Validates: Requirements 10.3, 10.5**

### Property 19: The smoke test is non-destructive and leaks nothing

*For any* run, the smoke test ends every session it created, makes at most four Gemini-backed tasks, issues only routes of plan §7.3 and §7.4, and its printed output and report contain no cookie, CSRF token, key, transcript or message text.

**Validates: Requirements 11.1, 11.11, 5.9**

### Property 20: Probes depend on nothing external

*For any* state of Gemini or the network, `/healthz` returns `200` once the app is up, consumes no limiter capacity, and the container starts offline.

**Validates: Requirements 1.12, 7.4, 7.8**

## Error Handling

| Situation | Detection | Response |
|---|---|---|
| Drift between `requirements.txt` and the export | drift test | Fail the build; run the export command and commit with the lock. |
| `uv` not installed on the test machine | test skip with reason | Install `uv` or run the check in the pre-deploy checklist on the user's machine. |
| Docker not available | image tests skipped with reason | Use Cloud Shell (V8) or Docker Desktop; deploy is blocked until the tier-2 tests ran. |
| Forbidden package or file found in the image | tier-2 inspection | Fix `.dockerignore` or the requirements; do not push. |
| Canary found in a layer | layer scan | Stop; find the step (usually a copied `.env`); rebuild; do not push; treat any real key that was ever in the context as leaked. |
| Container exits at startup | `docker run` output, Cloud Run deploy health check (V8) | Read the field and rule in the message; typical causes: empty `ALLOWED_HOSTS`, wrong `WHISPHAND_MODE`, missing key. |
| Deploy fails on secret access | deploy output (V9) | Grant `secretAccessor` to the runtime service account on that secret; confirm the version number exists and is enabled. |
| `allUsers` binding refused | org policy (V8) | Use a project outside the policy; the Service cannot be public otherwise. |
| `Host` not allowed (browser shows 403) | smoke check 1 or 3 | Compare `status.url` host with `ALLOWED_HOSTS`; update in a new Revision (4.6b). |
| `Origin` rejected | session `403` | `ALLOWED_ORIGINS` must be exactly `https://<host>`. |
| WebSocket closes after 15 minutes | expected (V2, V4) | The page reconnects; if it does not, that is a `demo-mode` page defect. |
| `429` from Cloud Run itself (`No available container instances`) | platform response | The single instance is at the concurrency limit or starting; wait; check the metrics. |
| Smoke check 12 shows no `429` | burst result | Limits not applied: check `DEMO_*` env, `TRUSTED_PROXY_HOPS` and that the limiter runs before validation; do not open to judges. |
| All visitors limited together | network B test (9.2) | Raise `TRUSTED_PROXY_HOPS` (G4). |
| Memory over 70% | metrics | Raise to `1Gi`, redeploy, re-measure. |
| Gemini returns errors or quota | task-level `llm_unavailable`, `503` | Check key project quota and tier; lower `GEMINI_MAX_RPM`; the Service stays healthy (G9). |
| Budget alert fires | email | Run the cost check; apply the kill switch if usage is abnormal; budget alerts do not stop spend (V14). |
| Rollback needed | smoke failure after deploy | Requirement 10.1; record in the deploy log. |
| Key leaked or abused | any signal | Revoke the key at its source first, then kill switch, then rotate (5.7). |
| `gcloud` flag rejected | command error | Run `--help` for that command, correct the runbook and the verified-flag list (G19). |

Errors visible to judges are the application's own error bodies (plan §7.3) or Google front end pages; none contains a stack trace (checked by smoke check 9).

## Testing Strategy

Four tiers (diagram above).

**Tier 1, static (no Docker, no network, in CI):** drift and content tests for `requirements.txt` (AT-22); text tests for `Dockerfile`, `.dockerignore`, `.gcloudignore`; the env-file generator; the flag list check over `deploy.ps1` and `cloudrun.md`; the offline smoke run against a local demo-mode server with a mocked Gemini client (`test_smoke_offline.py`). Hypothesis is used for the env-file generator (random hosts must yield valid files or a clear error) and the drift comparison (random comment and ordering noise must not matter, a random added or removed requirement line must fail).

**Tier 2, image (Docker, `--network none` for runtime tests):** build with `--platform linux/amd64` and a canary `.env` in the context; hardware inspection (AT-17); layer scan and runtime canary scan (AT-18); startup guard matrix; `PORT` set; SIGTERM; `docker diff`; non-root; single process; size and local cold start recorded. Offline operation relies on the interim rule that startup does not need Gemini (G9); if the orchestrator makes the preflight fatal, these tests need a stub and the gap becomes a blocker for tier 2.

**Tier 3, deployed:** `deploy/smoke_test.py` (AT-24) with the burst check (AT-19 deployed part). Run on Thu 19 Nov (first deploy; it may move to Fri 20 Nov morning under the plan §12.2 overflow rule), Wed 2 Dec (final deploy, with `--full`, including the regression run after the `INPUT_PATH=fusion` switch) and Fri 4 Dec morning IST (without `--full`, without burst, per Requirement 11.12; submit by 12:00 IST, deadline Sat 5 Dec 03:30 IST). The same script runs locally against a demo-mode server with a mocked Gemini after the switch to `INPUT_PATH=fusion` on Wed 25 Nov (`test_smoke_offline.py`), as a regression.

**Tier 4, manual (recorded in the deploy log):** XFF two-network check (9.2); manual cross-check of the Gemini key's request count around the burst (11.10); memory and cold-start metrics; rollback drill; kill-switch drill and restore; judge checklist of `demo-mode` 20.5; browser check of the page, the Secure cookie and the WebSocket in a normal browser; log scan for `AIza`.

Mapping to the acceptance matrix:

| AT | This spec's part | Where |
|---|---|---|
| AT-17 | image inspection: no hardware package or source in the image; forced simulated tools at container level | Tier 2 (image), Properties 1 and 5 |
| AT-18 | image layer, config and history scan and runtime canary scan (tier 2); response scan of the deployed Service (tier 3) | Tier 2 and 3, Property 4 |
| AT-19 | burst against the deployed Service: `429` after the limit, no extra Gemini call (G8); the in-process limiter tests belong to `demo-mode` | Tier 3 and 4, Property 12 |
| AT-22 | container: drift of `requirements.txt`, build from the committed file, non-root, `/healthz`, `$PORT`, bind rules | Tier 1 and 2, Properties 2, 3, 5 to 9 |
| AT-24 | deployed smoke test: health, consent, task flow with approval, `429` on burst, no key in any response; regression run after the `INPUT_PATH=fusion` switch (local with mocked Gemini on Wed 25 Nov, deployed on Wed 2 Dec) | Tier 3, Properties 4, 10 to 14 |

Test data: canary values are generated per run with `secrets.token_hex(16)`; no real key is ever used in tests. Tests never contact Gemini or Google Cloud; only tier 3 and tier 4 touch the deployed Service.

Each Hypothesis property test runs at least 100 examples (default settings) and is tagged with `Feature: cloud-run-deployment, Property N`.
