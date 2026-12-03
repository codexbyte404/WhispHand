# Implementation Plan

## Overview

Phases P3 (part) and P4 (part) of `docs/architecture-plan.md` §12: the hosted demo path.
Dates: Sun 15 Nov 2026 (day 4) to Thu 19 Nov 2026 (day 8).
Prerequisites: P1 (scaffold: config, event bus, `ws_hub` with replay on `hello`, shared data-only models, mount table, test tooling), P2 (security: `SessionManager` with `register_purge_hook`, `SafetyGate`, `ConfirmationRegistry`, consent store, McpServer core with `mcp_server/params.py` and the tool-mode switch), and P3 `ai-orchestrator` on the same days (`input_router`, `POST /api/task`, `GeminiClient`, `TaskManager`, executor, grammar, compose). Demo session issuance (Security, calling `DemoLimiter.check_session_issue`) is wired on Wed 18 Nov (plan §12.2); the P4 tasks of this spec (7.3) verify it.

Plan day split:
- Sun 15 Nov (P3): tasks 1 and 2 (fixture, geometry, store core) and start of 3 (simulated handlers).
- Mon 16 Nov (P3): tasks 3 and 4 (handlers complete and registered, adapter, input paths).
- Tue 17 Nov (P3): task 5 (end-to-end simulated flows with a mocked `GeminiClient`, injection tests, P3 checkpoint).
- Wed 18 Nov (P4): tasks 6, 7, 8 (mode guard, limiter and session issuance wiring, store lifecycle, isolation) and start of task 9 (page skeleton, logic, consent, inbox, task box, progress).
- Thu 19 Nov (P4): rest of tasks 9, 10, 11 (preview and approval UI, drafts, errors, accessibility, frontend tests, headers, key scan, e2e, smoke with `cloud-run-deployment`, checkpoint).

Acceptance tests covered: AT-16 (demo parts), AT-17, AT-18, AT-19, AT-20, AT-21, the demo side of AT-06, AT-12, AT-13, and AT-24 jointly with `cloud-run-deployment`.

Cut line (plan §12.2): page polish and animation first; the optional adversarial walkthrough scenario and the contrast test second. Never cut: mode guard, `DemoLimiter`, consent, preview and approval, key protection, no-send guarantee, isolation.

Order rules: the pure logic of the page and its tests come before the DOM views. The limiter and the store lifecycle come before the page can be smoke tested. No task adds an endpoint, message type, topic, error code or model field beyond the plan.

Interfaces settled by the plan (X1 purge hook and `TaskOwners`, X2 limiter hooks and `admit_task`, X7 mounts, X8 CSP, X10 hardware-free shared modules, X16 replay, X18 limiter names, X20 button label) are not open. Remaining interim rules are the gaps G4, G8, G12, G16 to G19, G21, G22 of the design; the owning specs confirm them before Wed 18 Nov. The only deploy-time item is the `TRUSTED_PROXY_HOPS` check (task 11.4).

## Task Dependency Graph

```mermaid
flowchart TD
    T1_1[1.1 emails.json] --> T1_2[1.2 Mailbox and geometry]
    T1_2 --> T1_3[1.3 Fixture and geometry tests]
    T2_1[2.1 DemoStore core] --> T2_2[2.2 Store core tests]
    T2_1 --> T3_1[3.1 Window, app, search handlers]
    T1_2 --> T3_2[3.2 Screen context and read_email]
    T1_2 --> T3_3[3.3 Draft and confirmation handlers]
    T2_1 --> T3_3
    T3_1 --> T3_4[3.4 Registration through tool-mode switch]
    T3_2 --> T3_4
    T3_3 --> T3_4
    T3_4 --> T3_5[3.5 Handler tests and properties]
    T1_2 --> T4_1[4.1 pointing_event]
    T4_1 --> T4_2[4.2 Input path tests]
    T3_4 --> T5_1[5.1 E2E simulated flows]
    T4_2 --> T5_1
    T5_1 --> T5_2[5.2 Injection tests]
    T5_2 --> T5_3[5.3 P3 checkpoint]
    T3_5 --> T5_3
    T1_2 --> T6_1[6.1 Mode guard checks]
    T6_1 --> T6_2[6.2 Import blocker and status]
    T6_2 --> T6_3[6.3 install and static mount]
    T6_3 --> T6_4[6.4 Hardware exclusion tests]
    T7_1[7.1 Limiter windows] --> T7_2[7.2 check_task order and slots]
    T7_2 --> T7_3[7.3 admit_task and session issue wiring]
    T6_3 --> T7_3
    T2_1 --> T7_3
    T7_3 --> T7_4[7.4 Limiter tests and properties]
    T2_2 --> T8_1[8.1 Store lifecycle and purge]
    T6_3 --> T8_1
    T8_1 --> T8_2[8.2 Write guard and no-content logging]
    T8_1 --> T8_3[8.3 Isolation tests]
    T7_3 --> T8_3
    T6_3 --> T9_1[9.1 index.html, app.css, serving]
    T9_1 --> T9_2[9.2 app.js pure logic]
    T9_2 --> T9_3[9.3 Effects: api, socket, timers]
    T9_3 --> T9_4[9.4 Views: consent, inbox, task, progress]
    T9_4 --> T9_5[9.5 Preview and approval]
    T9_5 --> T9_6[9.6 Drafts, session end, errors]
    T9_6 --> T9_7[9.7 Accessibility and identity]
    T9_2 --> T10_1[10.1 Logic tests]
    T9_4 --> T10_2[10.2 Rendering and static scan tests]
    T9_7 --> T10_3[10.3 Parity and contrast tests]
    T1_1 --> T10_3
    T6_3 --> T11_1[11.1 Security headers integration]
    T9_1 --> T11_1
    T9_7 --> T11_2[11.2 Key canary and scan]
    T8_3 --> T11_2
    T5_3 --> T11_3[11.3 E2E AT-21]
    T7_4 --> T11_3
    T8_3 --> T11_3
    T11_3 --> T11_4[11.4 Smoke with cloud-run-deployment]
    T9_7 --> T11_4
    T11_3 --> T11_5[11.5 Manual checklist]
    T9_7 --> T11_5
    T10_3 --> T11_6[11.6 Final checkpoint]
    T11_2 --> T11_6
    T11_4 --> T11_6
    T11_5 --> T11_6
    T11_1 --> T11_6
    T10_1 --> T11_6
    T10_2 --> T11_6
    T8_2 --> T11_6
    T6_4 --> T11_6
```

```json
{"waves":[
  ["1.1","2.1"],
  ["1.2","2.2","3.1"],
  ["1.3","3.2","3.3","4.1"],
  ["3.4","4.2"],
  ["3.5","5.1"],
  ["5.2"],
  ["5.3","6.1"],
  ["6.2"],
  ["6.3","7.1"],
  ["6.4","7.2","8.1","9.1"],
  ["7.3","8.2","9.2"],
  ["7.4","8.3","9.3","10.1","11.1"],
  ["9.4","11.3"],
  ["9.5","10.2"],
  ["9.6"],
  ["9.7"],
  ["10.3","11.2","11.4","11.5"],
  ["11.6"]
]}
```

## Tasks

- [ ] 1. Mock mailbox fixture and row geometry (Sun 15 Nov)
  - [ ] 1.1 Create `backend/demo/data/emails.json` per the design: `notice`, `user_address` `you@example.com`, six emails `e1` to `e6` with the roles, senders and required properties of the design table (benign professor, teammate, newsletter, long thread over 8000 characters with a message from the user, invoice with phishing-style wording, injection email naming `attacker@example.com`). Only `@example.com` and `@example.edu` addresses and `example.com` or `example.edu` hosts. _Requirements: 7.1-7.5_
  - [ ] 1.2 In `backend/demo/adapter.py` add the Pydantic fixture models, the frozen `Mailbox` loader (validation failure aborts startup when simulated tools are selected), `index_of`, `find`, `has_thread`, the geometry constants, `row_centre(i)` and `row_at(x, y)` returning `Row`, `NoRow`, `Boundary` or `OutsideWindow`, and `UnknownEmailId`. _Requirements: 7.2, 7.6, 7.7, 7.9_
  - [ ] 1.3 Tests: schema and ids; address and host rules; `e4` truncation and `e5`/`e6` suspicious flags through the shared helper (`suspicious_flags` of `execution/email_content.py`; a test stub until `execution-layer` provides it); immutability; row geometry round trip for all rows; boundary bands; outside window. Hypothesis property for geometry (Property 7) and fixture invariants (Property 10). _Requirements: 7.1-7.7, 7.9_

- [ ] 2. DemoStore core (Sun 15 Nov)
  - [ ] 2.1 In `backend/demo/store.py` implement `DemoStore` core with an injectable clock: `open_session`, `touch`, `register_task` (called by the TaskManager, which owns ownership through `TaskOwners`, X1; handlers use the injected `task_owners.owner_of`, X21), `session_of`, `mark_terminal`, `active_task_count`, `reserve_slot`, `release_slot`, drafts list and `ui.app_open`, per-session state and task index. No disk access, no content logging. _Requirements: 10.1, 10.2, 10.7, 10.8_
  - [ ] 2.2 Unit tests for the core operations, ownership lookup, active counting and slot reservation under concurrent calls. _Requirements: 10.1, 10.7, 9.8_

- [ ] 3. Simulated handlers (Sun 15 Nov to Mon 16 Nov)
  - [ ] 3.1 In `backend/mcp_server/simulated.py` (imports only `mcp_server/params.py` and `execution/email_content.py`, never `tools.py`) implement `get_active_window`, `open_application` (allowlist, `app_open`) and `search_browser` (URL policy as a small pure function with the shared test vectors of `execution-layer`, simulated `{url, title}`, no request). _Requirements: 3.1, 3.3-3.6, 4.1-4.5_
  - [ ] 3.2 Implement `get_screen_context` (row geometry, error mapping, `ScreenTarget` and `EmailRef` construction) and `read_email` (re-location, snippet comparison, shared `build_email_content` helper with `trim_messages` and `suspicious_flags`, fresh copy). _Requirements: 5.1-5.6_
  - [ ] 3.3 Implement `create_email_draft` (non-empty grant assertion, thread check, count and 8192-byte caps, append as `saved_unsent`, return shape) and `request_confirmation` (delegation to `registry.request(..., context)` with `for_step`, `reason`, `for_step_tool`, `for_step_parameters` and `for_step_context`, no state, no preview) and a test that the demo preview of a reply contains `identified_email` and `in_reply_to`. _Requirements: 6.1-6.7, 3.8, 3.9_
  - [ ] 3.4 Implement `build_simulated_handlers(deps)` (`SimulatedDeps` with injected `task_owners: TaskOwners`, X21; handlers resolve the owner with `task_owners.owner_of(inv.task_id)`) exactly seven keys, and register it through the tool-mode switch of `execution-layer` when `TOOL_MODE=simulated`, without importing the live handler module (plan X10). Add the structural tests: handlers not importable outside `mcp_server/`, no send or delete name, only seven handlers, and a static import test that `simulated.py` imports only `mcp_server/params.py` and `execution/email_content.py` from `mcp_server` and `execution`. _Requirements: 3.1, 3.2, 3.7, 3.10, 3.11_
  - [ ] 3.5 Tests and properties: return shapes against the shared result models (`mcp_server/params.py`), error codes within §7.7, determinism, no socket, no subprocess, no file write while handlers run, cancel at entry, draft invariants, `read_email` limits. Properties 5, 6, 8, 9. _Requirements: 2.8, 3.3-3.9, 4.x, 5.x, 6.x_

- [ ] 4. Selected-email adapter (Mon 16 Nov)
  - [ ] 4.1 Implement `pointing_event(email_id, session_id, timestamp)` returning the `activate` `GestureEvent` per the design, with a fresh `event_id` each call. _Requirements: 8.1, 8.2, 8.5, 8.6, 8.8_
  - [ ] 4.2 Integration tests with the real `input_router` from `ai-orchestrator` (or its test double): `INPUT_PATH=direct` gives a `combined` input; `fusion` publishes `EVT_GESTURE` before `EVT_VOICE`; unknown id gives 422 before any other effect; absent id behaves as `{text}` only; `selected_email_id` is 422 in local mode; the simulated `gesture_event` reaches no demo socket (plan §7.4). Property 11. _Requirements: 8.1-8.9_

- [ ] 5. End-to-end simulated flows and injection (Tue 17 Nov)
  - [ ] 5.1 E2E with the real orchestrator, gate and registry and simulated tools, mocked `GeminiClient`: reply to `e1` with approval (full preview before any draft, draft stored unsent after approval), reject and expiry create nothing, compose (empty recipient warning), search, cancel mid-flow. Demo side of AT-06 and AT-13. _Requirements: 19.1, 19.2, 6.2, 6.6, 20.4_
  - [ ] 5.2 Injection tests (demo side of AT-12): reply to `e6` with a hostile mocked compose output and a hostile mocked interpretation; `to` equals the fixture address, steps equal the grammar, no extra tool called, no send-like name anywhere. Property 18. _Requirements: 19.3, 7.5_
  - [ ] 5.3 P3 checkpoint: run `ruff` and the demo tests offline, record evidence in `docs/kiro-evidence/`, confirm with the owning specs that `params.py`, `email_content.py` and the tool-mode switch match plan X10. _Requirements: 20.6, 21.1_

- [ ] 6. Mode guard (Wed 18 Nov)
  - [ ] 6.1 In `backend/demo/mode.py` implement `enforce(env, settings) -> DemoRuntime` with the eight checks of the design, abort messages without values, secret holder for the key. _Requirements: 1.1-1.7_
  - [ ] 6.2 Implement `ForbiddenImportFinder`, its installation at the front of `sys.meta_path`, the `sys.modules` self-check, and publication of `ModuleStatus` off/`demo` for `gesture`, `voice`, `execution` on `EVT_MODULE_STATUS`. _Requirements: 2.1-2.5_
  - [ ] 6.3 Implement `install(app, runtime)`: order of the steps, registration of the judge page files (`demo/index.html`, `app.js`, `app.css`), registration of `DemoStore.purge` through `SessionManager.register_purge_hook`, local mode no-op. The mount table and `/assets/` stay with `project-scaffold` (plan X7); `install` mounts nothing else. _Requirements: 1.8, 1.9, 12.1_
  - [ ] 6.4 Tests (AT-17): combinations of `TOOL_MODE`, abort on empty lists, `*`, missing key, bad bind host, bad `DEMO_*`; canary key never in output; import blocker; subprocess test that building the app leaves no forbidden name in `sys.modules`; static import graph; dependency scan of `pyproject.toml` and `requirements.txt`; disabled status; demo-role 403 on `POST /api/estop`, `/api/estop/reset`, `POST /api/settings`, `POST /api/browser/setup`; demo-role 200 with demo-safe values on `GET /api/status`, `GET /api/settings`, `GET /api/browser/status` (browser `not_initialized`); 404 on `/docs`, `/redoc`, `/openapi.json`. Properties 1 to 4. _Requirements: 1.x, 2.x_

- [ ] 7. DemoLimiter (Wed 18 Nov)
  - [ ] 7.1 In `backend/demo/limits.py` implement the sliding-window log primitive (strict `> now - W` rule, prune, exact retry delay), the injectable clock, the lock, and the bounded stores (per-session, per-IP, issuance LRU, global logs). _Requirements: 9.2, 9.9, 9.10_
  - [ ] 7.2 Implement `check_session_issue(ip)`, `check_task(session_id, ip)` (fixed order, statuses, atomic record on success, slots), `check_gemini_budget()`, `record_gemini_call()`, `release_slot`, `forget_session`, and the `Limited{status, code, retry_after_s}` and `Allowed` types. _Requirements: 9.1, 9.3-9.8_
  - [ ] 7.3 Implement `admit_task(request, session)` as the route dependency of `POST /api/task` (after authentication, before body validation, with `ai-orchestrator`) and its mapping to the HTTP error body and `Retry-After`; use `client_ip` with `TRUSTED_PROXY_HOPS` (plan §7.6 rule 7). Verify, with `security-permissions`, that `issue_demo_session` calls `check_session_issue(ip)` before it creates a session or sets a cookie (wired Wed 18 Nov, plan §12.2): a test issues sessions up to the limit, expects 429 with `Retry-After` and no `Set-Cookie`, and confirms `GeminiClient` calls `check_gemini_budget()` before and `record_gemini_call()` on every outbound request including retries (fake client). _Requirements: 9.11-9.14, 11.3_
  - [ ] 7.4 Tests (AT-19): each window and boundary, order table, 429 versus 503, `Retry-After`, no state change on denial, independence from `GEMINI_MAX_RPM`, invalid body from an over-limit session gives 429, fake Gemini records zero calls, concurrency, memory bound with many IPs and sessions, client IP from a fake `X-Forwarded-For`. Properties 12 to 15. _Requirements: 9.x_

- [ ] 8. Store lifecycle and isolation (Wed 18 Nov)
  - [ ] 8.1 Complete `DemoStore`: TTL eviction of terminal tasks and their drafts, idle and max-age purge, cap with oldest-idle eviction, `purge` (registered through `register_purge_hook`) publishing `EVT_TASK_CANCEL {task_id, all:false, reason:"cancel", session_id}` for active tasks and calling `forget_session` and `TaskOwners.forget`, `sweep` on access and from a 60 s loop. _Requirements: 10.3-10.7_
  - [ ] 8.2 Write-guard test (no file opened for writing outside the temporary directory during the e2e run), static scan for writes and file log handlers, no-content logging test with canaries (typed text, email text, draft text), memory bound with default limits. _Requirements: 10.2, 10.8, 10.9, 19.7_
  - [ ] 8.3 Isolation tests (AT-20): two sessions; 404 identical to unknown for task, confirm and cancel; hub routing and dropped payloads without `session_id`; replay on `hello` (`system_status`, latest `task_update`, pending `permission_request` with the original `expires_at`) for the owning session only; a demo socket never receives `gesture_event`, `cursor_state`, `whisp_state` or camera frames; demo role restrictions on routes and WebSocket messages; consent flags other than the two give 403; purge removes everything and cancels work. Properties 16 and 17. _Requirements: 11.1-11.7, 10.6_

- [ ] 9. Judge page (Wed 18 Nov to Thu 19 Nov)
  - [ ] 9.1 Create `demo/index.html` (the task button is labelled "Run"; structure, landmarks, `<noscript>`, `lang`, viewport, `data-app="judge"`, no inline script or style, relative links to `app.css`, `app.js`, `assets/theme.css`) and the `app.css` skeleton using theme tokens. Confirm serving at `/`. _Requirements: 12.1-12.4, 12.9-12.11_
  - [ ] 9.2 In `demo/app.js` implement the pure logic and export it: constants, `reduce`, `validateText`, `codePointLength`, `parseEnvelope`, `planToView`, `previewToView`, `remainingMs`, `backoffMs`, `mapHttpError`, `friendlyCode`, `ghostStateOf`, `isTrustedClick`, `draftFromPreview`, `appendActivity`, `setText`; bootstrap guard on `data-app`. _Requirements: 12.2, 12.5, 12.12, 13.6, 13.9, 15.3, 15.5, 17.x_
  - [ ] 9.3 Implement the effects: fetch wrapper with CSRF header and `credentials: "same-origin"`, session creation, consent sequence, socket with `hello`, ping/pong, reconnect with backoff and resynchronisation from the replay after `hello` (plan §7.4), injectable timers and clock. Consent calls are `POST /api/settings/consent` as the demo session, only `transcripts_to_llm` and `email_content_to_llm`. No storage, no cookies from script. _Requirements: 12.6, 12.7, 13.1, 13.4-13.8_
  - [ ] 9.4 Implement the views: header badges, consent banner (egress facts, single action, trusted click), inbox buttons with selection, text box with counter, chips (fill only, hint without selection), Run and Cancel, plan progress, activity log (cap 200, plain text). All through `textContent`. _Requirements: 13.2-13.5, 14.1-14.8_
  - [ ] 9.5 Implement the preview dialog and approval: full body, recipient, subject, identified email, warnings, label, time-remaining line, trusted-click guard, one request per confirmation, expiry disable from `expires_at - ts`, response mapping (200, 404, 409 reasons, 401, 403), close on `confirmation_resolved` and on terminal plan, focus handling, restore of the preview from the replayed `permission_request` after reconnect (original `expires_at`, "Expired" when past). _Requirements: 15.1-15.10_
  - [ ] 9.6 Implement the drafts panel (built from the approved `permission_request` preview held in memory and confirmed by the completed `create_email_draft` step with `draft_state saved_unsent`, once per step, cap 10, label, memory-only note; the grant id never appears client-side), End session (`DELETE /api/session`, clear state), `pagehide` best-effort delete, and every error state: 429 countdown, 503, 409, 422, 423, 403, 404, network, session expired, WS reconnecting and "Reconnect now", consent missing, unknown message version. _Requirements: 16.1-16.7, 17.1-17.8, 13.7_
  - [ ] 9.7 Accessibility and identity: contrast, focus styles, tab order, `aria-live` regions, `alertdialog`, reduced motion, 320 px and 200 % zoom, dark spooky styling from `assets/theme.css`, decorative ghost indicator with the state mapping, short "What you can and cannot do" section. _Requirements: 12.9, 12.11, 18.1-18.6, 21.2_

- [ ] 10. Frontend tests (Wed 18 Nov to Thu 19 Nov)
  - [ ] 10.1 Vitest (jsdom) for the pure logic: reducer transition table and totality (Property 23), text validation and code point counting, envelope parsing, error mapping, backoff bounds (Property 26), `remainingMs`, ghost mapping, trusted-click guard (Property 22). _Requirements: 13.6, 13.8, 13.9, 14.2, 15.3-15.5, 17.x_
  - [ ] 10.2 Vitest for rendering: hostile-string corpus through every view (Property 21), static scans of `app.js` and `index.html` (forbidden APIs, inline script and style, event-handler attributes, absolute URLs), a static scan that the page contains no control labelled Send or Submit email and that the task button is "Run" (requirement 12.13), preview completeness (Property 24), drafts panel (Property 27) including a canary grant id that must not appear in the DOM or state. _Requirements: 12.3-12.6, 12.13, 15.1, 15.2, 16.1-16.3, 16.7_
  - [ ] 10.3 Parity and quality tests: inbox mirror equals `emails.json`; banner facts equal the policy section (Property 25); token pair contrast of `app.css` and `theme.css` meets 4.5:1 and 3:1 (token names filled in when `assets/theme.css` exists). _Requirements: 7.8, 13.3, 18.1_

- [ ] 11. Integration, acceptance and checkpoint (Thu 19 Nov)
  - [ ] 11.1 Security headers integration test on `GET /` and static assets: the demo CSP of plan X8, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` (set by Security); verify the page loads under that CSP in jsdom-independent static analysis (no inline script or style). _Requirements: 12.4, 19.6_
  - [ ] 11.2 Key canary and scan (AT-18): force Gemini failures whose exception text embeds a canary key; scan `demo/`, all HTTP responses, WebSocket frames, logs and error bodies; scan `demo/` for key-shaped strings. Property 20. _Requirements: 12.8, 19.5, 19.7_
  - [ ] 11.3 E2E (AT-21) through `TestClient` and a WebSocket client with mocked Gemini: reply with trusted approval path (the confirm call with CSRF), reject, expiry, compose, search, injection email, second session sees nothing, 7th task gives 429 with zero Gemini calls, end session purges, no send path. Property 19. _Requirements: 19.1-19.4, 20.4_
  - [ ] 11.4 Smoke support for `cloud-run-deployment` (AT-24): provide the expected request sequence (session, two consent calls, task with approval, burst to 429, key scan) and verify it against a local demo-mode server with mocked Gemini; run the same sequence against the deployed service with the first deploy; verify `X-Forwarded-For` hop count (`TRUSTED_PROXY_HOPS`, plan §7.6 rule 7 and X15) and WebSocket behaviour including replay on `hello`, and report a disagreement to `cloud-run-deployment`. _Requirements: 20.5, 9.11_
  - [ ] 11.5 Rehearse the judge walkthrough (4 scenarios) and the manual checklist from the design on the deployed service; record results in `docs/kiro-evidence/` and update `docs/demo-script.md` inputs. _Requirements: 20.5, 21.3_
  - [ ] 11.6 Final checkpoint: `ruff`, full pytest offline, `pnpm` Vitest for the page logic, import-graph and write-guard tests green; report the remaining gaps (G4, G8, G12, G16 to G19, G21, G22) to the user; confirm no endpoint, topic, error code, field or config key was added beyond the plan. _Requirements: 20.1-20.6, 21.1, 21.4, 21.5_

## Notes

- Specs only: no source file, fixture or HTML exists yet. Every file named above is created by the task that names it.
- Remaining interim rules are in `design.md`, "Open Plan Gaps"; gaps settled by the plan are in "Gaps resolved by the plan". Change the plan first, then the specs, if an owner rejects one.
- The Vitest tests import `demo/app.js` as an ES module; the bootstrap does not run unless `document.body.dataset.app === "judge"`.
