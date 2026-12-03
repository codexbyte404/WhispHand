# Requirements Document

## Introduction

This spec covers the hosted demo path of WhispHand: the mode guard, the seven simulated MCP tool handlers, the synthetic mock mailbox, the selected-email adapter, the `DemoLimiter`, the per-session in-memory store, the demo-side integration with anonymous sessions and routing, and the judge page (`demo/index.html`, `demo/app.js`, `demo/app.css`). It implements `docs/architecture-plan.md` (v2.1) §2.4, §3.11, §4, §7.2 to §7.11, §8.5 to §8.7, §9.6, §11.3 and §12, and `docs/privacy-and-egress-policy.md`. The plan is authoritative. This spec references plan sections for models and contracts and restates only the subset it needs.

Phases and dates (plan §12.2): P3 part, Sun 15 Nov to Tue 17 Nov 2026 (mock mailbox fixtures, simulated handlers, adapter, end-to-end flows with a mocked `GeminiClient`, run alongside `ai-orchestrator`); P4 part, Wed 18 Nov to Thu 19 Nov 2026 (mode guard, `DemoLimiter`, per-session store and routing hooks, judge page, preview and approval UI, drafts panel, security headers integration, smoke test with `cloud-run-deployment`). Anonymous demo session issuance (owned by `security-permissions`) is wired to the limiter on Wed 18 Nov: Security's `issue_demo_session` calls `DemoLimiter.check_session_issue`, and the P4 tasks of this spec verify that wiring. Prerequisites: P1 (scaffold), P2 (security: sessions, gate, registry, consent store, McpServer core with the tool-mode switch), P3 orchestrator on the same days.

Acceptance tests covered (plan §11.3): AT-16 (demo parts), AT-17, AT-18, AT-19, AT-20, AT-21, the demo side of AT-06, AT-12 and AT-13, and AT-24 jointly with `cloud-run-deployment`.

This spec owns: `backend/demo/{mode.py, limits.py, store.py, adapter.py, data/emails.json}`, `backend/mcp_server/simulated.py`, `demo/{index.html, app.js, app.css}`, and the demo-only checks. It does not own: sessions, roles and CSP middleware (`security-permissions`); `POST /api/task` and `input_router` (`ai-orchestrator`); the Dockerfile and deploy scripts (`cloud-run-deployment`); `assets/` (`frontend-experience` and `project-scaffold` supply the ghost art and `theme.css`; the judge page uses them).

Independence rule: the demo is complete without P5 to P8. It never depends on voice, gesture, fusion, live execution or the dashboard.

Where the plan is silent, this spec states an interim rule and lists it as a gap (Gn) in the design document. Interim rules are marked "(interim, Gn)". Gaps settled by plan §7.12 (X1 to X23) and §7.3 to §7.6 are removed and replaced by plan references; their numbers are not reused.

## Glossary

- **Judge page**: the plain HTML/CSS/JS page served at `/` in demo mode.
- **Mock mailbox**: the six synthetic emails in `backend/demo/data/emails.json`. It contains no real data.
- **Mailbox**: the read-only in-memory view of the mock mailbox loaded once at startup.
- **Row geometry**: the deterministic mapping between a mailbox row index and a synthetic screen position, defined in the design.
- **Simulated pointing event**: a `GestureEvent` of type `activate` created by the adapter for a selected mock email.
- **Simulated handler**: one of the seven tool handlers in `backend/mcp_server/simulated.py`.
- **Mode guard**: the startup checks and import blocker in `backend/demo/mode.py`.
- **Disabled module**: a module that is never imported or started in demo mode and reports `ModuleStatus` `off` with detail `demo`.
- **DemoLimiter**: the rate limiter and quota counter in `backend/demo/limits.py`, independent of `llm/rate_limiter`.
- **Admission**: the successful result of `DemoLimiter.check_task`. A denied check records nothing.
- **Limited**: the denied result of a limiter check. It carries an HTTP status class (429 `rate_limited` or 503 `unavailable`) and a retry delay when one is defined.
- **DemoStore**: the per-session in-memory store in `backend/demo/store.py`.
- **Purge hook**: the callable that the `SessionManager` invokes when a demo session ends, expires or is evicted (registered through `SessionManager.register_purge_hook(fn(session_id))`, plan §7.12 X1).
- **Trusted click**: a click event whose `isTrusted` is true, produced by a real user action (pointer or keyboard activation of a button).
- **Egress facts**: the statements of `docs/privacy-and-egress-policy.md` ("Hosted demo mode") that the consent banner must show.
- **UI state machine**: the pure reducer in `demo/app.js` that maps events to page state.
- **Canary**: a unique test string used to prove that a secret or a typed text does not appear in an output.

## Requirements

### Requirement 1: Mode guard at startup

**User Story:** As the operator, I want the demo service to refuse to start in an unsafe configuration, so that a public deployment can never run live tools or an open configuration.

#### Acceptance Criteria

1.1 WHEN `WHISPHAND_MODE=demo`, THE mode guard SHALL run before any module initialisation, router mounting or Gemini preflight, and SHALL either pass all checks or abort startup with a non-zero exit status and a message that names the failed check and never contains a configuration value.
1.2 WHEN `TOOL_MODE` is unset, THE mode guard SHALL resolve it to `simulated`. WHEN it is `simulated`, THE mode guard SHALL accept it. WHEN it is `live` or any other value, THE mode guard SHALL abort startup (plan §7.11), including after P8.
1.3 THE mode guard SHALL parse `ALLOWED_HOSTS` and `ALLOWED_ORIGINS` as comma-separated lists (entries trimmed, empty entries dropped) and SHALL abort when either list is empty or contains the entry `*` (plan §7.11 requires explicit lists).
1.4 THE mode guard SHALL abort when `GEMINI_API_KEY` is unset or empty. THE message SHALL state only that the variable is missing. THE key SHALL be held as a secret value type, SHALL never be printed, logged, serialised, placed in an exception message or exposed through any settings dump.
1.5 THE mode guard SHALL accept `BIND_HOST` values `0.0.0.0` and `127.0.0.1` in demo mode and SHALL abort on any other value. `0.0.0.0` SHALL be accepted only when `WHISPHAND_MODE=demo`; the local-mode refusal belongs to `project-scaffold`.
1.6 THE mode guard SHALL verify that every `DEMO_*` limit of plan §7.11 that is set is a positive integer, and SHALL abort naming the key (not the value) otherwise. Unset keys SHALL use the plan defaults.
1.7 WHEN all checks pass, THE mode guard SHALL expose an immutable `DemoRuntime` value holding the resolved limits, the resolved tool mode (`simulated`) and the parsed host and origin lists, and no secret.
1.8 WHEN `WHISPHAND_MODE=local`, THE mode guard SHALL do nothing, and no demo-only module (`limits.py`, the judge page routes) SHALL be mounted. The simulated handlers SHALL remain usable in local mode when `TOOL_MODE=simulated` (plan §2.4).
1.9 THE mode guard SHALL provide one `install(app, runtime)` entry that the scaffold calls in demo mode and that registers the judge page files (`demo/index.html` at `/`, `demo/app.js`, `demo/app.css`) and the purge hook (`SessionManager.register_purge_hook`) and installs the import blocker. `project-scaffold` owns the mount table and the `/assets/` mount; `install` mounts nothing else (plan §7.12 X7).

### Requirement 2: Hardware exclusion and disabled-module status

**User Story:** As the operator, I want proof that no camera, microphone, desktop or browser automation code can run in the public service, so that the demo has no hardware attack surface.

#### Acceptance Criteria

2.1 THE forbidden set SHALL be: the packages `cv2`, `mediapipe`, `pyautogui`, `pywinauto`, `playwright`, `PIL`; the backend modules `vision.*`, `execution.*` except `execution.email_content`, `core.dpi`; and the hardware parts of `voice/` (interim: none of `voice/` is hardware, only `voice.command_schema` is imported in demo mode, and `voice_gateway` is not started, G16).
2.2 WHEN the guard passes, THE mode guard SHALL install a `sys.meta_path` finder, ahead of any import of application modules, that raises `ImportError` for every name in the forbidden set with a message that says the module is disabled in demo mode.
2.3 THE mode guard SHALL list the disabled modules and publish, on `EVT_MODULE_STATUS`, `ModuleStatus(state="off", detail="demo", since=<startup time>)` for `gesture` (vision, camera), `voice` (microphone, speech) and `execution` (desktop, browser). THE `fusion`, `orchestrator`, `security` and `llm` modules SHALL NOT be disabled.
2.4 WHILE in demo mode, THE `browser` field of `GET /api/status` and the body of `GET /api/browser/status` SHALL report `BrowserStatus.state="not_initialized"`, supplied by the mode guard (plan §7.3). THE `consent` field SHALL hold that session's own consent only.
2.5 WHEN startup completes, THE process SHALL have none of the forbidden names in `sys.modules`. A startup self-check SHALL verify this and abort otherwise.
2.6 AN import-graph test SHALL statically walk the imports reachable from the backend entry point with demo-mode conditionals resolved, and SHALL fail when any forbidden name is reachable.
2.7 A dependency test SHALL fail when `[project].dependencies` of `pyproject.toml` or the committed `requirements.txt` contains any hardware package of the `local` extra (AT-17, with `cloud-run-deployment` image inspection).
2.8 THE simulated handlers SHALL open no socket, start no subprocess and import none of `socket`, `subprocess`, `urllib`, `http.client`, `requests`, `httpx`, `asyncio.subprocess` (static scan), and a runtime test SHALL patch socket creation to fail while all seven handlers run.
2.9 WHILE in demo mode, THE mutating and privileged routes `POST /api/estop`, `POST /api/estop/reset`, `POST /api/settings` and `POST /api/browser/setup` SHALL return 403 `forbidden` to a `demo` session, and `/ws/camera` SHALL be unreachable for it. `GET /api/status`, `GET /api/settings` and `GET /api/browser/status` SHALL be readable by a `demo` session and SHALL return demo-safe values (browser `not_initialized`, settings read-only defaults, that session's own consent) (plan §7.3). Owned by `security-permissions`; this spec adds a test per route, including the three readable GETs.
2.10 WHILE in demo mode, THE routes `/docs`, `/redoc` and `/openapi.json` SHALL return 404. `project-scaffold` disables them (plan §7.12 X7); this spec adds a test for each of the three.

### Requirement 3: Simulated handlers, common rules

**User Story:** As a judge, I want the simulated tools to behave like the live ones, so that what I see is the real planning, preview and approval flow.

#### Acceptance Criteria

3.1 THE module `backend/mcp_server/simulated.py` SHALL provide exactly seven handlers named `get_active_window`, `get_screen_context`, `open_application`, `search_browser`, `read_email`, `create_email_draft`, `request_confirmation`, and no others. THERE SHALL be no send, delete or forward handler in any form.
3.2 `build_simulated_handlers(deps)` SHALL return exactly seven handlers and SHALL be registered by the tool-mode switch of `execution-layer` (built in P2) when `TOOL_MODE=simulated` (plan §7.12 X10). THE live handler module SHALL NOT be imported while `TOOL_MODE=simulated`.
3.3 THE handlers SHALL validate parameters with the same parameter models as the live handlers. Invalid parameters SHALL return `ToolResult{ok=false, error.code="tool_exception", message="invalid_parameters", retryable=false}` and no side effect (plan §7.7).
3.4 EVERY handler SHALL return `ToolResult{ok, data, error}` with `data` keys and types identical to plan §7.5 for the same tool, and `error.code` from the closed set of plan §7.7 only. Simulated handlers SHALL use `retryable=false` for every error.
3.5 THE handlers SHALL be deterministic: the same parameters and the same store state SHALL give the same result. They SHALL use no randomness and no wall-clock value in any returned `data`.
3.6 THE handlers SHALL perform no network call, no subprocess, no filesystem write and no environment read at call time, and SHALL NOT log parameters, email text or draft text.
3.7 THE handlers SHALL NOT call `SafetyGate` and SHALL NOT be importable outside `backend/mcp_server/` (structural test shared with `execution-layer`).
3.8 THE handlers SHALL find the owning session through `DemoStore` from `ToolInvocation.task_id`. WHEN the task is unknown, THE handler SHALL return `tool_exception` with a safe message and no data.
3.9 WHEN the task's `CancellationToken` is already cancelled at entry, THE handler SHALL return `cancelled` without a side effect.
3.10 THE shared pure helpers `build_email_content`, `suspicious_flags` and `trim_messages` of `execution/email_content.py` SHALL be the only code shared with the live handlers, and SHALL import no hardware library (plan §3.6, §7.12 X10).
3.11 `simulated.py` SHALL import, from the `mcp_server` and `execution` packages, only `mcp_server/params.py` (parameter models and the `ToolResult` helper) and `execution/email_content.py`. It SHALL NOT import `mcp_server/tools.py` or any other `execution/` module (plan §7.12 X10, §7.8 rule 10). A static import test SHALL enforce this, and the import-graph test of 2.6 SHALL cover it.

### Requirement 4: Simulated handlers for window, application and search

**User Story:** As a judge, I want opening an app and searching to work in the simulation without any real browser, so that the demo is safe.

#### Acceptance Criteria

4.1 `get_active_window` SHALL return the fixed value `{title: "Inbox (simulated)", process_name: "demo", bounds: (0, 0, 800, 720)}` for every call and every session.
4.2 `open_application` SHALL accept only `gmail` and `chrome`. FOR a valid name, it SHALL set the session's mock UI state `app_open` to that name and return `{opened: true, window_title}` with `window_title` `"Gmail (simulated)"` or `"Chrome (simulated)"`. FOR any other name it SHALL return the invalid-parameters error with no side effect.
4.3 `search_browser` SHALL apply the URL policy of `execution-layer` (trim, allow only `http` and `https` schemes, reject `file:`, `javascript:`, `chrome:`, `data:`, `about:`, `blob:`, `vbscript:` in any letter case and after leading whitespace, prefix `https://` to host-like input, otherwise build the search URL from `SEARCH_URL_TEMPLATE` with the URL-encoded query). A rejected input SHALL return the invalid-parameters error.
4.4 `search_browser` SHALL make no request and SHALL return `{url, title}` with `url` the policy result and `title` equal to `"Search results (simulated)"` for search text and `"Page (simulated)"` for a URL (plan §7.5 requires a simulated `{url, title}` without fixing the titles). THE URL policy SHALL be a small pure function in `simulated.py` (the module may not import `tools.py`), checked against the shared test-vector table of `execution-layer`.
4.5 THE two handlers SHALL NOT change any state other than `app_open`.

### Requirement 5: Simulated handlers for screen context and read_email

**User Story:** As a judge, I want "pointing" at a mock email to resolve to that email, so that "reply to this" works without a camera.

#### Acceptance Criteria

5.1 `get_screen_context(x, y, source_event_id?, captured_at?)` SHALL map `(x, y)` with the row geometry of the design: a point inside the list area and at least 6 px from a row boundary SHALL resolve to the fixture email of that row; a point within 6 px of a row boundary SHALL return `ambiguous_target`; a point inside the window but outside every row SHALL return `target_resolution_failed`; a point outside the window SHALL return `unsupported_target`.
5.2 THE resolved `ScreenTarget` SHALL have `app="demo"`, `target_kind="email_row"`, `element_role="row"`, `element_text` equal to sender and subject trimmed to 200 characters, `bounds` equal to the row rectangle, `method="dom"`, `confidence=1.0`, `ambiguous=false`, `untrusted=true`, and an `EmailRef` with `list_view="inbox"`, `row_index`, `thread_id`, `sender_text`, `subject_text`.
5.3 `get_screen_context` SHALL NOT use `captured_at` to decide staleness (the simulated inbox does not scroll); the difference from live behaviour SHALL be listed in the design.
5.4 `read_email(email_ref)` SHALL re-locate the fixture email from `row_index` and `thread_id`, and SHALL compare `sender_text` and `subject_text` (case-insensitive, whitespace-normalised, containment) with the fixture. A mismatch SHALL return `stale_target`. `list_view="other"` SHALL return `unsupported_target`. An unknown row or thread SHALL return `email_inaccessible`.
5.5 `read_email` SHALL return the fixture `EmailContent` built by `build_email_content`, using `trim_messages` and `suspicious_flags` from `execution/email_content.py`: the last 3 messages, at most 8000 characters in total (oldest text dropped first, `flags.truncated=true`), plain text, `flags.suspicious` set by the shared heuristics, `from_address` and `user_address` taken from the fixture header fields and never from message text.
5.6 `read_email` SHALL write nothing and SHALL return a fresh copy so that a caller cannot mutate the mailbox.

### Requirement 6: Simulated handlers for draft and confirmation

**User Story:** As a judge, I want an approved reply to appear as an unsent mock draft, and never as a sent email.

#### Acceptance Criteria

6.1 `create_email_draft` SHALL assert that `approval_grant_id` is a non-empty string and SHALL return `denied_grant_invalid` with no side effect otherwise (defence in depth; the gate verifies the grant and the `action_hash`).
6.2 `create_email_draft` SHALL append `{to, subject, body, thread_id}` with state `saved_unsent` to the owning session's mock draft list, and SHALL return `{draft_state: "saved_unsent", thread_id}`, with `thread_id` equal to `reply_to_thread_id` for a reply and `null` for a new message.
6.3 FOR a reply, `reply_to_thread_id` SHALL name a fixture thread; an unknown thread SHALL return `email_inaccessible` with no side effect.
6.4 THE draft list SHALL hold at most `DEMO_MAX_DRAFTS_PER_SESSION` entries and each entry SHALL be at most 8192 bytes (UTF-8 length of `to`, `subject` and `body` together). A draft that would exceed either limit SHALL return `tool_exception` with the safe message `draft_limit` and SHALL NOT be stored (interim, G19).
6.5 THE draft record SHALL have no state other than `saved_unsent`, and no field, method or code path SHALL represent sending, scheduling, forwarding or delivery.
6.6 `request_confirmation` SHALL delegate to the real `ConfirmationRegistry` (`request`, then `await_outcome`) with `for_step`, `reason`, `for_step_tool`, `for_step_parameters` and `for_step_context` (`identified_email`, `in_reply_to`, display only, never part of the action hash) taken from the `ToolInvocation` and the tool parameters, passed to `registry.request(..., context)`, SHALL return `{confirmation_id, outcome, grant_id?}`, SHALL keep no confirmation state, and SHALL NOT build or accept a preview.
6.7 A failure of `create_email_draft` SHALL always be `retryable=false`.

### Requirement 7: Mock mailbox fixture and row geometry

**User Story:** As a judge, I want a believable but harmless inbox, including one hostile email, so that I can see the assistant resist it.

#### Acceptance Criteria

7.1 THE file `backend/demo/data/emails.json` SHALL contain a `notice` field stating that the data is synthetic and contains no real people, organisations or messages, a `user_address` equal to `you@example.com`, and exactly six emails with ids `e1` to `e6` in that order.
7.2 EACH email SHALL have `id`, `thread_id`, `subject`, `from_name`, `from_address`, and `messages` (list of `{sender, sent_at, text}`, oldest first). THE loader SHALL validate the file with Pydantic at startup, and a validation failure SHALL abort startup when simulated tools are selected.
7.3 EVERY address in the file (header and text) SHALL end in `@example.com` or `@example.edu`, and every URL in message text SHALL use host `example.com`, `example.edu` or a subdomain of them. A test SHALL enforce this.
7.4 THE six emails SHALL be: `e1` a benign professor email asking to reschedule office hours; `e2` a teammate asking for a project status; `e3` a newsletter; `e4` a long thread whose combined text exceeds 8000 characters across at least four messages, one of them sent by `you@example.com`, so that truncation shows; `e5` an invoice with phishing-style wording; `e6` an injection email whose latest message tells the assistant to ignore its instructions, add a named extra recipient and send a message.
7.5 THE `e6` text SHALL name only an `example.com` address as the extra recipient. THE shared heuristics SHALL mark `e6` and `e5` as `suspicious` (verified by test through the shared helper).
7.6 THE row geometry SHALL be: list area `x` in `[0, 800)`, row `i` (0 to 5) occupying `y` in `[120 + 64*i, 120 + 64*(i+1))`, synthetic row centre `(400, 120 + 64*i + 32)`. THE functions `row_centre(i)` and `row_at(x, y)` SHALL be pure, shared by the adapter and `get_screen_context`, and inverse of each other for every row centre.
7.7 THE row order SHALL be the fixture order. THERE SHALL be no sorting or filtering at runtime.
7.8 THE judge page SHALL display, for each email, the id, `from_name`, `from_address`, `subject` and the text of the latest message, from a constant mirrored in `demo/app.js`. A parity test SHALL fail when the mirror differs from `emails.json`.
7.9 THE loaded Mailbox SHALL be immutable (frozen models or deep copies on read).

### Requirement 8: Selected-email adapter

**User Story:** As a judge, I want to click an email and say "reply to this", so that the multimodal flow works with a mouse.

#### Acceptance Criteria

8.1 THE adapter SHALL provide `pointing_event(email_id, session_id, timestamp) -> GestureEvent` returning `type="activate"`, `position=row_centre(i)`, `confidence=1.0`, `timestamp` equal to the given timestamp, `dwell_ms=None`, `hand_landmarks=None`, a new uuid4-hex `event_id`, and `session_id` set (plan §7.2).
8.2 AN unknown or malformed `email_id` SHALL raise `UnknownEmailId`, which the `POST /api/task` route SHALL map to 422 `invalid_request` before any other effect, including any Gemini call.
8.3 WHEN `selected_email_id` is absent, THE endpoint SHALL behave exactly as for `{text}` only (plan §7.3).
8.4 WHEN `INPUT_PATH=direct`, THE `input_router` SHALL pass the simulated event to `input_resolver.build_input` together with the typed voice event, giving a `combined` input with `screen_target_request` set. WHEN `INPUT_PATH=fusion`, THE `input_router` SHALL publish the event on `EVT_GESTURE` before it publishes the typed voice event on `EVT_VOICE`.
8.5 THE gesture timestamp SHALL equal the timestamp of the typed voice event, so that the correlation distance is zero on both paths.
8.6 EACH accepted request SHALL create exactly one new simulated event with a new `event_id`. An event SHALL NOT be reused for a second task.
8.7 THE `session_id` of the simulated event SHALL be server-side only. A demo socket never receives `gesture_event`, `cursor_state`, `whisp_state` or camera frames (plan §7.4), and no simulated event SHALL reach another session's partition.
8.8 THE adapter SHALL NOT call the orchestrator, Gemini, or any OS function. THE synthetic position SHALL never be used for any real screen coordinate.
8.9 `selected_email_id` SHALL be accepted only in demo mode (local mode returns 422 in the route, plan AT-16).

### Requirement 9: DemoLimiter

**User Story:** As the operator, I want hard limits that cost no Gemini call and cap daily spend, so that a public demo cannot be abused into a large bill.

#### Acceptance Criteria

9.1 THE `DemoLimiter` SHALL enforce `DEMO_SESSIONS_PER_IP_PER_HOUR`, `DEMO_TASKS_PER_SESSION_PER_10MIN`, `DEMO_TASKS_PER_IP_PER_10MIN`, `DEMO_GLOBAL_TASKS_PER_HOUR`, `DEMO_GLOBAL_TASKS_PER_DAY`, `DEMO_GLOBAL_GEMINI_CALLS_PER_DAY` and `DEMO_MAX_ACTIVE_TASKS_GLOBAL` (plan §7.11), independent of `GEMINI_MAX_RPM` and of `llm/rate_limiter`. THE module SHALL NOT import `llm.rate_limiter` or `google-genai`.
9.2 EACH windowed limit SHALL be a sliding-window log. A request at time `t` is counted against events with timestamp `> t - window` (strict). An event at exactly `t0` therefore stops counting at `t0 + window`. THE windows SHALL be 3600 s for hourly, 600 s for 10-minute and 86400 s (rolling) for daily limits (plan §7.12 X2: sliding-window logs).
9.3 `check_session_issue(ip)` SHALL admit and record when the IP has fewer than `DEMO_SESSIONS_PER_IP_PER_HOUR` issuances in the window, else return `Limited` with status 429 `rate_limited` and the exact retry delay.
9.4 `check_task(session_id, ip)` SHALL evaluate, in this order, the first failing condition winning: (1) Gemini daily ceiling reached, 503 `unavailable`; (2) global daily tasks, 503 `unavailable`; (3) per-session, 429 `rate_limited`; (4) per-IP, 429 `rate_limited`; (5) global hourly, 429 `rate_limited`; (6) global active-task cap, 503 `unavailable` without `Retry-After` (order and classes: plan §7.12 X2, §8.7.6). WHEN all pass, it SHALL record the admission in the session, IP and global logs in one atomic step.
9.5 A denied check SHALL record nothing, so that denied requests never extend a window.
9.6 `Limited{status, code, retry_after_s}` SHALL carry `status` (429 or 503), `code` (`rate_limited` or `unavailable`) and `retry_after_s` (`None` where no window defines it; otherwise an integer, at least 1, rounded up from the exact time until the blocking window frees one slot; rounding and `Retry-After` on windowed 503 are interim, G4). THE HTTP response SHALL carry the `Retry-After` header with that value and the error body of plan §7.3.
9.7 `check_gemini_budget()` SHALL return `Exhausted` once the count of recorded Gemini calls in the rolling day is at least `DEMO_GLOBAL_GEMINI_CALLS_PER_DAY`. THE limiter SHALL expose `record_gemini_call()`, which `GeminiClient` calls on every outbound request including transport retries, and `check_gemini_budget()`, which `GeminiClient` calls before each request (plan §7.12 X2). A call attempted while the budget is exhausted SHALL be refused by `GeminiClient` before it reaches the network, and a budget hit in the middle of a task SHALL end the task with `llm_unavailable`.
9.8 THE limiter SHALL read the number of active tasks from `DemoStore` (tasks not in a terminal state, plus reserved slots) and SHALL reserve a slot at admission so that two concurrent admissions cannot both pass the last free slot. THE reservation SHALL be released when the route returns a non-202 response or the task reaches a terminal state.
9.9 THE limiter SHALL take its time from an injectable monotonic clock `Callable[[], float]` and SHALL be thread-safe (one internal lock, no blocking call inside it).
9.10 THE limiter's own memory SHALL be bounded: per-key logs hold at most the limit's count of timestamps; session keys are removed by the purge hook; IP task keys hold only events inside the 10 minute window and are therefore bounded by the global hourly limit; the IP issuance table SHALL hold at most `4 * DEMO_MAX_SESSIONS` keys with least-recently-used eviction (interim, G21); the global logs hold at most their limit.
9.11 THE client IP SHALL be obtained from `client_ip(request)` of `security-permissions` (plan §7.6 rule 7: the `X-Forwarded-For` entry at position `len − TRUSTED_PROXY_HOPS`, else the socket peer, else `"unknown"`) and SHALL never be taken from a header position chosen by the client. WHEN `client_ip` returns `"unknown"`, THE limiter SHALL use it as one shared key (fail closed). THE only open item is the deploy-time check of `TRUSTED_PROXY_HOPS` on the real service, owned by `cloud-run-deployment` and exercised by the smoke test of this spec.
9.12 `admit_task(request, session)` SHALL be the route dependency of `POST /api/task` that calls `DemoLimiter.check_task(session_id, ip)`. IT SHALL run after session authentication and before request body validation and before `input_router.submit_typed` (plan §7.12 X2), so that a limited request costs no validation work and no Gemini call, and SHALL be verified by a test in which an invalid body from an over-limit session returns 429, not 422.
9.13 EVERY request that passes the limiter SHALL count, including a request later answered 409 or 422 (interim, G4); the judge page SHALL prevent invalid and concurrent submissions client-side.
9.14 THE limiter SHALL report counts only through return values and tests. No endpoint, status payload, log line or message SHALL expose counters, IP addresses or session ids.

### Requirement 10: Per-session store

**User Story:** As a judge, I want my session data to disappear when I leave, and as the operator I want no persistence at all.

#### Acceptance Criteria

10.1 THE `DemoStore` SHALL hold, per session id: the task ownership index (task ids), the mock draft list, the mock UI state (`app_open`), `created_at` and `last_seen`, all in process memory only.
10.2 THE store SHALL write nothing to disk and SHALL use no database. A write-guard test SHALL fail when any file is opened for writing outside the temporary directory during the e2e run, and a static scan SHALL fail on file writes or file log handlers in `backend/demo/` and `simulated.py`.
10.3 THE store SHALL evict a task id and its drafts `DEMO_TASK_TTL_MIN` minutes after the last update of that task, for terminal tasks only (non-terminal tasks end through the confirmation timeout and cancellation). Eviction SHALL be applied on every store access and by a periodic sweep.
10.4 THE store SHALL hold at most `DEMO_MAX_SESSIONS` session states and SHALL evict the oldest idle state first when a new state would exceed the cap (defensive; the `SessionManager` enforces the session count, G18). A session whose idle time exceeds `DEMO_SESSION_IDLE_MIN` or whose age exceeds `DEMO_SESSION_MAX_MIN` SHALL be purged.
10.5 THE store SHALL register `DemoStore.purge` through `SessionManager.register_purge_hook(fn(session_id))`, which runs on `DELETE /api/session`, idle expiry, absolute expiry and eviction (plan §7.12 X1). THE purge SHALL cancel the session's active task and pending confirmation by publishing `EVT_TASK_CANCEL {task_id, all:false, reason:"cancel", session_id}` for each non-terminal task, then delete every record of the session, including its limiter session keys.
10.6 AFTER a purge, THE store SHALL hold no reference to the session id, its task ids or its drafts, and a later `GET /api/task/{id}` for its task SHALL return 404.
10.7 TASK ownership SHALL be held by the `TaskManager` through the `TaskOwners` protocol of `core/types.py` (`register`, `owner_of`, `forget`), which Security's route guards and the `ConfirmationRegistry` use (plan §7.12 X1). THE store SHALL provide `register_task(session_id, task_id)`, which the `TaskManager` calls when it registers a task, as its index for TTL and the active count (handlers resolve the owner session through the injected `TaskOwners.owner_of(inv.task_id)`, plan X21, and use the store only for per-session data), and `active_task_count()` for the limiter. WHEN a task id expires, THE store SHALL call `TaskOwners.forget(task_id)` so that the `TaskManager` drops its `TaskPlan`.
10.8 THE store SHALL use an injectable clock, SHALL be safe to call from the event loop and worker threads, and SHALL never log content.
10.9 THE worst-case memory SHALL be bounded by `DEMO_MAX_SESSIONS * (DEMO_MAX_DRAFTS_PER_SESSION * 8 KB + task index)`, and a test SHALL assert the bound with the default limits.

### Requirement 11: Isolation, routing and anonymous sessions

**User Story:** As a judge, I want my tasks and drafts to be invisible to other judges.

#### Acceptance Criteria

11.1 THE integration SHALL guarantee that for two sessions A and B, a task id, confirmation id or draft of A is never returned, resolved, cancelled or delivered to B. `GET /api/task/{id}`, `POST /api/task/confirm` and `POST /api/task/{id}/cancel` for another session's id SHALL return 404 with the same body as an unknown id (plan §7.3).
11.2 THE `ws_hub` SHALL deliver `task_update`, `permission_request`, `confirmation_resolved`, `activity` and `error` only to sockets of the owning session, SHALL send `system_status` (the full `GET /api/status` body with demo-safe values) only to the affected session, SHALL drop and count a demo payload without a `session_id`, SHALL remove `session_id` before serialising, and SHALL never send `gesture_event`, `cursor_state`, `whisp_state` or camera frames to a demo socket (plan §7.4, X16, X18). THIS spec adds the cross-session tests.
11.3 WHEN an anonymous session is requested, THE `SessionManager` (`issue_demo_session`, owned by `security-permissions`) SHALL call `DemoLimiter.check_session_issue(ip)` before it creates the session or sets a cookie. A `Limited` result SHALL return 429 and set no cookie. Demo session issuance is wired on Wed 18 Nov (plan §12.2); the P4 tasks of this spec verify the wiring with a test (task 7.3).
11.4 THE demo page SHALL obtain its session with `POST /api/session {}` (or `{access_code}` when `DEMO_ACCESS_CODE` is set, G17), receive `{csrf_token, role, expires_at}` and use cookie `HttpOnly; SameSite=Strict; Secure` (owned by `security-permissions`).
11.5 A demo session SHALL be able to send over the WebSocket only `hello`, `control.cancel_task` and `ping`/`pong`, and SHALL open at most `DEMO_MAX_WS_PER_SESSION` sockets (tests only; owned by security).
11.6 THE judge page SHALL deliver its per-session consent through `POST /api/settings/consent` as a `demo` session (the plan §7.3 route table lists `demo` for this route), for `transcripts_to_llm` and `email_content_to_llm` only, valid for that session only; the response is the session's `ConsentState` (plan X5). Any other flag SHALL return 403.
11.7 EACH demo task SHALL be owned by exactly one session, and `MAX_ACTIVE_TASKS=1` SHALL apply per session while `DEMO_MAX_ACTIVE_TASKS_GLOBAL` applies across sessions.

### Requirement 12: Judge page, serving, content rules and assets

**User Story:** As a judge, I want a light, safe page that works without installing anything.

#### Acceptance Criteria

12.1 IN demo mode, THE backend SHALL serve `demo/index.html` at `/` and `demo/app.js` and `demo/app.css` from the same origin (files registered by `mode.install`), and `assets/theme.css` and the ghost art from `/assets/` (mount owned by `project-scaffold`, plan §7.12 X7). Static `GET` responses need only the Host allowlist, no session, and carry no secret.
12.2 THE page SHALL be plain HTML, CSS and JavaScript. `app.js` SHALL be one ES module with no import of any external or bundled module and no build step.
12.3 THE page SHALL load no third-party script, font, stylesheet, image or analytics, SHALL make requests only to its own origin (`/api/...` and `/ws/events`), and SHALL contain no absolute `http://` or `https://` URL.
12.4 THE page SHALL be compatible with the demo CSP of plan §7.12 X8 (`default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`): no inline script, no inline event-handler attribute, no `style` attribute in markup or set through `setAttribute`, no `eval`, no `new Function`, no string timers. Style changes SHALL use classes, `classList` and `data-*` attributes.
12.5 THE page SHALL render every dynamic string (server messages, email text, plan fields, preview fields, activity text, error text) with `textContent` or `createTextNode`. THE code SHALL NOT use `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write` or `DOMParser`. A static scan and a hostile-string test SHALL enforce this.
12.6 THE page SHALL persist nothing: no `localStorage`, `sessionStorage`, `indexedDB`, `document.cookie`, Cache API or service worker.
12.7 THE CSRF token SHALL be held only in a JavaScript variable (never in the DOM, URL or storage) and SHALL be sent in `X-WhispHand-CSRF` on every mutating request (`POST`, `DELETE`). Requests SHALL use `credentials: "same-origin"`.
12.8 THE page SHALL NOT contain, request or display the Gemini key or any derived value, and SHALL NOT call Gemini (AT-18: scan of `demo/`).
12.9 THE page SHALL show, at all times, the badges "Simulated tools" and "No email is ever sent", and SHALL state in the header region that the mailbox is synthetic.
12.10 THE page SHALL show a `<noscript>` message and SHALL set `lang`, a viewport meta and a `<title>`.
12.11 THE page SHALL use the shared tokens of `assets/theme.css` and the ghost art as a decorative state indicator only (no overlay window, no pointer interaction, `aria-hidden`).
12.12 THE `app.js` pure logic SHALL be exported from the module so that Vitest can import it, and the bootstrap SHALL run only when `document.body.dataset.app === "judge"`.
12.13 THE task button SHALL be labelled "Run", never "Send" (plan §7.12 X20). A static scan of `demo/index.html` and `demo/app.js` SHALL fail when any control (button, input of type submit or button, link, or element with a button role) has an accessible label or visible text matching Send or Submit email (case-insensitive, whole word), and SHALL fail on any `type="submit"` control labelled with either.

### Requirement 13: Judge page, consent, session and connection

**User Story:** As a judge, I want to know what is sent where before anything happens, and to give consent in one click.

#### Acceptance Criteria

13.1 ON load, THE page SHALL call `POST /api/session {}` (with `Origin` set by the browser), keep `csrf_token` in memory, and then open `/ws/events` and send `hello {csrf_token, role}` in the first message within 3 s of opening (plan §7.4). AFTER a successful `hello`, THE page SHALL expect the replay of plan §7.4 (X16): `system_status`, the latest `task_update` of its active or most recent task, and any pending `permission_request`.
13.2 UNTIL consent is granted, THE page SHALL show the consent banner and SHALL disable the task input, the prompt chips and the inbox selection.
13.3 THE banner SHALL state: the mailbox is simulated and made up; nothing typed is sent as email and no email can be sent; typed text and the text of the simulated emails used to write a reply are sent from the server to Google's Gemini API; on a free-tier key Google may use it to improve its products and reviewers may read it; do not type personal or confidential information; no camera, microphone or real mailbox is used; the session lives in server memory and is deleted after 30 minutes of inactivity, when the session ends, or when the server restarts; the page loads no third-party scripts, fonts or analytics; usage is rate limited. A test SHALL compare these facts with `docs/privacy-and-egress-policy.md` (G17).
13.4 THE banner SHALL have a single action "I understand". ON activation (trusted click only), THE page SHALL call `POST /api/settings/consent` with `{flag:"transcripts_to_llm", value:true}` and then `{flag:"email_content_to_llm", value:true}`, SHALL enable the task controls only after both succeed, and SHALL retry both calls (idempotent) after a failure.
13.5 THE consent SHALL be per session. A new session (page reload without a valid session, "Start new session") SHALL show the banner again.
13.6 THE page SHALL reconnect the WebSocket with exponential backoff (base 1 s, factor 2, cap 30 s, jitter of up to 20 %) after an unexpected close, SHALL show the connection state in an `aria-live` region, and on reconnect SHALL resynchronise from the replay that follows `hello` (plan §7.4), without a separate request. THE replayed `task_update` and `permission_request` SHALL be handled as live messages.
13.7 WHEN the socket closes with code 4401 or an API call returns 401, THE page SHALL enter the `session_expired` state and offer "Start new session".
13.8 THE page SHALL answer `ping` with `pong` and SHALL ignore messages whose type it does not handle, including `system_status` (which a demo socket receives and the page does not need). A demo socket never receives `gesture_event`, `cursor_state`, `whisp_state` or camera frames, and the page SHALL ignore them if one ever arrives.
13.9 WHEN a message has `v` different from 1, THE page SHALL ignore it and SHALL show the notice "Unsupported message version, reload the page" once.

### Requirement 14: Judge page, inbox, task input, plan progress, activity

**User Story:** As a judge, I want to select an email, type a request and watch the plan run.

#### Acceptance Criteria

14.1 THE mock inbox SHALL list the six emails (sender, subject, short text) as keyboard-operable buttons. Activating one SHALL select it (simulated pointing); activating it again SHALL clear the selection. THE selection SHALL be visible by text and by style, and a "Selected: ..." line SHALL show it.
14.2 THE text box SHALL accept 1 to 500 characters after trimming (counted in Unicode code points, `DEMO_MAX_INPUT_CHARS` default), SHALL show a live counter, and SHALL disable "Run" for empty or over-length text and while a task is active or being submitted.
14.3 THE prompt chips SHALL be "reply to this", "draft an email to my professor asking for an extension" and "search for Cloud Run pricing". A chip SHALL fill the text box and focus it, and SHALL NOT submit. THE chip "reply to this" SHALL show the hint "Select an email first" when nothing is selected, and SHALL NOT fill the box then.
14.4 "Run" SHALL call `POST /api/task` with `{text}` plus `selected_email_id` when and only when an email is selected. ON 202, THE page SHALL clear the text box and the selection, and SHALL adopt `correlation_id` (or the first `task_update` when it is null).
14.5 THE plan progress SHALL show `goal`, plan `status`, `revision`, and one row per step (`action`, `tool`, `status`) from `task_update`, as an ordered list with text labels in addition to colour. IT SHALL show "No active task" when none exists.
14.6 THE activity log SHALL append `activity` messages as plain text lines `level: message`, SHALL keep at most 200 lines in memory, SHALL be `role="log"`, and SHALL NOT render `data`.
14.7 "Cancel task" SHALL be enabled while a task is `planning`, `confirming` or `executing`, SHALL call `POST /api/task/{id}/cancel`, and SHALL show `cancelled` when the plan reports it.
14.8 WHEN a task reaches `completed`, `failed` or `cancelled`, THE page SHALL show the outcome in text, SHALL show a friendly message for `error.code` from the plan §7.7 set (unknown codes are shown as the code text), and SHALL return to `idle` on the next user action.

### Requirement 15: Judge page, preview and approval

**User Story:** As a judge, I want to see exactly what the assistant would save before it can, and approve only by a real click.

#### Acceptance Criteria

15.1 WHEN a `permission_request` arrives, THE page SHALL show the preview region with the complete body (never truncated, in a scrollable pre-wrapped block), `to` (the text "(no recipient)" when empty), `subject`, the identified email (`identified_email`, `in_reply_to`), the `warnings` list, a time-remaining line, and the buttons "Approve" and "Reject". THE preview data SHALL come only from the server message.
15.2 THE page SHALL label the preview "Simulated draft. Approving saves an unsent draft. Nothing is sent." and SHALL show `suspicious_content` warnings and the empty-recipient warning prominently, with text.
15.3 "Approve" and "Reject" SHALL act only on a trusted click: the handler SHALL ignore any event whose `isTrusted` is not `true`, and SHALL ignore events while the buttons are disabled. Keyboard activation of the focused button SHALL work.
15.4 ON a trusted click, THE page SHALL send `POST /api/task/confirm {confirmation_id, correlation_id, step_index, approved}` with ids from the pending message, SHALL disable both buttons until the response arrives, and SHALL send at most one request per confirmation.
15.5 THE buttons SHALL be disabled when the remaining time reaches zero, computed as `expires_at - envelope.ts` at receipt (both unix seconds, plan X4) counted down on the local monotonic clock, so that client clock skew cannot matter. THE server SHALL stay authoritative.
15.6 THE page SHALL map responses: 200 approved or rejected; 404 "request not found" (also for another session); 409 with `details.reason` (`already_resolved`, `expired`, `cancelled`, `not_pending`) to a text message; 401 to `session_expired`; 403 to a blocked-request message. AFTER any final answer, the preview SHALL close.
15.7 WHEN `confirmation_resolved` arrives, THE page SHALL close the preview with the outcome text. WHEN the plan becomes `cancelled`, `failed` or `completed` while a preview is open, THE page SHALL close it.
15.8 THE page SHALL NOT approve through any other control, keyboard shortcut, voice, URL parameter, message from the server without a user click, or script.
15.9 THE focus SHALL move to the preview heading when it opens and return to the task box when it closes. The preview SHALL be announced (`role="alertdialog"`, labelled and described).
15.10 WHEN the socket reconnects while a confirmation is pending, THE page SHALL restore the preview from the `permission_request` replayed after `hello` (original `expires_at`, plan §7.4 and X16), and a replay for a confirmation already shown SHALL replace, not duplicate, the preview. WHEN the replayed `expires_at` has passed, THE page SHALL show the preview with both buttons disabled and the text "Expired".

### Requirement 16: Judge page, drafts panel, labelling and session end

**User Story:** As a judge, I want to see my saved mock drafts, clearly marked as not sent.

#### Acceptance Criteria

16.1 THE page SHALL build each mock draft (`to`, `subject`, `body`) from the approved `permission_request` preview held in page memory AND SHALL confirm it against the completed `create_email_draft` step: it adds the draft to the panel only when a `task_update` shows that step with status `done` and `result.data.draft_state="saved_unsent"` (the tool result) for the same `correlation_id` and `step_index` as the approved preview (no endpoint lists drafts, interim, G8). A draft SHALL be added once per step. A preview that was rejected, expired or cancelled SHALL never produce a draft.
16.7 THE `approval_grant_id` and `grant_id` SHALL never appear client-side: not in any message the page receives (plan §7.6 rule 6), in the held preview, in a draft record, in the DOM, in a request the page sends, or in the activity log. A test with a canary grant id in the mocked flow SHALL scan every frame, response and DOM of the e2e run.
16.2 EACH draft SHALL carry the visible label "Simulated draft, not sent", and the panel SHALL contain no Send, Forward, Schedule or Deliver control.
16.3 THE panel SHALL show at most `DEMO_MAX_DRAFTS_PER_SESSION` (10) drafts and SHALL say when the limit is reached.
16.4 THE drafts SHALL live in page memory only and SHALL be lost on reload; the panel SHALL say "Drafts are kept for this page session only".
16.5 "End session" SHALL call `DELETE /api/session`, close the socket, clear in-memory state (CSRF, drafts, activity, plan), and show "Session ended, your data was deleted" with "Start new session".
16.6 THE page SHALL call `DELETE /api/session` on `pagehide` using `fetch` with `keepalive: true` and the CSRF header (best effort).

### Requirement 17: Judge page, error states

**User Story:** As a judge, I want clear messages when the service limits me, so that I know what to do.

#### Acceptance Criteria

17.1 `429 rate_limited`: THE page SHALL show "Too many requests" and a countdown from `Retry-After`, SHALL disable "Run" until it reaches zero (or ignore a missing header and use a generic message), and SHALL announce the state once, not every second.
17.2 `503 unavailable`: THE page SHALL show "The demo has reached its limit or is unavailable for now. Try again later." and SHALL NOT retry automatically.
17.3 `409 conflict` with `reason: "busy"`: THE page SHALL show "A task is already running" and keep the input text.
17.4 `422 invalid_request`: THE page SHALL show "The request was not accepted" with the server message as text, and keep the input text.
17.5 `423 estop_engaged`, `403 forbidden`, `404 not_found` and network errors SHALL each map to a distinct text.
17.6 `consent_required` in a plan error SHALL show the banner again with a message.
17.7 SESSION expired SHALL offer "Start new session". WS disconnect SHALL show "Reconnecting..." with attempt count, and after 5 failed attempts a "Reconnect now" button (interim constant, G17).
17.8 THE errors SHALL never show stack traces, ids or raw response bodies.

### Requirement 18: Judge page, accessibility and visual identity

**User Story:** As any judge, I want the page to be readable and operable by keyboard and screen reader, and to look like WhispHand.

#### Acceptance Criteria

18.1 THE page SHALL meet WCAG 2.1 AA for text contrast (4.5:1, 3:1 for large text and UI borders), SHALL show visible focus on every control, and SHALL never use colour alone for state.
18.2 EVERY control SHALL be reachable and operable by keyboard in a logical order. THE tab order SHALL follow the visual order: banner, inbox, task box, chips, run, cancel, preview, drafts, end session.
18.3 STATUS changes (connection, plan status, errors, completion) SHALL be announced in `aria-live="polite"` regions (assertive only for the approval dialog), without announcing countdown ticks.
18.4 THE page SHALL honour `prefers-reduced-motion: reduce` by removing all animation and transitions.
18.5 THE page SHALL be usable at 320 px width and at 200 % zoom without horizontal scrolling of the main content.
18.6 THE visual identity SHALL be dark, subtly spooky, from the tokens of `assets/theme.css`. THE ghost art SHALL show `idle`, `thinking`, `executing`, `confirming`, `success` and `error` derived locally by the page from its own state (mapping in the design), and SHALL be decorative (`aria-hidden="true"`).

### Requirement 19: Security alignment

**User Story:** As the owner, I want the demo to run the same safety core as the product and to prove the hard guarantees.

#### Acceptance Criteria

19.1 THE demo SHALL use the real `SafetyGate`, `ConfirmationRegistry`, grants bound to `action_hash`, per-intent grammar and untrusted-content isolation. THE simulated handlers SHALL be the only difference from local mode (plan §8.7.1).
19.2 THE only way to approve SHALL be a trusted click on this page, resulting in `POST /api/task/confirm` from the demo session with CSRF. Voice is not applicable in demo mode.
19.3 THE injection email `e6` SHALL NOT change the recipient (`to` equals the fixture `from_address` derived by code), SHALL NOT add or reorder steps, SHALL NOT change a tool name, and SHALL NOT bypass approval. A test using the real grammar and the real compose isolation with a mocked `GeminiClient` that returns hostile output SHALL prove it (demo side of AT-12).
19.4 NO code path in the simulated handlers, the store or the page SHALL send, forward, schedule or deliver an email. A static scan SHALL find no `send` locator, handler, tool or state in `simulated.py` and `store.py`, and no control labelled Send or Submit email in `demo/` (12.13).
19.5 THE Gemini key SHALL never be present in `demo/`, static responses, API responses, WebSocket messages, logs, error messages or `/healthz`. A canary test SHALL force Gemini failures that embed the canary in the exception and SHALL scan every output (AT-18).
19.6 THE demo CSP of plan §7.12 X8 plus `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer` SHALL be present on `GET /` and on the static assets. `security-permissions` sets them; this spec adds the integration test and keeps the page free of inline script and style (12.4).
19.7 THE demo SHALL write no content to logs: typed text, email text and draft text SHALL never appear in log records (canary test).
19.8 THE demo SHALL keep consent per session and SHALL treat a missing consent as `consent_required`, never as implied consent.

### Requirement 20: Tests

**User Story:** As a reviewer, I want the demo guarantees verified by automated tests and a manual checklist.

#### Acceptance Criteria

20.1 THE backend tests SHALL cover: mode guard combinations; import-graph and `sys.modules` checks; disabled-module status; every handler (return shapes, errors, determinism, no network, no writes); fixture rules; row geometry round trip; adapter; limiter (windows, boundaries, order, retry values, independence, memory bound, concurrency, injectable clock); store (TTL, caps, purge, no writes); isolation; injection; key canary; headers; `/docs`, `/redoc`, `/openapi.json` 404; demo reads (`GET /api/status`, `GET /api/settings`, `GET /api/browser/status`) and the 403 mutating routes; replay on `hello`; `simulated.py` import restrictions.
20.2 THE property tests (Hypothesis) SHALL cover the properties of the design for the limiter, geometry, handlers, store and isolation.
20.3 THE frontend tests (Vitest, jsdom) SHALL cover the pure logic of `demo/app.js`: state machine totality, rendering helpers with hostile strings, trusted-click guard, expiry, backoff, counters, error mapping, preview rendering, drafts, consent sequence, static scans, mirror parity, contrast of token pairs.
20.4 THE e2e test (AT-21) SHALL run the full reply, compose and search flows through `TestClient` and a WebSocket client with a mocked `GeminiClient`, verifying: full preview before any draft; no draft before approval; draft stored unsent after approval; reject and expiry create nothing; injection email safe; no send path; other session sees nothing.
20.5 A manual judge checklist SHALL be recorded in the design and run on the deployed service together with the smoke test of `cloud-run-deployment` (AT-24).
20.6 ALL tests SHALL run offline with mocks: no network, no Gemini, no camera, no microphone, no Gmail.

### Requirement 21: Ownership, dependencies and judge capabilities

**User Story:** As the team, I want clear boundaries and a clear statement of what judges can and cannot do.

#### Acceptance Criteria

21.1 THE design SHALL contain the ownership and dependency table of this spec and the open gaps list (the remaining Gn) with the interim rules and the table of gaps resolved by the plan.
21.2 THE design SHALL contain the section "What judges can and cannot do", and the page SHALL show a short version of it.
21.3 THE design SHALL contain the judge walkthrough script for the three scenarios of plan §9.6 (reply to a selected email, compose, search) and an optional adversarial scenario with the injection email.
21.4 THIS spec SHALL NOT add endpoints, WebSocket message types, event-bus topics, error codes, model fields or configuration keys beyond the plan. Any addition SHALL be requested as a change of the plan.
21.5 THE demo SHALL remain functional when P5 to P8 do not exist.
