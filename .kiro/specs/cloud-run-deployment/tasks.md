# Implementation Plan

## Overview

This plan packages and deploys the WhispHand demo (`WHISPHAND_MODE=demo`) to Google Cloud Run. It implements `docs/architecture-plan.md` v2.1 §3.12, §7.11, §8.7, §11.3 and §12 with the requirements and design of this spec. Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST. Internal submission target: Fri 4 Dec by 12:00 IST. Feature freeze: end of Tue 1 Dec.

Dates and phases:

| Date | Phase | Scope |
|---|---|---|
| Wed 18 Nov | P4 prep | Decisions, Dockerfile, ignore files, offline and image tests, deploy tooling, user's cloud setup |
| Thu 19 Nov (may overflow to Fri 20 Nov morning) | P4 first deploy | Build, inspect, push, deploy, post-deploy checks, smoke test (AT-17 image inspection, AT-18, AT-22, AT-24) |
| Wed 25 Nov | P7 regression | Re-run the smoke test locally with a mocked Gemini after `INPUT_PATH=fusion` (task 4.6) |
| Wed 2 Dec | P9 hardening and final deploy | Re-run all tiers, drills, final deploy, burst test against the deployed service (AT-19), regression run of the smoke test on the deployed service, `min-instances` for the judging window |
| Thu 3 Dec | P9 | Runbook polish, judge instructions, open decisions (buffer afternoon) |
| Fri 4 Dec morning IST | Final smoke | Smoke test, log and metric check, go/no-go; submit by 12:00 IST (deadline Sat 5 Dec 2026, 3:30 AM IST) |

Overflow rule (plan §12.2 load warning): Thu 19 Nov is at or above one person's day. The first deploy and smoke test may move to Fri 20 Nov morning; the plan then moves the dashboard typed-command box (`frontend-experience`) from Fri 20 to Sat 21 Nov. Tasks 5.1 to 5.7 keep their order and are done on Fri 20 Nov; nothing in 5.x is dropped. Wed 2 Dec is the final deploy day and does not move; Fri 4 Dec morning IST is the last smoke before the 12:00 IST submission target.

Prerequisites: P1 (committed `requirements.txt`, `uv.lock`, `config.py` guards, `/healthz`), P3 (orchestrator, `POST /api/task`, simulated tools), and the `demo-mode` P4 tasks (mode guard, `DemoLimiter`, store, anonymous sessions, judge page, headers). If the judge page is not working locally on Wed 18 Nov, task 5.3 deploys the API anyway to prove the platform path (Requirement 15.3).

Marking. Tasks marked **[USER]** need the user's manual action, account, billing or explicit permission before any command that creates, changes or deletes cloud state is run. The assistant explains each command first. Nothing is pushed to GitHub automatically; no task runs `git push`.

Plan gaps found while writing this spec are listed as G1 to G19 in `design.md`. Interim rules there apply until the plan is updated. G1, G2 and G3 are adopted plan decisions (X15, §8.7 item 7, X7). Items that need another spec's change (G6, G7, G9, G17) are recorded as requests in task 1.2, not edited here.

Cut line (plan §12.2): none of this work is cut. If time is short, drop in this order: `.gcloudignore` and the Cloud Build fallback; the custom domain; the manual API-metrics cross-check; the rollback drill detail. Never drop: image inspection and canary scan, the smoke test, key protection, the burst check, the kill-switch drill.

## Task Dependency Graph

```mermaid
flowchart TD
  subgraph D0[Wed 18 Nov: decisions and build artifacts]
    T1_1[1.1 USER decisions] --> T2_1[2.1 Dockerfile]
    T1_1 --> T3_1[3.1 USER project, billing, budget, APIs]
    T1_1 --> T4_1[4.1 Confirm gcloud commands]
    T1_2[1.2 Prerequisite check and requests] --> T2_1
    T2_1 --> T2_4[2.4 Static tests]
    T2_2[2.2 Ignore files] --> T2_4
    T2_3[2.3 Drift test AT-22] --> T2_4
    T2_1 --> T2_5[2.5 Image tests AT-17 AT-18]
    T2_2 --> T2_5
    T3_1 --> T3_2[3.2 USER Artifact Registry and Docker auth]
    T3_2 --> T3_3[3.3 USER secret, service account, IAM]
    T4_1 --> T4_2[4.2 Runbook v1]
    T4_2 --> T4_3[4.3 deploy.ps1]
    T4_3 --> T4_4[4.4 smoke_test.py and offline test]
    T2_4 --> T2_6[2.6 Run tiers 1 and 2, measure]
    T2_5 --> T2_6
    T4_4 --> T4_5[4.5 Tooling checkpoint]
    T2_6 --> T4_5
  end
  subgraph D1[Thu 19 Nov: first deploy]
    T4_5 --> T5_1[5.1 USER pre-deploy checklist]
    T3_3 --> T5_1
    T5_1 --> T5_2[5.2 USER push by digest]
    T5_2 --> T5_3[5.3 USER first deploy]
    T5_3 --> T5_4[5.4 USER XFF two-network check]
    T5_4 --> T5_5[5.5 USER smoke test and measurements]
    T5_5 --> T5_6[5.6 Deploy log and findings]
    T5_6 --> T5_7[5.7 First-deploy checkpoint]
  end
  subgraph D2[Wed 2 Dec: hardening and final deploy]
    T5_7 --> T4_6[4.6 Regression after INPUT_PATH=fusion, Wed 25 Nov]
    T4_4 --> T4_6
    T4_6 --> T6_1[6.1 Re-run all tiers on freeze commit]
    T6_1 --> T6_2[6.2 USER rollback drill]
    T6_1 --> T6_3[6.3 USER kill-switch drill]
    T6_2 --> T6_4[6.4 USER final deploy, smoke full, burst]
    T6_3 --> T6_4
    T6_4 --> T6_5[6.5 USER min-instances and cost check]
    T6_4 --> T6_6[6.6 USER abuse spot checks]
    T6_5 --> T6_7[6.7 Hardening checkpoint]
    T6_6 --> T6_7
  end
  subgraph D3[Thu 3 Dec to Fri 4 Dec]
    T6_7 --> T7_1[7.1 Runbook polish]
    T7_1 --> T7_2[7.2 USER open decisions]
    T7_2 --> T8_1[8.1 USER final smoke Fri morning IST]
    T8_1 --> T8_2[8.2 Final record and go/no-go]
  end
```

```json
{"waves":[
  ["1.1","1.2"],
  ["2.1","2.2","2.3","3.1","4.1"],
  ["2.4","3.2","4.2"],
  ["2.5","3.3","4.3"],
  ["2.6","4.4"],
  ["4.5"],
  ["5.1"],
  ["5.2"],
  ["5.3"],
  ["5.4"],
  ["5.5"],
  ["5.6"],
  ["5.7"],
  ["4.6"],
  ["6.1"],
  ["6.2","6.3"],
  ["6.4"],
  ["6.5","6.6"],
  ["6.7"],
  ["7.1"],
  ["7.2"],
  ["8.1"],
  ["8.2"]
]}
```

## Tasks

### Wed 18 Nov: decisions, build artifacts, deploy tooling

- [ ] 1. Preconditions and decisions
  - [ ] 1.1 **[USER]** Confirm the open decisions and write them in the checklist of `deploy/cloudrun.md` (task 4.2 creates the file; keep them in the conversation until then): Google Cloud project id and number; billing account linked; region (suggestion `us-central1`, criteria in Requirement 6.9); service name (default `whisphand-demo`); Docker route (Docker Desktop on Windows or Cloud Shell, G12); whether `DEMO_ACCESS_CODE` is used (default no); the `min-instances=1` window dates (default Wed 2 Dec to the end of judging); Gemini tier and the quota values read from the key's project (G10); the budget amount for alerts; the `GEMINI_MODEL` id chosen at P1. _Requirements: 5.8, 6.8, 6.9, 15.5_
  - [ ] 1.2 Check the prerequisites and record requests to other specs. Verify: committed `requirements.txt`, `pyproject.toml` and `uv.lock` at the repository root (plan X14), and `backend.main:app` importable from the root; `config.py` guards and `/healthz`; orchestrator and `POST /api/task`; the `demo-mode` page works locally with a mocked Gemini. Record, as requests (not edits) to the owning specs: G6 `create_app` and the entry command use the same `BIND_HOST`; G7 `logging_setup.py` emits JSON lines with `severity` and `message`; G9 a failed Gemini preflight is non-fatal in demo mode (`ai-orchestrator`); G17 register the `docker` pytest marker. _Requirements: 15.3, 1.12, 12.2_

- [ ] 2. Build artifacts and tests
  - [ ] 2.1 Write the `Dockerfile` at the repository root following Component 1 of the design: pinned `python:3.11-slim-<suite>`, single stage, `pip install --no-cache-dir --only-binary=:all: -r requirements.txt`, explicit `COPY` of `backend/`, `demo/`, `assets/`, numeric non-root `USER 10001:10001`, the `ENV` defaults, no `ARG`, no `HEALTHCHECK`, and the `sh -c "exec uvicorn backend.main:app ..."` command (no `--factory`; `WORKDIR /app`, `backend/` copied under it, plan X14) with `$BIND_HOST`, `${PORT:-8080}`, `--no-proxy-headers`, `--no-server-header`, `--no-access-log`, `--timeout-graceful-shutdown 8`. Record the base image digest in the deploy log at build time. _Requirements: 1.1 to 1.10, 3.5_
  - [ ] 2.2 Write `.dockerignore` and `.gcloudignore` with the list of Component 2 (deny list, one negation pair for `backend/execution/`). Exclude the root `pyproject.toml` and `uv.lock` (they are in the build context but never copied) and do not list `backend/pyproject.toml` or `backend/uv.lock`. Confirm `requirements.txt`, `backend/`, `demo/`, `assets/` are not excluded. _Requirements: 1.4, 3.1, 3.3_
  - [ ] 2.3 Write `backend/tests/test_requirements_drift.py` (AT-22): export with the scaffold command into a temp file, compare requirement lines ignoring comments, blanks and line endings, fail with a diff; content tests (core names present; forbidden set and banned libraries absent; no index URL, path or credential); `--locked` failure gives a clear message; skip only when `uv` is missing, with a visible reason. Hypothesis tests for the comparison (noise ignored, a changed requirement line detected). _Requirements: 2.1 to 2.8_
  - [ ] 2.4 Write `backend/tests/test_deploy_static.py`: Dockerfile rules (13.2), `.dockerignore` and `.gcloudignore` rules (3.2), a scan that no copied source file imports a forbidden-set name at module level, the env-file generator rules (allowed key set, host and origin shapes, no secrets; Hypothesis over random hosts), and the flag-list test over `deploy/deploy.ps1` and `deploy/cloudrun.md` once they exist (skip with reason until task 4.3). _Requirements: 3.2, 4.1, 4.4, 4.5, 4.9, 13.2, 13.3_
  - [ ] 2.5 Write `backend/tests/test_deploy_image.py` (tier 2, marker `docker`, skipped with a visible reason when Docker is absent): build with `--platform linux/amd64` and a canary `.env` in the context; hardware inspection and expected tree (AT-17); layer, config, history and `inspect` canary scan (AT-18); runtime canary scan with `--network none` over health, session, consent, a failing task, error paths, every static asset and a WebSocket session, including `docker logs`; startup guard matrix; `PORT` matrix; SIGTERM exit 0 within 9 s with an open WebSocket; `docker diff`; non-root and read-only `/app`; single PID 1 process. Use fixed argument lists, random container names and `finally` cleanup. _Requirements: 1.5, 1.6, 4.8, 7.6, 7.7, 13.4 to 13.12_
  - [ ] 2.6 Run tiers 1 and 2 locally (Docker needed), fix failures, and record: image size (target ≤ 400 MB), local start to `/healthz` `200` time (target ≤ 5 s), and the base image digest. If the container needs Gemini at startup (G9), stop and report the blocker to the user instead of stubbing it. _Requirements: 1.11, 1.12, 13.1_

- [ ] 3. Google Cloud setup **[USER]** (can run in parallel with task 2)
  - [ ] 3.1 **[USER]** Select or create the project, link billing, create the Cloud Billing budget with email alerts at 50%, 90% and 100% (alerts do not cap spend), enable the Cloud Run, Artifact Registry and Secret Manager APIs (and Cloud Build only if the fallback is wanted), read the project number. Run `gcloud auth login` and `gcloud config set project`. The assistant explains each command and waits for permission. _Requirements: 6.12, 8.2_
  - [ ] 3.2 **[USER]** Create the Artifact Registry Docker repository in the chosen region and run `gcloud auth configure-docker REGION-docker.pkg.dev`. _Requirements: 8.2, 8.4_
  - [ ] 3.3 **[USER]** Create the secret and add the Gemini key as its first version in the Google Cloud console (never on a command line). Create the runtime service account. Grant it `roles/secretmanager.secretAccessor` on that secret only. Confirm the deploying user has `roles/iam.serviceAccountUser` on the runtime service account. Record the secret name and the pinned version number. If a `DEMO_ACCESS_CODE` is used, do the same for a second secret. _Requirements: 5.1 to 5.4, 8.2_

- [ ] 4. Deploy tooling
  - [ ] 4.1 Confirm each unverified `gcloud` command with `--help` and correct flags before they are written into the runbook (G19): `services enable`, `secrets create`, `secrets add-iam-policy-binding`, `secrets versions disable`, `iam service-accounts create`, `run revisions list`, `artifacts docker images describe`, `logging read`, `projects describe`. Build the verified-flag list fixture from the design (V10, V11, V13, V15 and this task). _Requirements: 8.7, 13.3_
  - [ ] 4.2 Write `deploy/cloudrun.md` version 1 with the sections of Requirement 8.1: safety rules, the `[USER]` steps, variables, pre-deploy checklist, build and inspect, push, deploy by digest, ordering for `ALLOWED_HOSTS` (deterministic URL first, placeholder fallback), post-deploy checks, XFF two-network procedure, smoke test, rollback, kill switch (plan §8.7 item 7 order: remove public invoker access, then disable the secret version, plus the explanation that a running instance keeps the key and the key is also revoked at its source), key revoke and rotation, cost check, troubleshooting table, deploy log table, open-items checklist. Include the requests to other specs from task 1.2. _Requirements: 4.6, 5.6, 5.7, 8.1, 8.2, 8.10, 9.1 to 9.3, 10.1 to 10.7_
  - [ ] 4.3 Write `deploy/deploy.ps1` with sub-commands `check`, `build`, `push`, `deploy`, `describe`, `rollback`, `killswitch`, `cost`: parameters for all variables, prints every command, confirmation (default no) before any state-changing command, dry-run mode, temporary env file created in the user's temp directory with limited ACL and deleted in `finally`, `describe` after deploy that asserts effective `Max: 1`, URL host equal to `ALLOWED_HOSTS`, secret shown as a reference, no `git` command, no secret value anywhere. _Requirements: 4.4, 4.5, 6.2, 8.7, 8.8_
  - [ ] 4.4 Write `deploy/smoke_test.py` and `backend/tests/test_smoke_offline.py` per Component 6: checks 1 to 13, flags `--base-url`, `--full`, `--no-burst`, `--report`, key scan with pattern and caller key, burst with invalid bodies, latency assertion, cleanup in `finally`, output and report without cookies, tokens, keys or message text. The role-limit check (check 5) expects `200` with demo-safe values for `GET /api/status`, `GET /api/settings` and `GET /api/browser/status` (`state == "not_initialized"`) and `403` for `POST /api/settings`, `POST /api/estop` and `POST /api/browser/setup` (plan §7.3). The header check expects the plan X8 CSP verbatim, `nosniff`, `Referrer-Policy: no-referrer` and the `Secure` cookie flag. The offline test runs it against a local demo-mode server with a mocked Gemini client and asserts every check passes. Use the request sequence from `demo-mode` task 11.4. _Requirements: 11.1 to 11.13_
  - [ ] 4.5 Tooling checkpoint: `ruff`, tier 1 tests (including the flag-list test now that `deploy.ps1` and `cloudrun.md` exist) and tier 2 tests green; confirm the runbook has no secret, no `git push`, no `--use-http2`, no `--no-deploy-health-check`. Record AT-17 (image inspection), AT-18 (image part) and AT-22 evidence in `docs/kiro-evidence/`. _Requirements: 12.1, 13.3_
  - [ ] 4.6 **Wed 25 Nov** regression: after `INPUT_PATH=fusion` is switched on (P7), run `test_smoke_offline.py` and the tier 1 tests again against a local demo-mode server with a mocked Gemini client. Every smoke check must give the same result as with `INPUT_PATH=direct`; record any difference as a defect for the owning spec (`multimodal-fusion` or `ai-orchestrator`) and do not change the smoke test to hide it. The deployed regression run is part of task 6.4. _Requirements: 11.13, 15.7_

### Thu 19 Nov: first deploy (all cloud-changing steps need the user's permission)

- [ ] 5. First deploy and verification
  - [ ] 5.1 **[USER]** Run `deploy.ps1 check` and `deploy.ps1 build`: the pre-deploy checklist (Requirement 8.9): full backend suite, unskipped drift test, static and image tests, demo e2e (AT-21), size and cold start recorded, clean `requirements.txt`, `Dockerfile` and `.dockerignore`. _Requirements: 8.9_
  - [ ] 5.2 **[USER]** Run `deploy.ps1 push` (asks first). Record the image digest and base digest in the deploy log. _Requirements: 8.3, 8.4_
  - [ ] 5.3 **[USER]** Run `deploy.ps1 deploy` (asks first): compute the deterministic URL from the service name, project number and region (V12), write `ALLOWED_HOSTS` and `ALLOWED_ORIGINS`, deploy by digest with all flags of Requirement 6 and 7, then `describe`. Confirm the effective maximum is 1, the Service URL host equals `ALLOWED_HOSTS`, and the secret appears as a reference. If the URL differs or the name is too long, do the placeholder-then-update sequence (4.6b). If `allUsers` is refused by an organisation policy, stop and report. If the page is not working yet, run only the API checks and record what is missing. _Requirements: 4.2 to 4.6, 6.1 to 6.13, 7.1 to 7.3, 9.1, 15.3_
  - [ ] 5.4 **[USER]** XFF two-network check (Requirement 9.2, 9.3): deploy a verification Revision with `DEMO_SESSIONS_PER_IP_PER_HOUR=3`, send four `POST /api/session` requests from network A with different forged `X-Forwarded-For` values (expect `200, 200, 200, 429`), then one from network B such as a phone hotspot (expect `200`). If either fails, correct `TRUSTED_PROXY_HOPS`, repeat, and report the finding to `demo-mode`. Then deploy the Revision with the plan default (counters reset). Record the result (G4). _Requirements: 9.2, 9.3_
  - [ ] 5.5 **[USER]** Run `deploy/smoke_test.py --base-url https://HOST --full` (all checks including the burst; the burst limits the caller's IP for up to 10 minutes; AT-19 evidence against the deployed service is taken at 6.4, this run is a first trial). Check the WebSocket path in a normal browser as well (judge checklist of `demo-mode` 20.5). Record peak memory utilisation, instance count (must be 1) and measured cold start; raise memory to `1Gi` if peak is above 70%. _Requirements: 9.4 to 9.6, 11.1 to 11.12_
  - [ ] 5.6 Write the deploy log row and the findings: digests, Revision, Service URL, results, measurements, deviations, newly found gaps. Give the Service URL to the user for the README (the README belongs to `project-scaffold`; the assistant does not edit it). Run the manual log scan for `AIza` (Requirement 14.5). _Requirements: 14.5, 15.6_
  - [ ] 5.7 First-deploy checkpoint: AT-18 (live-response scan), AT-22 (container behaviour) and AT-24 evidence recorded in `docs/kiro-evidence/`; list any failed check and its owner; decide go or fix; if the first deploy overflowed to Fri 20 Nov morning, take the checkpoint that day. _Requirements: 15.6_

### Wed 2 Dec: hardening, drills, final deploy

- [ ] 6. Hardening and final deploy
  - [ ] 6.1 Re-run tiers 1 and 2 on the freeze commit (feature freeze was end of Tue 1 Dec). Review the dependency list in `requirements.txt` for known vulnerable versions by hand and update through `uv` plus a regenerated `requirements.txt` if needed (G16). Re-measure size and local cold start. Confirm `INPUT_PATH` value to deploy (code default of the commit). _Requirements: 2.2, 8.9, 12.3_
  - [ ] 6.2 **[USER]** Rollback drill: list Revisions, move traffic to the previous Revision, run the smoke test with `--no-burst`, move traffic back with `--to-latest`; record the duration. _Requirements: 10.1, 10.2_
  - [ ] 6.3 **[USER]** Kill-switch drill: remove the `allUsers` invoker binding, confirm anonymous requests fail with `403`, restore the binding, confirm the smoke test passes again; record the duration. Review the revoke and rotation steps in the runbook with the user (do not rotate the real key unless the user decides). _Requirements: 10.3 to 10.5, 5.6, 5.7_
  - [ ] 6.4 **[USER]** Final deploy: build, inspect, push by digest, deploy with every `DEMO_*` and Gemini limit key explicit at its plan default, pinned secret version, `INPUT_PATH` as decided; `describe` assertions; run `smoke_test.py --full` including the burst against the deployed service (AT-19 deployed part, AT-24) as the deployed regression run after the `INPUT_PATH=fusion` switch, with the same expected results as at the first deploy. Do the manual cross-check: note the Gemini key's request count in the API metrics before and after the burst and confirm no increase attributable to the burst (G8). Record the deploy log. _Requirements: 4.2, 4.3, 8.5, 11.9, 11.10, 15.1, 15.7_
  - [ ] 6.5 **[USER]** Set `--min=1` for the judging window (confirm dates; restore `--min=0` after judging), run the cost check (billing report, budget, API usage), and confirm the budget alert recipients. _Requirements: 6.8, 6.12, 10.6, 10.7_
  - [ ] 6.6 **[USER]** Abuse spot checks on the deployed Service, each with no or minimal Gemini use: a session opening a third WebSocket is refused; the 21st session request from one address within an hour returns `429`; an oversize body returns `422` without a stack trace; a request with a wrong `Origin` returns `403`. Record results. _Requirements: 11.6, 12.1_
  - [ ] 6.7 Hardening checkpoint: AT-17, AT-18, AT-19 (deployed part), AT-22, AT-24 evidence recorded in `docs/kiro-evidence/` with the digest and Revision; list gaps still open. _Requirements: 15.6_

### Thu 3 Dec and Fri 4 Dec: polish and final smoke

- [ ] 7. Runbook polish
  - [ ] 7.1 Finalize `deploy/cloudrun.md`: troubleshooting from the real incidents of 19 Nov and 2 Dec, residual risks (Requirement 12.3), the platform-logs and privacy note (G11), log queries and metric list (Requirement 14), one-page kill-switch and key-revoke card, short judge instructions (what the Service does, simulated, nothing sent, limits), the open-items checklist closed or carried. Ensure the static tests still pass on the final text. _Requirements: 8.1, 12.3, 12.4, 14.5, 14.6_
  - [ ] 7.2 **[USER]** Decide: whether to add one sentence about platform request logs to `docs/privacy-and-egress-policy.md` (G11); the date to return `--min` to 0 or delete the Service after judging; the README demo link text. The assistant does not push anything to GitHub. _Requirements: 10.7, 12.4, 15.5_

- [ ] 8. Final smoke and go/no-go
  - [ ] 8.1 **[USER]** Fri 4 Dec morning IST (start by 08:00 IST so the 12:00 IST submission target keeps its buffer): `deploy.ps1 describe`, then `smoke_test.py` without `--full` and with `--no-burst` (judging-window rule, Requirement 11.12), the `AIza` log scan, the metrics check (instances = 1, memory, error rate), and the Service URL opened in a normal browser. If a check fails: roll back (task 6.2 steps) or fix and redeploy only if time allows; otherwise report the limitation to the user so the submission says so. _Requirements: 8.10, 11.12, 14.5, 14.6_
  - [ ] 8.2 Record the final deploy log row, the smoke report summary and any open gaps in `docs/kiro-evidence/`; confirm `min-instances`, budget alert and kill-switch card are ready for the judging window; hand the Service URL and the go/no-go result to the user for the submission. _Requirements: 15.6_
