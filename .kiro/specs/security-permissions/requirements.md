# Requirements Document

## Introduction

This spec covers phase P2 of WhispHand (Fri 13 Nov to Sat 14 Nov 2026; prerequisite P1 `project-scaffold`): the `backend/security/` package (`session.py`, `permissions.py`, `confirmation.py`, `estop.py`, `click_lock.py`, `privacy.py`, `audit.py`) and the security parts of `backend/main.py` (session, confirm, cancel, e-stop, settings and consent routes, WebSocket handshake and `control` routing). It implements `docs/architecture-plan.md` (v2.1, "the plan") §2.4, §7.1-7.11, §8 and §11.3, and `docs/privacy-and-egress-policy.md`. The plan is authoritative. This spec references plan sections for models and contracts and restates only the subset it needs. Deadline context: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST; schedule in plan §12.

Security is the single owner of sessions, the safety gate, confirmation, emergency stop, click lock, consent and egress authorization (plan §3.7, §7.8 rule 6). No other module keeps confirmation state or exposes an approval endpoint.

Two runtime modes (`WHISPHAND_MODE`, plan §2.4, §7.11, §8.7) run the same safety core:
- `local`: Windows desktop, loopback only, launch-token sessions with roles `dashboard` and `overlay`, one trusted user.
- `demo`: public Cloud Run service, anonymous sessions with role `demo`, per-session isolation, no persistence, no hardware modules. Demo-specific requirements are collected in Requirements 18 to 20; where a general requirement differs by mode it says so.

Out of scope here (owned by other specs and consumed through fakes in this phase): the Executor, task lifecycle, the `TaskOwners` implementation (the TaskManager, plan X1), `POST /api/task`/`GET /api/task/{id}` handlers and `core/input_router.py` (ai-orchestrator; typed input and `POST /api/task` go through `input_router.submit_typed`), `McpServer` and tool handlers (execution-layer, including the `/api/browser/*` route handlers; Security supplies only the role dependency), simulated tools, `DemoLimiter`, the per-session demo store (`DemoStore.purge`) and the judge page (demo-mode), the cursor controller (gesture-engine), `GeminiClient` (ai-orchestrator), the browser-side speech consent flow (voice-engine), `PresenceController` and all UI (frontend-experience), the event bus, `ws_hub`, static mounts, the `/docs`, `/redoc` and `/openapi.json` disable in demo mode (plan X7) and the middleware hook (project-scaffold).

Security never emits `whisp_state`; `PresenceController` is the only emitter (plan §7.8 rule 7, §7.10).

Residual risk: malware running as the same Windows user can read process memory and the cookie, and is out of scope (plan §8.1). Demo residual risks: plan §8.7 item 11.

Acceptance tests covered (plan §11.3): AT-04, AT-05 (local and demo cases), AT-08 (backend half: cloud speech consent), AT-09 (security half), AT-14 (lock half), AT-15 (partial: no credentials or profile data in the repo; audit and settings paths are outside the repo), AT-18 (security part: key canary), AT-20 (security part: session isolation). Security halves of AT-06 (hash mismatch is denied) and AT-07 (gate denies send names) are also covered. Phase split (plan §12.2): day 1 (Fri 13 Nov) local sessions, gate, registry skeleton, McpServer-facing interfaces, consent store; day 2 (Sat 14 Nov) confirmation, grants, preview, e-stop, click lock, egress, audit, routes, and the demo-role guards and ownership checks, tested with a fake limiter and test-created demo sessions. P2 defines only the demo session issuance interface. Demo session issuance, the `DemoLimiter` wiring, `client_ip`, the response headers and `admit_task` are implemented in P4 on Wed 18 Nov (plan §12.2); the deploy-time verification is Thu 19 Nov.

## Requirements

### Requirement 1: Launch tokens and session exchange (local mode)

**User Story:** As the user, I want only the WhispHand dashboard and overlay that the launcher started to obtain a session, so that other local processes and web pages cannot use the API.

#### Acceptance Criteria

1. `SessionManager.issue_launch_token(role)` accepts only the roles `dashboard` and `overlay` and returns a token of 256 random bits (from `secrets`), encoded as a string. In demo mode the method raises and no launch token exists.
2. A launch token expires 60 s after issue (`LAUNCH_TOKEN_TTL_S = 60`); an exchange attempted at or after 60 s fails.
3. A launch token is single use: a second exchange of the same token fails, including a concurrent second exchange.
4. Launch tokens, session ids and cookie values are held in memory only and are never written to disk, to the audit log, or to any log line.
5. In local mode `POST /api/session` with body `{launch_token}` and a valid unused token returns `{csrf_token, role, expires_at}` (`expires_at` is the unix time in seconds of the absolute expiry, plan X4; the idle expiry of 1.9 may come earlier) and sets a cookie with `HttpOnly`, `SameSite=Strict` and `Path=/`. Any other body shape is 422 `invalid_request`.
6. `POST /api/session` with an unknown, expired or reused token returns 401 `unauthenticated` with the standard error body and sets no cookie.
7. `POST /api/session` is subject to the Host and Origin checks of Requirement 2; the CSRF header is not required for this route because no session exists yet.
8. `DELETE /api/session` invalidates the session so that the same cookie then yields 401, and responds 204 with no body (plan X5). It requires the CSRF header (it is a mutation).
9. A local session expires 12 h after creation (absolute, `SESSION_ABSOLUTE_TTL_S = 43200`) or 2 h after the last authenticated request (idle, `SESSION_IDLE_TTL_S = 7200`), whichever comes first; an expired session yields 401. Expiry is computed from a monotonic clock injected into `SessionManager`. There is no refresh endpoint.
10. Each successful authenticated request refreshes the idle timer; a rejected request (bad CSRF, bad role, bad Origin) does not.
11. The CSRF token is generated per session, is returned only in the exchange response body, and is never placed in a cookie.
12. A `session_id` is a uuid4 hex (plan §7.1) used only as an identifier (audit, ownership, bus payloads). The cookie value is a separate 256-bit random secret and is never used as an identifier anywhere.

### Requirement 2: Host, Origin, CORS and CSRF protection

**User Story:** As the user, I want the API to refuse requests that come from other sites or via DNS rebinding, so that a web page cannot drive WhispHand.

#### Acceptance Criteria

1. In local mode the server binds only `127.0.0.1`; `SessionManager` construction aborts startup if `BIND_HOST` is anything else. In demo mode `BIND_HOST=0.0.0.0` is allowed, and construction aborts startup if `ALLOWED_HOSTS` or `ALLOWED_ORIGINS` is empty (plan §7.11).
2. Local mode: a request whose `Host` header is not `127.0.0.1:<port>` or `localhost:<port>` is rejected with 403 `forbidden` before any route logic runs. Demo mode: the `Host` header must match an entry of `ALLOWED_HOSTS` (case-insensitive); otherwise 403 `forbidden`.
3. A request whose `Origin` header is present and not in the allowed list is rejected with 403 `forbidden`. Local allowed list: the served origin plus `http://localhost:5173` when dev mode is on; nothing else. Demo allowed list: `ALLOWED_ORIGINS`; nothing else.
4. CORS uses an explicit origin list with `allow_credentials=true`; the wildcard `*` is never configured.
5. Every mutating route (POST, PUT, PATCH, DELETE) except `POST /api/session` requires a valid `X-WhispHand-CSRF` header equal to the session's CSRF token; a missing or wrong value yields 403 `forbidden` and the action is not performed.
6. A mutating request with no `Origin` header is rejected with 403 `forbidden`, including `POST /api/session`, which requires a valid `Origin` and no CSRF.
7. Every route requires a valid session cookie, evaluated before role, CSRF or body validation (401 `unauthenticated` for absence or expiry), except `POST /api/session` and `GET /healthz`. Static GETs (served by project-scaffold, plan X7) need only the Host allowlist: no cookie, no Origin check.
8. CSRF token and access code comparison is constant time.
9. `GET /healthz` is exempt from the cookie, Host and Origin checks (plan X7) so that Cloud Run probes work; it returns only `{status, mode, version}` (plan §7.3).

### Requirement 3: WebSocket handshake

**User Story:** As the user, I want the event channel to be as protected as the REST API, so that a rogue page cannot read activity or send events.

#### Acceptance Criteria

1. A WebSocket upgrade to `/ws/events` or `/ws/camera` without a valid session cookie is closed with code 4401; one with a disallowed `Origin` or `Host` is closed with code 4403. No message is delivered to it.
2. After the upgrade, the client must send a `hello` message `{csrf_token, role}` within 3 s (`WS_HELLO_TIMEOUT_S = 3`); otherwise the server closes the socket with code 4401 (plan X6).
3. A `hello` whose `csrf_token` does not match the session, or whose `role` differs from the session role, closes the socket with code 4403 (plan §7.4, X6).
4. No broadcast message is sent to a socket before its `hello` is accepted.
5. Any message received before `hello` other than `hello` closes the socket with code 4401. A frame that is not valid JSON or does not match the envelope of plan §7.4 closes the socket with code 1007 at any time.
6. When a session expires or is deleted, its open sockets are closed.
7. `/ws/camera` delivers frames only to sockets whose session role is `dashboard` and that have sent `control{action:"subscribe"}`. A `demo` or `overlay` socket on `/ws/camera` is closed with code 4403 (the camera route handler itself is owned by gesture-engine, plan X12; Security supplies the role check).
8. In demo mode a session may hold at most `DEMO_MAX_WS_PER_SESSION` (2) open sockets; a further socket is closed with code 1008 before any message is delivered to it (plan X6). Sockets are counted per session and released on close.
9. Every accepted socket is bound to its `session_id` so that `ws_hub` can route per session (plan §7.4); Security exposes the binding and never serializes `session_id` to a client.

### Requirement 4: Role permission matrix and standard error contract

**User Story:** As the user, I want each role limited to what it needs, so that a compromise of the overlay or a public demo visitor cannot weaken my consent or reach local controls.

#### Acceptance Criteria

1. Local roles follow plan §7.3 and §8.1: `dashboard` may call every route; `overlay` may call `GET /api/status`, `GET /api/task/{id}`, `GET /api/settings`, `GET /api/browser/status`, `POST /api/task/confirm`, `POST /api/task/{id}/cancel`, `POST /api/estop` and `DELETE /api/session`.
2. `overlay` calling `POST /api/task`, `POST /api/settings`, `POST /api/settings/consent`, `POST /api/estop/reset` or `POST /api/browser/setup` receives 403 `forbidden` and no state changes.
3. `demo` role matrix (plan §7.3): allowed `POST /api/task`, `GET /api/status`, `GET /api/settings`, `GET /api/browser/status`, `POST /api/task/confirm`, `GET /api/task/{id}`, `POST /api/task/{id}/cancel`, `POST /api/settings/consent` (flags `transcripts_to_llm` and `email_content_to_llm` only), `DELETE /api/session`; `GET /healthz` and `POST /api/session` need no session. The three reads return demo-safe values: `GET /api/status` and `GET /api/settings` contain no other session's data and `consent` is the calling session's own; `GET /api/settings` returns the read-only default settings; `GET /api/browser/status` returns a `BrowserStatus` with `state="not_initialized"`. Security supplies the role dependency for these routes; the `/api/browser/*` handlers are owned by execution-layer. `POST /api/estop`, `POST /api/estop/reset`, `POST /api/settings` and `POST /api/browser/setup` return 403 `forbidden` to a demo session. A consent request for `screenshot_crops_to_llm` or `cloud_speech` from a demo session is 403 `forbidden`.
4. WebSocket roles (plan §7.4, §8.1): `dashboard` may send `hello`, `ping`/`pong`, `voice_event`, `voice_status` and `control` with every `action` (`wake`, `dismiss`, `cancel_task`, `estop`, `ui_lock`, `ui_unlock`, `subscribe`); `overlay` may send only `hello`, `ping`/`pong` and `control` with `action` `cancel_task` or `estop`; `demo` may send only `hello`, `control.cancel_task` and `ping`/`pong`. Any other message type, or a `control` action outside the role's set, closes the socket with code 4403 (plan X6), has no effect, and is not forwarded to any module.
5. Every error response from a REST route has the body `{"error": {"code": str, "message": str, "details"?: object}}`.
6. The HTTP `error.code` strings are the closed set of plan §7.3: `unauthenticated` (401), `forbidden` (403: role, Origin, Host, CSRF, consent rule), `not_found` (404), `conflict` (409, with `details.reason` in `already_resolved|expired|cancelled|not_pending|busy`), `invalid_request` (422), `estop_engaged` (423), `rate_limited` (429, with `Retry-After`), `unavailable` (503). No other HTTP code string is produced by Security. Task and tool failures use the plan §7.7 codes inside `TaskPlan.error` and `ToolResult.error`, not these.
7. Error messages never contain the session cookie, CSRF token, launch token, access code, Gemini key, transcript text or email text.
8. A body that fails schema validation yields 422 `invalid_request` and the action is not performed.
9. `POST /api/task` is allowed to `dashboard` and `demo` and returns 403 to `overlay`; Security supplies the authentication, CSRF, role and Origin dependency for it, and in demo mode the `admit_task(request, session)` dependency of Requirement 18.10, which runs after authentication and before body validation (plan X2, X18). The e-stop 423 `estop_engaged` rule is applied by `input_router.submit_typed` (ai-orchestrator).
10. The role dependency for `GET /api/browser/status` (any role; demo-safe value) and `POST /api/browser/setup` (`dashboard` only) is the only Security involvement in the `/api/browser/*` routes; their handlers belong to execution-layer.

### Requirement 5: SafetyGate policy and decisions

**User Story:** As the user, I want a deterministic code gate, not a model, to decide whether a tool may run, so that no tool executes without the checks I expect.

#### Acceptance Criteria

1. The policy table contains exactly the seven tools of plan §7.5 with these values: `get_active_window` read, no approval; `get_screen_context` read, no approval; `open_application` write, no approval; `search_browser` write, no approval; `read_email` read (sensitive), no approval; `create_email_draft` write, approval required always; `request_confirmation` read, no approval.
2. `SafetyGate.preflight(inv)` is pure: it performs no I/O, consumes no grant, and returns the same decision for the same invocation while e-stop state and grant state are unchanged.
3. `preflight` returns `Deny("estop")` when e-stop is engaged, before any other check.
4. `preflight` returns `Deny("denied_forbidden")` for tool names `send_email` and `delete_email` and for any name that, after lowercasing and removing `_`, `-` and spaces, contains `send` or `delete`, regardless of parameters, grant or confirmation.
5. `preflight` returns `Deny("denied_unknown_tool")` for any other name not in the policy table.
6. `preflight` returns `NeedApproval(reason)` for a tool with `approval_required` (today only `create_email_draft`) when `inv.grant_id` is absent; it returns `Execute` when a `grant_id` is present (validity is decided only by `evaluate`) and for tools without approval.
7. `SafetyGate.evaluate(inv)` re-applies requirements 5.3 to 5.5. For an approval-required tool it recomputes `action_hash` from the real parameters of `inv` (`to`, `subject`, `body`, `reply_to_thread_id`) and atomically calls `consume_grant(inv.grant_id, inv.task_id, inv.step_index, action_hash)`; if that returns false, `grant_id` is absent, or `parameters.approval_grant_id` is present and differs from `inv.grant_id`, it returns `Deny("denied_grant_invalid")`. A mismatch between the previewed parameters and the parameters executed at step N is therefore `denied_grant_invalid`.
8. `evaluate` returns `Execute` only if every check passes, and it is the only function that consumes a grant. It is called only by `McpServer.call_tool` (plan §7.5, §7.8 rule 4).
9. A `Deny("estop")` decision maps to HTTP 423 `estop_engaged` wherever it surfaces on a REST route; for tool calls it is returned in `ToolResult.error` with the plan §7.7 code `estop`.
10. Denials are written to the audit log (Requirement 14) with tool name, task id, step index and denial code, and never with parameter values.
11. `request_confirmation` with a `for_step_tool` that does not require approval creates no pending confirmation; the registry raises `ValueError` and the tool result is `tool_exception`, `retryable=false`, message `invalid_parameters` (plan §7.7).
12. The decision types are `Execute`, `NeedApproval(reason)` and `Deny(code)`; `Deny` codes come from plan §7.7 only.

### Requirement 6: ConfirmationRegistry, grants and action hash

**User Story:** As the user, I want an approval to apply to exactly the action I saw, once, so that nothing different or repeated can run on my approval.

#### Acceptance Criteria

1. Exactly one class named `ConfirmationRegistry` exists in the code base, and `backend/security/confirmation.py` is the only module that holds pending-confirmation state.
2. `ConfirmationRegistry.request(task_id, step_index, tool, bound_params, context=None)` returns a `PendingConfirmation` (plan §7.2) with a fresh uuid4-hex `confirmation_id`, `status="pending"`, `created_at`, and `expires_at = created_at + CONFIRMATION_TIMEOUT_S` where `CONFIRMATION_TIMEOUT_S = 120`. `step_index` is the index of the step that will execute the tool (step N). The optional `context` is `{identified_email?: {sender, subject}, in_reply_to?: {sender, subject}}`, supplied by the Executor from the `read_email` result. In the explicit flow it arrives as `ToolInvocation.for_step_context` (plan §7.2) and the `request_confirmation` handler forwards it unread as the `context` argument (Requirement 8.7).
3. `action_hash` is the SHA-256 hex digest over the canonical JSON (sorted keys, compact separators, UTF-8, no ASCII escaping) of the object with exactly the keys `to`, `subject`, `body`, `reply_to_thread_id` taken from the parameters. Other keys, including `approval_grant_id`, are excluded. A missing key raises `ValueError`; `reply_to_thread_id=None` serializes as JSON `null`. This is a plan decision (§7.6).
4. Changing any one of `to`, `subject`, `body`, `reply_to_thread_id` by one character changes the hash.
5. The `ConfirmationPreview` is built inside Security from `bound_params`; no function in `confirmation.py` accepts a preview, title, fields or warnings argument from the caller. `context` is display data only: it is rendered as plain text, has its strings length-capped, is stripped of any key named `grant_id` or `approval_grant_id` at any depth (Requirement 7.14), and is never part of `action_hash` or of any decision.
6. For `create_email_draft` the preview has `kind="email_draft"` and `fields` with `to`, `subject`, `body` in full (not truncated) and `in_reply_to` (`{sender, subject}` from `context` or `None`), and `identified_email` from `context` or `None`. `request` for a tool that is not approval-required raises `ValueError` (Requirement 5.11).
7. The preview warnings include the literal `missing recipient` when `to` is empty, and `suspicious_content` when the heuristic in the design matches the body or `context` carries the suspicious flag. Warnings are advisory and never block approval.
8. `await_outcome(confirmation_id)` returns a `ConfirmationOutcome` with `outcome` in `approved|rejected|expired|cancelled`; `grant_id` is set only for `approved`.
9. A confirmation that is not resolved within 120 s resolves as `expired`, with no grant, and `confirmation_resolved{outcome:"expired"}` is published.
10. On approval a grant is created with a fresh uuid4-hex `grant_id`, bound to `action_hash`, `task_id` and `step_index`, with a lifetime of `GRANT_TTL_S = 120` from the approval time.
11. `consume_grant(grant_id, task_id, step_index, action_hash)` returns true at most once per grant. It returns false for an unknown grant, a used grant, an expired grant, or any mismatch of task, step or hash. A mismatch does not consume the grant.
12. Two concurrent `consume_grant` calls with the same valid arguments yield exactly one true.
13. Pending confirmations and grants are in memory only. After a process restart none exists, and any grant id presented afterwards is rejected (fail closed).
14. At most one pending confirmation exists per `(task_id, step_index)`; a second `request` for the same pair while one is pending returns the existing one.
15. `cancel_for_task(task_id)` marks every pending confirmation of that task `cancelled`, invalidates its unused grants, and wakes `await_outcome` with `cancelled`.
16. `cancel_all()` does the same for all tasks.
17. Expiry uses an injected monotonic clock; wall-clock changes do not extend or shorten confirmation or grant lifetimes.
18. `request` obtains the owner key from `TaskOwners.owner_of(task_id)` (plan X1; the registry receives the `TaskOwners` implementation at construction) and every pending confirmation records it (Requirement 19.1). `permission_request` and `confirmation_resolved` payloads published on the bus carry that `session_id` in demo mode (and `None` in local mode, plan X17, where all sockets receive them).

### Requirement 7: The single confirm endpoint and confirmation messages

**User Story:** As the user, I want one place where approvals are accepted, with strict validation, so that there is no side door.

#### Acceptance Criteria

1. Exactly one route handler resolves confirmations: `POST /api/task/confirm`, body `{confirmation_id, correlation_id, step_index, approved}`. No other route, WebSocket message or function reachable from the network resolves a confirmation.
2. The route requires a valid session, a valid CSRF header, a valid Origin, and role `dashboard`, `overlay` or `demo`.
3. `ConfirmationRegistry.resolve(confirmation_id, task_id, step_index, approved, session)` requires that `confirmation_id`, `task_id == correlation_id` and `step_index` all match one stored confirmation; if the `confirmation_id` is unknown, or the three ids do not match one confirmation, the route returns 404 `not_found`. A matching confirmation that is not resolvable returns 409 `conflict` with `details.reason`. A confirmation records its owner from `TaskOwners.owner_of(task_id)` at request time; in demo mode a confirmation whose recorded owner differs from the resolving session's `session_id` is 404 (never 403). In local mode the owner key is `None` for every session (plan X17), so the dashboard and the overlay may resolve each other's confirmations.
4. A successful call returns `200 {confirmation_id, outcome}` with `outcome` `approved` or `rejected`.
5. A second call for an already resolved confirmation returns 409 with `details.reason="already_resolved"`; it does not change the first outcome and does not create a second grant.
6. A call after expiry returns 409 with reason `expired`; after cancel or e-stop, 409 with reason `cancelled`; for a confirmation that exists but is not in `pending` for another cause, 409 with reason `not_pending`.
7. A call while e-stop is engaged returns 423 `estop_engaged` and resolves nothing. Order of checks: 401, 403, 422, 423, 404, 409.
8. A body that fails the schema (missing field, wrong type, negative `step_index`) returns 422 `invalid_request`.
9. Creating a pending confirmation publishes `EVT_CONFIRMATION_REQUESTED` with the `permission_request` payload `{confirmation_id, step_index, tool, preview, expires_at}`, `correlation_id` (the task id, for the envelope) and `session_id`; `ws_hub` turns it into `permission_request` (plan §7.4, §7.10). Per plan X18 the topic payload also carries `correlation_id`.
10. Resolving, expiring or cancelling a confirmation publishes `EVT_CONFIRMATION_RESOLVED` with `{confirmation_id, outcome}`, `correlation_id` and `session_id` (plan X18).
11. The `permission_request` and `confirmation_resolved` payloads never include `grant_id` or `action_hash`, and `session_id` is stripped by `ws_hub` before serialization.
12. The `grant_id` is delivered only to the awaiting Executor through `await_outcome` and the `request_confirmation` tool result, never through a REST response or WebSocket message. Plan §7.6 rule 6 assigns the rest of the hygiene: the Executor removes `grant_id` from `StepResult.data` before the result is stored in the plan (ai-orchestrator), and puts `approval_grant_id` and `grant_id` only into the `ToolInvocation` of the single call that uses them.
13. Approval and rejection are each written to the audit log with the role of the resolving session.
14. Security-side defence for plan §7.6 rule 6: the preview builder, the `context` sanitiser and every payload builder for `EVT_CONFIRMATION_REQUESTED`, `EVT_CONFIRMATION_RESOLVED` and security `EVT_ACTIVITY` strip any key named `grant_id` or `approval_grant_id` at any depth before the object is published or stored; a test feeds such keys into `bound_params`, `context` and activity data and asserts they appear in no published payload, preview, audit line or log record.

### Requirement 8: Explicit request_confirmation and no double prompting

**User Story:** As the user, I want to be asked once per sensitive action, so that approvals stay meaningful.

#### Acceptance Criteria

1. When a plan contains `request_confirmation{for_step: N}` before step N, the confirmation created for that step is the one whose grant is later presented by step N; the registry does not request a second confirmation for step N.
2. `request_confirmation` parameters are validated to contain only `for_step` and optional `reason`; a `preview` or any other key is rejected (`tool_exception`, `invalid_parameters`) and ignored for preview building.
3. The preview and `action_hash` for an explicit confirmation are built from `ToolInvocation.for_step_tool` and `for_step_parameters`, and the display context from `for_step_context`, which only the Executor sets for `request_confirmation` (plan §7.2, §7.6 rule 4). The `McpServer` handler forwards them to `ConfirmationRegistry.request(task_id, for_step, for_step_tool, for_step_parameters, for_step_context)` and never reads them. A `for_step_*` value on any other tool is ignored.
4. `SafetyGate.preflight` on step N returns `Execute` when the invocation already carries a `grant_id` (validity is checked only by `evaluate`), so the Executor does not request a second confirmation for step N. The gate recomputes the hash when step N runs (Requirement 5.7).
5. When no explicit `request_confirmation` step exists and `preflight` returns `NeedApproval`, the Executor requests one confirmation for that step with `context`; a test with fakes asserts exactly one `permission_request` per approval-required step in both flows.
6. A grant produced for step N is rejected by `consume_grant` for any other step index and any other task.
7. The preview context for the explicit flow travels only as `ToolInvocation.for_step_context` (plan §7.2), set by the Executor and forwarded by the `request_confirmation` handler to `ConfirmationRegistry.request(..., context)`. There is no other carrier, no staging call and no registry state for context outside the pending confirmation it belongs to. The context is display data only and is never part of `action_hash`; a test asserts that two requests differing only in `context` produce the same `action_hash`.

### Requirement 9: Voice and gesture can never approve

**User Story:** As the user, I want to be sure that speaking or an accidental pinch cannot approve a draft.

#### Acceptance Criteria

1. No code path in `backend/security/` or `main.py` calls `resolve` with `approved=true` from a `voice_event`, `control`, or `gesture_event` message; a test sends `voice_event` transcripts "yes", "confirm", "approve" and asserts no confirmation resolves and no grant exists.
2. `resolve` requires an authenticated `Session` object whose role is `dashboard`, `overlay` or `demo`; calling it with `None` or an invalid session raises and resolves nothing.
3. While any `ClickLock` reason is held, the lock reports `locked == true` so the cursor controller performs no OS click (verified here with a fake controller; the real controller is owned by gesture-engine).
4. In local mode a pending confirmation acquires `ClickLock("confirmation_pending")` on `request` and releases it on resolve, expiry or cancel.
5. Voice phrases matched as cancel ("stop", "cancel", "never mind") may cancel a task through `control.cancel_task`; they never approve.

### Requirement 10: ClickLock

**User Story:** As the user, I want clicks by gesture to be blocked while a consent dialog or approval is open.

#### Acceptance Criteria

1. `ClickLock.acquire(reason)` and `release(reason)` accept only the reasons `confirmation_pending`, `consent_dialog`, `estop`; any other reason raises `ValueError`.
2. The lock is reference counted per reason: `locked` is true while any reason has a count above zero; releasing a reason with count zero is a no-op and never goes negative.
3. Two pending confirmations hold `confirmation_pending` twice; the lock stays held until both are released.
4. `control{action:"ui_lock"}` acquires `consent_dialog` and `control{action:"ui_unlock"}` releases it; both are accepted from `dashboard` only (Requirement 4.4). The count is per session, and closing the WebSocket of a session that holds `consent_dialog` releases that session's holds.
5. `ClickLock` exposes `locked` and the set of held reasons, and publishes `EVT_CLICK_LOCK_CHANGED` `{locked, reasons}` on every change so `cursor_state.locked` can be derived by the vision module.
6. A fake cursor controller wired to `ClickLock` performs zero clicks while locked and one click when unlocked (AT-14, lock half).
7. In demo mode no hardware module exists: `ClickLock` state is kept in memory, `confirmation_pending` is not acquired, and `EVT_CLICK_LOCK_CHANGED` is not published (the approval click on the judge page is a trusted click on the page).

### Requirement 11: Emergency stop and cancellation

**User Story:** As the user, I want a stop that really stops everything and stays stopped until I reset it.

#### Acceptance Criteria

1. `EmergencyStop.engage(source, reason)` sets `engaged=true` with `since` and `source`, and is idempotent.
2. Engaging, in this order: calls `ConfirmationRegistry.cancel_all()`; publishes `EVT_TASK_CANCEL {task_id: None, all: true, reason: "estop", session_id: None}`; publishes `EVT_FUSION_CLEAR`; acquires `ClickLock("estop")` (once); sets `gesture_control_armed=false` and publishes `EVT_SETTINGS_CHANGED {key:"gesture_control_armed", value:false}`; publishes `EVT_ESTOP {engaged:true, source, since}`; publishes its `ModuleStatus` (`state="locked"`) on `EVT_MODULE_STATUS`; and publishes an `EVT_ACTIVITY{kind:"security", level:"warn"}` with a constant message. Security never publishes or broadcasts `whisp_state`; `PresenceController` derives Whisp `blocked` from `EVT_ESTOP`.
3. While engaged, `SafetyGate.preflight` and `evaluate` return `Deny("estop")` for every tool including `request_confirmation` and read tools.
4. While engaged, `POST /api/task/confirm` returns 423 `estop_engaged`, and `ConfirmationRegistry.request` raises rather than creating a confirmation.
5. E-stop persists until `POST /api/estop/reset` from a `dashboard` session; `overlay` and `demo` receive 403. Reset releases `ClickLock("estop")`, clears `engaged`, publishes `EVT_ESTOP {engaged:false, source, since}` and a `ModuleStatus` (`state="ready"`) on `EVT_MODULE_STATUS`. The route responds 200 `{engaged: false}` (plan X5).
6. Reset does not set `gesture_control_armed` back to true; re-arming is a separate `POST /api/settings` call from the dashboard, which is refused with 423 `estop_engaged` while e-stop is engaged (plan §7.3).
7. `POST /api/estop` and `control{action:"estop"}` are accepted from `dashboard` and `overlay`; `demo` receives 403 (REST) or a socket close with code 4403 (WS, plan X6). `POST /api/estop` responds 200 `{engaged, since, source}` (plan X5).
8. Engage and reset are audited with source and role.
9. `GET /api/status` includes `estop: {engaged, since, source}`.
10. Cancel (task) differs from e-stop as in plan §8.3. `POST /api/task/{id}/cancel` calls `cancel_for_task(id)`, publishes `EVT_TASK_CANCEL {task_id: id, all: false, reason: "cancel", session_id: <owner key of the sender>}` and returns 200 `{correlation_id, status}` (plan X5; `status` is the `TaskPlan.status` value `"cancelled"`, open item G12 in tasks.md). `control{action:"cancel_task"}` carries no id and publishes `EVT_TASK_CANCEL {task_id: None, all: false, reason: "cancel", session_id: <sender's session_id>}` (plan §7.10, routing paragraph; the owner key is `None` in local mode, X17), so the Orchestrator applies it to the single active task of that session; Security does no task-id resolution of its own. For this WebSocket path Security also cancels the pending confirmations whose recorded owner equals the sender's owner key (an internal registry helper over data the registry already holds). Neither path engages e-stop, sets `gesture_control_armed=false`, or holds `ClickLock("estop")`. In demo mode the payload never has `all: true`.
11. After cancel or e-stop, a later `POST /api/task/confirm` for the cancelled confirmation returns 409 `cancelled` (cancel) or 423 (while e-stop is engaged).
12. The single-active-task policy (plan §8.4) is not implemented here; Security exposes `EmergencyStop.engaged` for the orchestrator to read.
13. `EVT_ESTOP`, `EVT_FUSION_CLEAR` and `EVT_TASK_CANCEL` are the only way e-stop reaches other modules; Security imports none of them.

### Requirement 12: Privacy settings and consent

**User Story:** As the user, I want every data-sharing choice to start off and to change only when I choose it, in the dashboard (local) or on the judge page (demo).

#### Acceptance Criteria

1. Local mode: settings are persisted in `%LOCALAPPDATA%\WhispHand\settings.json` with fields and defaults from plan §7.9: `camera_enabled=true`, `mic_enabled=true`, `gesture_control_armed=false`, `wake_word_enabled=true`, `speech_mode="local_only"` (values `local_only|cloud_allowed`).
2. Consent flags are `transcripts_to_llm`, `email_content_to_llm`, `screenshot_crops_to_llm`, `cloud_speech`, all default `false`. `ConsentStore` exposes exactly the plan §7.6 signatures `get(flag, session_id=None) -> bool`, `state(session_id=None) -> ConsentState` (readable by any module) and `set(flag, value, session)` (callable only by Security routes). In local mode the store is global and `session_id` is ignored (owner key `None`, plan X17). In demo mode it is keyed by `session_id`, and a call with `session_id=None` returns all flags false (fail closed). Callers pass the task owner's session id explicitly; no ambient or task-scoped context supplies it.
3. A missing, empty or corrupt `settings.json` loads the defaults of 12.1 and 12.2 (all consents false) and does not crash.
4. `POST /api/settings/consent {flag, value}` accepts only the four flag names and a boolean; any other flag or type yields 422 `invalid_request`. Response `200` with the `ConsentState` of the calling session (plan X5).
5. `POST /api/settings` requires role `dashboard`, responds 200 with the full settings object (plan X5), and a `demo` session receives 403. `POST /api/settings/consent` lists the roles `dashboard` and `demo`; `overlay` receives 403 and the stored value is unchanged. The demo flag limit is in Requirement 19.4. `GET /api/settings` is readable by every role; for `demo` it returns the read-only default settings (Requirement 4.3).
6. Every consent change, including one that sets the same value again, writes an audit event with the flag name, new value, and session role, and no other data.
7. Local settings and consent are written atomically (write to a temporary file in the same directory, then replace) so a crash cannot leave a partial file.
8. If settings cannot be written, the route returns 503 `unavailable` and the in-memory value is not changed.
9. `GET /api/status` includes `consent` (current flags for the calling session), `settings` (plan X5) and `speech_mode`; the Security-owned fields are `estop`, `consent`, `settings` and the `security` module status, the rest of the body is assembled by the status aggregator (project-scaffold).
10. The settings path is resolved from `%LOCALAPPDATA%` and a test asserts the resolved path is not inside the repo root (AT-15, partial).
11. Setting `speech_mode="cloud_allowed"` is refused with 403 `forbidden` unless consent `cloud_speech` is true; `gesture_control_armed=true` is refused with 423 `estop_engaged` while e-stop is engaged (plan §7.3). Accepted setting changes publish `EVT_SETTINGS_CHANGED {key, value}`. A consent change, in both modes, publishes `EVT_SETTINGS_CHANGED {key: "consent.<flag>", value, session_id}` with `session_id` `None` in local mode (plan X18); `ws_hub` re-sends `system_status` (to the affected session in demo mode) on it (plan §7.4).
12. Demo mode reads and writes no `settings.json` and no file at all (Requirement 20.5).

### Requirement 13: EgressGuard

**User Story:** As the user, I want one choke point that refuses to let data leave unless I consented for that data kind.

#### Acceptance Criteria

1. `DataKind` enumerates exactly: `transcript_text`, `screen_target_metadata`, `email_content`, `screenshot_crop`, `camera_frame`, `audio`, `credentials`.
2. `EgressGuard.authorize(kinds, purpose, session_id=None)` (exactly the plan §7.6 signature) maps kinds to consent flags: `transcript_text` and `screen_target_metadata` require `transcripts_to_llm`; `email_content` requires `email_content_to_llm`; `screenshot_crop` requires `screenshot_crops_to_llm`. It reads consent with `ConsentStore.get(flag, session_id)`; the caller (`GeminiClient`) passes the task owner's session id explicitly.
3. `authorize` raises `EgressDenied` if any kind in the set lacks consent. `EgressDenied` maps to the `ErrorInfo` code `consent_required` (plan §7.6, §7.7) and names the missing flag; `authorize` returns `None` only if every kind is authorized.
4. `camera_frame`, `audio` and `credentials` are never authorized, whatever the consent state. `EgressDenied` for them maps to the `ErrorInfo` code `denied_forbidden`. The refusal of `audio` matches plan §7.8 rule 9: no audio leaves the machine from application code, and the `cloud_speech` flag governs only the browser's own recognition service.
5. An empty set of kinds raises `ValueError` (a caller must declare what it sends).
6. Each `authorize` call is audited with the kinds, the purpose string and the result, and never with content.
7. `GeminiClient` (ai-orchestrator spec) is the single caller of `authorize`; a structural test in this spec asserts that `authorize` is defined once, and a later spec's test asserts `GeminiClient` calls it before every request.
8. The backend rejects an incoming `voice_event` with `source == "speech_cloud"` when `cloud_speech` consent is false: the event is dropped, not forwarded to `voice_gateway` or any later stage, an `error` message with code `consent_required` is sent to the sender, and an audit event is written (AT-08, backend half). Only `dashboard` can send `voice_event` (Requirement 4.4).
9. A `voice_event` with `source` `speech_local` or `typed` is not blocked by this check.
10. The check for `transcripts_to_llm` ("required to run any task") belongs to the orchestrator, which reads it through `ConsentStore.get`.

### Requirement 14: Audit log

**User Story:** As the user, I want a record of security decisions that never contains my messages.

#### Acceptance Criteria

1. Local mode: audit events are appended as JSON lines to `%LOCALAPPDATA%\WhispHand\logs\security_audit.log`; the directory is created if missing. Demo mode: the same JSON lines are written to stdout and nowhere else (Requirement 20.5).
2. Each event has a timestamp, a `kind`, and only ids and hashes: `session_id`, `task_id`, `step_index`, `confirmation_id`, a truncated prefix of the `action_hash` (never the full digest), tool name, role, flag name, decision code. A grant id is never recorded (plan §7.6 rule 6): grant events (`grant_consumed`, `grant_denied`) identify the grant by its `confirmation_id` and the hash prefix. No client IP and no cookie-derived value is recorded.
3. Audit events never contain transcript text, email text, preview field values, `to`, `subject`, `body`, session cookies, CSRF tokens, launch tokens, the access code, or the Gemini key. A property test feeds random strings into every audited path and asserts none appears in the written line.
4. `AuditLog.record` rejects (raises `ValueError`) any field name outside an allowlist of field names. The allowlist contains neither `grant_id` nor `approval_grant_id`, so a grant id cannot be recorded even by mistake; a property test asserts that no audit line contains a generated grant id.
5. These kinds are recorded: `session_created`, `session_rejected`, `session_expired`, `session_ended`, `session_evicted`, `confirmation_requested`, `confirmation_approved`, `confirmation_rejected`, `confirmation_expired`, `confirmation_cancelled`, `grant_consumed`, `grant_denied`, `tool_denied`, `estop_engaged`, `estop_reset`, `task_cancelled`, `consent_changed`, `settings_changed`, `egress_authorized`, `egress_denied`, `cloud_speech_dropped`.
6. A failure to write the audit log does not allow a denied action to proceed, and does not turn a denial into an approval. For approvals, if the audit write fails the approval is rejected with 503 `unavailable` (fail closed).
7. The local audit log path is outside the repository tree (AT-15, partial).

### Requirement 15: Secrets

**User Story:** As the developer, I want the Gemini key to stay secret in both modes.

#### Acceptance Criteria

1. The Gemini key is read only through pydantic-settings (`.env` in local mode, the environment in demo mode); it is typed as `SecretStr` and its value never appears in `repr`, logs, error bodies, audit events, `/healthz`, `GET /api/status`, response headers, or WebSocket messages (plan §7.8 rule 11, §8.7 item 5).
2. `.env` is listed in `.gitignore`; a scan test (AT-15, partial) fails if any tracked file under the repo contains a string matching the key pattern from a fixture key, or a file named `.env` is tracked.
3. Canary test (AT-18, security part): a fake `GEMINI_API_KEY` value is set; every route and error path of the security surface, in both modes, runs with log capture; the value, and any substring of it of at least 8 characters, appears in no response body, no response header, no WebSocket message, no captured log record and no audit line.
4. No Gmail credential, cookie, or profile data is stored by security code.

### Requirement 16: Failure handling and fail-closed behaviour

**User Story:** As the user, I want failures to deny, not allow.

#### Acceptance Criteria

1. Every case in the Error Handling table of the design document has a test that asserts the listed status code or decision and the listed audit event.
2. After a process restart, `GET /api/task/{id}` for a previously pending task and `POST /api/task/confirm` with an old `confirmation_id` yield 404, and old cookies yield 401 because sessions are in memory.
3. If the system clock jumps (wall clock), session, confirmation and grant lifetimes are unaffected because they use the monotonic clock; a test with a fake clock covers a forward jump and a backward jump.
4. An internal exception inside `evaluate` never yields `Execute`: it yields `Deny("denied_grant_invalid")` for approval-required tools. For other tools it yields `Deny("tool_exception")`. Interim rule (gap G3): plan §7.6 defines no generic deny code for this case.

### Requirement 17: Structural guarantees (AT-04)

**User Story:** As a reviewer, I want tests that fail if a second confirmation path or an ungated tool path is introduced.

#### Acceptance Criteria

1. A structural test parses all `backend/**/*.py` and asserts exactly one class definition named `ConfirmationRegistry` and that it is in `backend/security/confirmation.py`.
2. The same test asserts exactly one FastAPI route registered with path `/api/task/confirm` and method POST, and that no other route or WebSocket handler calls `ConfirmationRegistry.resolve`.
3. The test asserts that `consume_grant` is called only from `SafetyGate.evaluate` (and tests), by static search of call sites.
4. The test asserts that no name in `backend/` is defined or registered as a tool matching `send` or `delete` variants and that the policy table has exactly seven entries.
5. Using an `McpServer` fake whose `call_tool` calls `SafetyGate.evaluate` and then a recording tool handler, a Hypothesis property asserts that no handler is invoked for an approval-required tool without a valid grant (AT-04, property half).
6. The `McpServer`-to-gate wiring on the real `McpServer` is verified by the execution-layer spec; this spec names that test as a dependency.
7. The structural test also asserts that no module under `backend/security/` publishes or references the `whisp_state` message type or `EVT_` constants outside the closed set of plan §7.10, and that `backend/security/` imports no module under `vision/`, `voice/`, `execution/`, `llm/` or `orchestrator/`.

### Requirement 18: Demo session issuance and lifetime

**User Story:** As a judge, I want to open the public demo without installing anything or signing in, and as the operator I want those anonymous sessions bounded and abuse resistant.

#### Acceptance Criteria

1. Schedule: P2 (Fri 13 and Sat 14 Nov) defines only the `issue_demo_session` interface and the `DemoLimiter` result types and uses a fake limiter; the implementation of this requirement and of Requirements 20.1 to 20.4 and 18.10 is done in P4 on Wed 18 Nov (plan §12.2). `SessionManager.issue_demo_session(origin, client_ip, access_code=None)` exists in demo mode only (in local mode it raises) and returns a `Session` with role `demo`, a fresh uuid4-hex `session_id`, a 256-bit random cookie secret and a per-session CSRF token.
2. `POST /api/session` in demo mode accepts body `{}` or, when `DEMO_ACCESS_CODE` is set, `{access_code}`; any other body shape is 422 `invalid_request`. It requires a valid `Origin` (in `ALLOWED_ORIGINS`) and a valid `Host` (in `ALLOWED_HOSTS`) and no CSRF or cookie. It returns `{csrf_token, role: "demo", expires_at}`. `expires_at` is the unix time in seconds (plan X4) of the absolute expiry; enforcement uses the monotonic clock and the idle expiry of 18.6 may come earlier.
3. The cookie is set with `HttpOnly; SameSite=Strict; Secure; Path=/` (plan §7.11). The `Secure` flag is asserted by a test for demo mode and its absence is asserted for local mode.
4. When `DEMO_ACCESS_CODE` is set, a missing or wrong code is 401 `unauthenticated`, no cookie, `session_rejected` audited, compared in constant time; when it is unset, a supplied code is ignored.
5. Before creating a session, `issue_demo_session` calls `DemoLimiter.check_session_issue(client_ip)` (owned by demo-mode; Security depends only on this interface, `Allowed | Limited{status, code, retry_after_s}` with `status` 429 or 503 and `code` `rate_limited` or `unavailable`, plan X2). `Limited` yields the response with that `status` and `code`, a `Retry-After` header when `retry_after_s` is not `None`, no session and no cookie. The limiter is called with `client_ip(request)` (Requirement 20.3).
6. Demo session lifetime: idle `DEMO_SESSION_IDLE_MIN` (30) and absolute `DEMO_SESSION_MAX_MIN` (120), evaluated on the injected monotonic clock; an expired session yields 401. Successful authenticated requests refresh the idle timer; rejected ones do not.
7. The session store holds at most `DEMO_MAX_SESSIONS` (200) sessions. Issuing a session when the store is full first evicts expired sessions, then the session with the oldest `last_seen`; an evicted session behaves as expired (401) and goes through the purge path of 18.8. Issuance never fails because the store is full.
8. `DELETE /api/session` (204, plan X5), idle or absolute expiry, and eviction end a demo session by: closing its sockets, cancelling the pending confirmations owned by the session, deleting its consent and socket records, and calling each hook registered through `SessionManager.register_purge_hook(fn(session_id))` (plan X1) with the `session_id`. demo-mode registers `DemoStore.purge`, which deletes the session's tasks and mock drafts and cancels its active task (plan §7.3, §7.10, §8.7 item 8); Security does not publish `EVT_TASK_CANCEL` on purge. A hook that raises is logged without content and does not stop the others.
9. Demo sessions never receive a launch token and cannot exchange one; launch-token routes and issuance are not reachable in demo mode, and `issue_demo_session` is not reachable in local mode.
10. For `POST /api/task` in demo mode Security supplies the route dependency `admit_task(request, session)` (plan X18). It runs after authentication, role and CSRF and before body validation (plan X2), and calls `DemoLimiter.check_task(session.session_id, client_ip(request))`. `Limited{status, code, retry_after_s}` is returned as that `status` and `code` with `Retry-After` when `retry_after_s` is not `None`; the request then reaches neither `submit_typed` nor Gemini. In local mode the dependency is a no-op. The limiter itself, its windows and its check order are owned by demo-mode (plan X2); P2 tests use a fake limiter.

### Requirement 19: Demo isolation, role limits and per-session consent

**User Story:** As a judge or operator, I want each anonymous visitor to see and approve only their own work, with no access to local controls.

#### Acceptance Criteria

1. Ownership uses the `TaskOwners` protocol of plan X1 (`core/types.py`: `register(task_id, session_id)`, `owner_of(task_id)`, `forget(task_id)`), implemented by the orchestrator's TaskManager, which registers each task at creation and forgets it at the end. Security only calls `owner_of`; it defines no registrar and no ownership table. The `ConfirmationRegistry` and the route guards receive the `TaskOwners` implementation at construction (a fake in P2). Local mode uses the owner key `None` (plan X17). Every pending confirmation records the owner key and carries it as `session_id` on its bus payloads.
2. In demo mode, reading (`GET /api/task/{id}`), confirming (`POST /api/task/confirm`) or cancelling (`POST /api/task/{id}/cancel`) a task or confirmation whose `TaskOwners.owner_of(task_id)` differs from the caller's `session_id`, or that does not exist, returns 404 `not_found` and changes nothing. The status is never 403 and the body does not reveal whether the id exists. Security exposes this check as the route guard `require_task_owner(session, task_id)`, which the orchestrator's `GET /api/task/{id}` route uses as its dependency; in local mode it passes (the handler's own lookup decides unknown ids).
3. A demo session cannot call `POST /api/settings`, `POST /api/estop`, `POST /api/estop/reset` or `POST /api/browser/setup` (403 `forbidden`), cannot open `/ws/camera`, cannot subscribe to `cursor_state` or `camera`, and cannot send `voice_event`, `voice_status`, `wake`, `dismiss`, `ui_lock`, `ui_unlock`, `subscribe` or `estop` over WebSocket (socket closed with 4403, Requirement 4). It may read `GET /api/status`, `GET /api/settings` and `GET /api/browser/status` with the demo-safe values of Requirement 4.3.
4. `POST /api/settings/consent` from a demo session accepts only `transcripts_to_llm` and `email_content_to_llm` (403 `forbidden` for the other two flags) and applies to that session only. `ConsentStore` is per session in demo mode and global in local mode. A new demo session starts with all flags false. Another session's flags never change and are never readable. `GET /api/status` for a demo session returns its own `consent` only.
5. Demo consent is held in memory, is dropped with the session, and produces a `consent_changed` audit event. A consent change publishes `EVT_SETTINGS_CHANGED {key: "consent.<flag>", value, session_id}` with the demo session's id (Requirement 12.11); `ws_hub` routes the resulting `system_status` only to that session.
6. `control.cancel_task` from a demo session publishes `EVT_TASK_CANCEL {task_id: None, all: false, reason: "cancel", session_id: <that session>}` (Requirement 11.10). The Orchestrator applies it only to that session's active task, so it can never reach another session's task. In demo mode `all` is never true.
7. Every `EVT_CONFIRMATION_REQUESTED`, `EVT_CONFIRMATION_RESOLVED` and security `EVT_ACTIVITY` payload published for a demo task carries the owner `session_id`; a payload that would lack one is not published (plan §7.4 drops it).
8. In demo mode, `GET /api/status` omits other sessions' data by construction: it contains no per-session information except the caller's own `consent`.
9. The demo role never reaches a route outside the matrix of Requirement 4.3, for any generated method, path and body.

### Requirement 20: Demo hardening: headers, client IP, exemptions and logging

**User Story:** As the operator, I want the public service to send safe headers, to identify clients correctly behind Cloud Run and to write nothing to disk.

#### Acceptance Criteria

1. In demo mode Security supplies the response-header middleware only, applied through the hook provided by `project-scaffold` (`core/security_port.py`, plan §3.10; its exact interface is not in the plan, open item G11). Static mounts and the disabling of `/docs`, `/redoc` and `/openapi.json` are owned by project-scaffold (plan X7). Headers on every response, verbatim from plan X8: `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`, `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. The policy allows no inline script or style and no third-party scripts, fonts or analytics (plan §8.7 item 9, X8). A test compares the header value to the plan X8 string.
2. The `Secure` cookie flag and the CSP are applied only in demo mode; local mode adds `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer` only.
3. Security exposes `client_ip(request)` exactly as plan §7.6 rule 7: split `X-Forwarded-For` on commas, trim, and take the entry at position `len − TRUSTED_PROXY_HOPS` (hop count 1 = the last entry, added by the nearest trusted proxy); if the header is absent or shorter than the hop count, use the socket peer address; if neither is available return `"unknown"`. In local mode `TRUSTED_PROXY_HOPS` does not apply (plan §7.11) and the function returns the socket peer address without reading the header. A client-supplied header position is never trusted, so entries a client prepends do not change the result. The deployment spec verifies the rule on the real service (plan §7.6 rule 7, R15).
4. `GET /healthz` is exempt from the cookie, Host and Origin checks and `POST /api/session` from the cookie requirement (Requirement 2.7, 2.9; plan X7). Static GETs need only the Host allowlist and carry the headers of 20.1.
5. Demo mode writes no file: no `settings.json`, no audit file, no log file. The audit log writes structured JSON lines of ids and hashes to stdout only.
6. No log or audit line in either mode contains transcript text, email text, cookies, tokens, access codes, client IPs or the Gemini key.

### Requirement 21: Event bus use and WebSocket control routing

**User Story:** As a maintainer, I want Security to talk to other modules only through the closed topic set and a fixed routing table, so that no hidden coupling exists.

#### Acceptance Criteria

1. Security publishes only these topics of plan §7.10: `EVT_TASK_CANCEL`, `EVT_FUSION_CLEAR`, `EVT_ESTOP`, `EVT_CLICK_LOCK_CHANGED`, `EVT_SETTINGS_CHANGED`, `EVT_CONFIRMATION_REQUESTED`, `EVT_CONFIRMATION_RESOLVED`, `EVT_MODULE_STATUS` (module `security`) and `EVT_ACTIVITY`. It consumes no topic. No placeholder or new topic is introduced.
2. Payloads (plan §7.10, X18): `EVT_TASK_CANCEL {task_id: str|None, all: bool, reason: "cancel"|"estop", session_id: str|None}`; `EVT_FUSION_CLEAR` none; `EVT_ESTOP {engaged, source, since}`; `EVT_CLICK_LOCK_CHANGED {locked, reasons}`; `EVT_SETTINGS_CHANGED {key, value}` (consent changes: `{key: "consent.<flag>", value, session_id}`); confirmation topics as in Requirement 7.9 and 7.10, including `correlation_id` and `session_id`. Security is a producer of `EVT_TASK_CANCEL` for `control.cancel_task`, the REST cancel and e-stop only; session purge is published by the demo store and the Whisp dismiss by presence (plan §7.10).
3. Routing of WebSocket `control` messages, after the role check of Requirement 4.4 and the e-stop rules: `wake` and `dismiss` go to `voice_gateway`; `cancel_task` publishes `EVT_TASK_CANCEL {task_id: None, all: false, reason: "cancel", session_id: <sender>}` (Requirement 11.10); `estop` calls `EmergencyStop.engage(source="ws", ...)`; `ui_lock` and `ui_unlock` go to `ClickLock`; `subscribe` goes to `ws_hub`, which applies the `topics` values `cursor_state` and `camera`.
4. `control.cancel_task` carries no id and applies to the single active task of the sending session (local: the single active task); the Orchestrator does the resolution from the `session_id` in the payload.
5. `ui_lock` and `ui_unlock` carry reason `consent_dialog`; a `control` message with any other reason is malformed and closes the socket with code 1007 (plan X6) with no effect.
6. Security never sends a WebSocket message itself; every outbound message reaches clients through the bus and `ws_hub`, the only sender (plan §3.10). Direct replies to a sender (the `error` message of Requirement 13.8; socket closes of Requirements 3 and 4.4 are performed by the handshake code) are passed to `ws_hub`.
7. Security never emits `whisp_state`. A structural test (Requirement 17.7) enforces this.
