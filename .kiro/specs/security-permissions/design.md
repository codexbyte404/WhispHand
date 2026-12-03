# Design Document

## Overview

This design implements phase P2 (`security-permissions`) of `docs/architecture-plan.md` (v2.1, "the plan"), Fri 13 Nov to Sat 14 Nov 2026, prerequisite P1. The plan is authoritative. Models and contracts are referenced as "plan §x"; only the subset needed is restated. Python modules: `backend/security/{session,permissions,confirmation,estop,click_lock,privacy,audit}.py` (models in `security/models.py`, plan X14) plus the security parts of `backend/main.py`. Schedule (plan §12.2): P2 on Fri 13 and Sat 14 Nov builds everything except demo session issuance; P2 defines the issuance interface and uses a fake `DemoLimiter`. Issuance, the limiter wiring, `client_ip`, `admit_task` and the response-header middleware are done in P4 on Wed 18 Nov; the deploy verification is Thu 19 Nov. Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST.

Design principles:
1. Decisions are deterministic code, never a model (plan D10).
2. Fail closed: any unknown, expired, mismatched or erroring case denies.
3. One owner: one `ConfirmationRegistry`, one confirm route, one `consume_grant` call site (plan §7.8 rule 6).
4. Time is injected (monotonic clock) so lifetimes are testable and immune to wall-clock jumps.
5. Security never imports Executor, McpServer, GeminiClient, ws_hub senders or vision/voice/execution modules. They call Security. Security talks outward only through the closed event-bus topics of plan §7.10 and the interfaces of `core/security_port.py`.
6. One safety core, two modes (`WHISPHAND_MODE`, plan §2.4, §7.11): the gate, registry, grants and hash binding are identical in `local` and `demo`; only session issuance, role matrix, consent scope, audit sink and response headers differ.
7. Security is not the Whisp state owner: `PresenceController` is the only emitter of `whisp_state`.

Residual risk: malware running as the same Windows user is out of scope (plan §8.1); demo residual risks per plan §8.7 item 11.

## Architecture

```
 local: launcher ──issue_launch_token(role)──► SessionManager ◄── POST /api/session {launch_token}
 demo : judge page ── POST /api/session {} ───► SessionManager.issue_demo_session ──► DemoLimiter.check_session_issue (demo-mode)
                                             │ verify(request|ws)  (Host, Origin, cookie, role, CSRF)
                                             │ TaskOwners.owner_of (TaskManager, plan X1)   purge hooks (demo-mode DemoStore.purge)
                                             ▼
   routes in main.py ─► ConfirmationRegistry ◄── request/await_outcome ── Executor (ai-orchestrator, fake here)
        │                    │  consume_grant
        │                    ▼
        │               SafetyGate.evaluate ◄── McpServer.call_tool (execution-layer, fake here)
        │               SafetyGate.preflight ◄── Executor
        ├─► EmergencyStop ─► registry.cancel_all, ClickLock(estop), bus: EVT_TASK_CANCEL, EVT_FUSION_CLEAR, EVT_ESTOP
        ├─► ClickLock ──► bus: EVT_CLICK_LOCK_CHANGED ◄── cursor controller reads .locked (gesture-engine, fake here)
        ├─► PrivacyStore + ConsentStore (settings.json local | per-session memory demo) ─► EgressGuard ◄── GeminiClient
        └─► AuditLog (file local | stdout demo)
```

Module dependency rule inside the package: `audit` and `click_lock` are leaves; `privacy` uses `audit`; `confirmation` uses `audit`, `click_lock`, `estop` (read), `TaskOwners` (`core/types.py`, read only, injected) and the event bus; `estop` uses `confirmation`, `click_lock`, `privacy`, `audit` (circularity avoided by `EmergencyStop` receiving the registry as a constructor argument); `permissions` uses `confirmation` and `estop`; `session` uses `audit` only (plus the injected `DemoLimiter` interface).

### Event bus use (plan §7.10, closed set)

Security publishes only these topics, never `whisp_state` and never a placeholder name. Security consumes none.

| Constant | When | Payload |
|---|---|---|
| `EVT_TASK_CANCEL` | REST cancel, WS `control.cancel_task`, e-stop | `{task_id: str\|None, all: bool, reason: "cancel"\|"estop", session_id: str\|None}` (plan §7.10). E-stop sends `{None, true, "estop", None}`; REST cancel sends `{id, false, "cancel", <owner key>}`; `control.cancel_task` sends `{None, false, "cancel", <sender session_id>}` (local: `None`). Session purge is published by the demo store and Whisp dismiss by presence, not by Security |
| `EVT_FUSION_CLEAR` | e-stop engage | none |
| `EVT_ESTOP` | engage, reset | `{engaged, source, since}` |
| `EVT_CLICK_LOCK_CHANGED` | any lock count change (local only) | `{locked, reasons}` |
| `EVT_SETTINGS_CHANGED` | setting change, e-stop disarm, consent change (both modes) | `{key, value}`; consent: `{key: "consent.<flag>", value, session_id}` with `session_id` `None` in local mode (plan X18) |
| `EVT_CONFIRMATION_REQUESTED` | `request` | `permission_request` payload `{confirmation_id, step_index, tool, preview, expires_at}` + `correlation_id` + `session_id`; `expires_at` unix seconds (X4); passed through the grant-key sanitiser |
| `EVT_CONFIRMATION_RESOLVED` | resolve, expire, cancel | `{confirmation_id, outcome}` + `correlation_id` + `session_id` (plan X18); passed through the grant-key sanitiser |
| `EVT_MODULE_STATUS` | start, engage, reset | `{module: "security", ModuleStatus}` (`ready`, or `locked` with detail `estop`) |
| `EVT_ACTIVITY` | security events | `{kind: "security", level, message}` + `session_id` (demo) + optional `correlation_id`; constant messages only |

`PresenceController` derives Whisp `blocked` and `confirming` from `EVT_ESTOP` and `EVT_CONFIRMATION_*`; Security does not duplicate that.

### Where Security sits relative to input

`POST /api/task` and typed dashboard commands go through `core/input_router.submit_typed` (plan §2.4, owned by ai-orchestrator). Security supplies the route dependencies (cookie, CSRF, Origin, role `dashboard`/`demo`, and in demo mode `admit_task(request, session)` which calls `DemoLimiter.check_task(session_id, client_ip)` after authentication and before body validation, plan X2, X18); the e-stop 423 and the length limit (plan X19) run in `submit_typed`. Speech `voice_event` messages arrive on the WebSocket, pass the role and cloud-consent checks here, then reach `voice_gateway` and `input_router.submit_voice`.

## Components and Interfaces

### SessionManager (`session.py`)

```
# local mode
issue_launch_token(role: "dashboard"|"overlay") -> str      # secrets.token_bytes(32) -> urlsafe; in-memory dict token -> (role, issued_at)
exchange(token, origin) -> Session | raises Unauthenticated  # pop-on-use under a lock; checks TTL 60 s
# demo mode
issue_demo_session(origin, client_ip, access_code=None) -> Session   # role "demo"; interface in P2, implemented in P4 (Wed 18 Nov); see Demo mode section
# both
verify(request|ws) -> Session                               # cookie lookup, absolute and idle expiry, Host, Origin
require_csrf(request, session)                              # constant-time compare of X-WhispHand-CSRF
require_role(session, allowed: set[str])                    # 403 forbidden
require_task_owner(session, task_id)                        # demo: TaskOwners.owner_of(task_id) must equal session.session_id, else 404; local: passes
end(session, reason)                                        # sockets closed, pending confirmations cancelled, consent dropped, purge hooks (demo)
register_purge_hook(fn: Callable[[session_id], None])       # plan X1; registered by demo-mode (DemoStore.purge); runs on DELETE, idle/absolute expiry, eviction
Session { session_id (uuid4 hex), role, csrf_token, cookie_secret, created_at, last_seen, absolute_ttl_s, idle_ttl_s }   # monotonic times
```

Constants: `LAUNCH_TOKEN_TTL_S=60`, `SESSION_ABSOLUTE_TTL_S=43200`, `SESSION_IDLE_TTL_S=7200`, `WS_HELLO_TIMEOUT_S=3`. Demo lifetimes come from config (`DEMO_SESSION_IDLE_MIN=30`, `DEMO_SESSION_MAX_MIN=120`, `DEMO_MAX_SESSIONS=200`, `DEMO_MAX_WS_PER_SESSION=2`, plan §7.11). The `session_id` is an identifier; the cookie value is an independent 256-bit secret, never logged and never used as an id.

Request pipeline order (middleware plus dependencies): Host check (403) -> Origin check (403) -> session cookie (401) -> role (403) -> CSRF on mutations (403) -> schema (422) -> state checks (423 e-stop) -> ownership and id lookup (404) -> conflict (409) -> handler. Rejected requests do not refresh the idle timer. In demo mode `admit_task` (limiter, 429/503) runs after the role and CSRF checks and before schema validation on `POST /api/task`. Exempt from the cookie: `POST /api/session` and `GET /healthz`. `/healthz` is exempt from cookie, Host and Origin checks; static GETs need only the Host allowlist (plan X7). Static mounts are project-scaffold's.

Cookie: name chosen by implementation, `HttpOnly`, `SameSite=Strict`, `Path=/`, plus `Secure` in demo mode. CORS: `allow_origins` = explicit list, `allow_credentials=True`, `allow_headers` includes `X-WhispHand-CSRF` and `Content-Type`.

Host and Origin lists:

| | local | demo |
|---|---|---|
| Host | `127.0.0.1:<port>`, `localhost:<port>` | any entry of `ALLOWED_HOSTS` (case-insensitive) |
| Origin | served origin, `http://localhost:5173` in dev | any entry of `ALLOWED_ORIGINS` |
| Startup check | `BIND_HOST == 127.0.0.1` else abort | `ALLOWED_HOSTS` and `ALLOWED_ORIGINS` non-empty else abort |

#### Role permission matrix (plan §7.3, §7.4, §8.1, §8.7)

| Capability | dashboard | overlay | demo |
|---|---|---|---|
| `POST /api/session`, `GET /healthz` | no session needed | no session needed | no session needed |
| `DELETE /api/session` | yes | yes | yes |
| `POST /api/task` | yes | no (403) | yes |
| `GET /api/status` | yes | yes | yes (demo-safe: own consent only, no other session's data) |
| `GET /api/task/{id}` | yes | yes | own task only, else 404 |
| `POST /api/task/confirm` | yes | yes | own task only, else 404 |
| `POST /api/task/{id}/cancel` | yes | yes | own task only, else 404 |
| `POST /api/estop` | yes | yes | no (403) |
| `POST /api/estop/reset` | yes | no (403) | no (403) |
| `GET /api/settings` | yes | yes | yes (read-only default settings) |
| `POST /api/settings` | yes | no (403) | no (403) |
| `POST /api/settings/consent` | yes (4 flags) | no (403) | yes, `transcripts_to_llm` and `email_content_to_llm` only (403 for the others), session scoped |
| `GET /api/browser/status` | yes | yes | yes (`not_initialized`) |
| `POST /api/browser/setup` | yes | no (403) | no (403) |
| `/ws/events` | yes | yes | yes (max 2 sockets) |
| `/ws/camera` + `control.subscribe` | yes | no | no |
| WS `voice_event`, `voice_status` | yes | no | no |
| WS `control`: `wake`, `dismiss`, `ui_lock`, `ui_unlock`, `subscribe` | yes | no | no |
| WS `control`: `cancel_task` | yes | yes | yes (own active task) |
| WS `control`: `estop` | yes | yes | no |
| WS `hello`, `ping`/`pong` | yes | yes | yes |

A role violation on a WebSocket (message type or `control` action outside the role's set) closes the socket with code 4403 and performs no action (plan X6). Roles are checked before any routing. The `/api/browser/*` handlers belong to execution-layer; Security supplies only the role dependency of this table.

#### WebSocket handshake

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    C->>S: GET /ws/events (Cookie, Origin, Host)
    alt no valid session cookie
        S-->>C: close 4401
    else Origin or Host not allowed, or wrong channel for role
        S-->>C: close 4403
    else demo socket cap reached
        S-->>C: close 1008
    else valid
        S-->>C: accept (socket bound to session_id)
        C->>S: hello {csrf_token, role} (within 3 s)
        alt hello valid
            S-->>C: replay and broadcasts start (ws_hub)
        else timeout, or first message is not hello
            S-->>C: close 4401
        else wrong csrf or wrong role in hello
            S-->>C: close 4403
        end
    end
    Note over C,S: later: malformed frame -> 1007; message or control action not allowed for the role -> 4403
```

#### WebSocket `control` routing (plan §7.4, §7.10)

```
on control(action, reason?, topics?) from socket of session s:
    role check (matrix above) -> close 4403 if not allowed; malformed (e.g. ui_lock reason != "consent_dialog") -> close 1007
    wake | dismiss        -> voice_gateway.handle_control(action, session=s)
    cancel_task           -> owner = s.session_id (demo) | None (local, X17)            # message carries no id
                             registry.cancel_pending_for_owner(owner)                   # internal helper over the registry's own records
                             audit task_cancelled
                             bus.publish(EVT_TASK_CANCEL, {task_id: None, all: False, reason: "cancel", session_id: owner})
    estop                 -> EmergencyStop.engage(source="ws", reason)
    ui_lock | ui_unlock   -> ClickLock.acquire/release("consent_dialog", session=s)   # reason must be "consent_dialog"
    subscribe             -> ws_hub.subscribe(socket, topics)                       # "cursor_state" | "camera"
```

The Orchestrator resolves `task_id: None` with `session_id` to that owner key's single active task (plan §7.10, X3); Security does no task-id lookup. Because `session_id` is the sender's own, a demo session can never cancel another session's task, and `all` is never true in demo mode.

### SafetyGate (`permissions.py`)

```
POLICY: dict[str, ToolPolicy]        # exactly 7 entries
ToolPolicy { risk: "read"|"write", sensitive: bool, approval_required: bool }

get_active_window     read   no
get_screen_context    read   no
open_application      write  no
search_browser        write  no
read_email            read   sensitive, no approval
create_email_draft    write  approval_required = True
request_confirmation  read   no   (is the confirmation)

def is_forbidden(name): n = lower(name) with "_", "-", " " removed; return "send" in n or "delete" in n
                         # applied before the policy lookup; no registered tool name matches

def preflight(inv) -> Decision:                      # pure
    if estop.engaged:                 return Deny("estop")
    if is_forbidden(inv.tool):        return Deny("denied_forbidden")
    p = POLICY.get(inv.tool)
    if p is None:                     return Deny("denied_unknown_tool")
    if p.approval_required and inv.grant_id is None: return NeedApproval("approval_required")
    return Execute

def evaluate(inv) -> Decision:                       # only caller: McpServer.call_tool
    d = checks_without_grant_shortcut(inv)           # estop, forbidden, unknown re-applied
    if d is Deny: audit; return d
    if POLICY[inv.tool].approval_required:
        pg = inv.parameters.get("approval_grant_id")
        if pg is not None and pg != inv.grant_id: return Deny("denied_grant_invalid")
        h = action_hash(inv.parameters)              # recomputed from the REAL parameters of step N
        if inv.grant_id is None or not registry.consume_grant(inv.grant_id, inv.task_id, inv.step_index, h):
            return Deny("denied_grant_invalid")
    return Execute
```

Decision types: `Execute`, `NeedApproval(reason)`, `Deny(code)`. Deny codes are plan §7.7 codes: `estop`, `denied_forbidden`, `denied_unknown_tool`, `denied_grant_invalid`. `Deny("estop")` maps to HTTP 423 `estop_engaged` when surfaced on a route. `evaluate` wraps its body in a try/except: an exception yields `Deny("denied_grant_invalid")` for approval-required tools and `Deny("tool_exception")` for others (interim rule, gap G3). Because the preview and the execution parameters both hash the same four keys, any difference between what the user saw (bound from `for_step_parameters`) and what step N executes is `denied_grant_invalid`.

McpServer-facing interface (built day 1, consumed by execution-layer in P2): `evaluate(inv)` and `preflight(inv)` signatures above, the `Decision` types, and a `FakeMcpServer` in `conftest.py`. The real `McpServer.call_tool` wiring is tested by execution-layer.

### ConfirmationRegistry (`confirmation.py`)

The only registry class. State is a dict of `PendingConfirmation` (plan §7.2) each with an internal `owner` (the owner key, from `TaskOwners.owner_of` at request time), a dict of grants (each remembering its `confirmation_id`), and an `asyncio.Event` per confirmation, all guarded by one lock (cancel paths from the event bus may arrive from threads and go through `call_soon_threadsafe`). The registry is constructed with the `TaskOwners` implementation (a fake in P2; the TaskManager later).

```
request(task_id, step_index, tool, bound_params, context=None) -> PendingConfirmation    # emits EVT_CONFIRMATION_REQUESTED
    if estop.engaged: raise EstopEngaged
    if not POLICY[tool].approval_required: raise ValueError        # tool result: tool_exception / invalid_parameters
    if existing pending for (task_id, step_index): return it
    ctx = sanitise(context)                                        # display data only; grant_id / approval_grant_id keys stripped at any depth; strings length-capped
    preview = build_preview(tool, bound_params, ctx)               # internal, no caller-supplied preview
    h = action_hash(bound_params)
    owner = TaskOwners.owner_of(task_id)                           # demo: session id; local: None (X17)
    store; click_lock.acquire("confirmation_pending") (local only); audit; publish (payload through the grant-key sanitiser)
await_outcome(confirmation_id) -> ConfirmationOutcome              # waits for event or expiry (120 s) -> "expired"
resolve(confirmation_id, task_id, step_index, approved, session) -> Resolved | Stale(reason)
cancel_for_task(task_id); cancel_all()
cancel_pending_for_owner(owner)                                    # internal helper for WS control.cancel_task and session end; not a plan interface
consume_grant(grant_id, task_id, step_index, action_hash) -> bool  # single use
```

`resolve` rules: `session` must be an authenticated `Session` with role in {dashboard, overlay, demo}; otherwise it raises. If `confirmation_id` is unknown, or `task_id` or `step_index` differ from the stored values, or (demo) the stored owner differs from `session.session_id`: `Stale("unknown")`, route 404 (never 403). Status not `pending` -> `Stale(reason)` with `approved|rejected` -> `already_resolved`, `expired` -> `expired`, `cancelled` -> `cancelled`, any other -> `not_pending`; route 409. Pending but past `expires_at` -> mark `expired`, `Stale("expired")`. Otherwise set status, release one `confirmation_pending` lock (local), publish `EVT_CONFIRMATION_RESOLVED`, audit; on approval create grant `{grant_id, action_hash, task_id, step_index, expires_at = now + 120, used=False}`.

Action hash (plan §7.6 decision, not a gap):

```
action_hash(params) = sha256( json.dumps({"to": params["to"], "subject": params["subject"],
                                           "body": params["body"], "reply_to_thread_id": params["reply_to_thread_id"]},
                                          sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8") ).hexdigest()
```

`approval_grant_id` and `context` are not part of the hash. Missing keys are a `ValueError`; `reply_to_thread_id` None serializes as JSON `null`.

`consume_grant`: under the lock, find grant; return false unless it exists, is unused, not expired, and task, step and hash all equal; set `used=True`; audit `grant_consumed`; return true. `grant_consumed` and `grant_denied` audit lines carry the grant's `confirmation_id` and a truncated hash prefix, never the grant id (plan §7.6 rule 6). A mismatch is audited as `grant_denied` and leaves the grant unused (a wrong-hash attempt cannot burn the user's approval, and cannot use it either).

Preview builder `build_preview(tool, params, ctx)`:
- `create_email_draft` is the only approval-required tool: `ConfirmationPreview{kind:"email_draft", title:"Save email draft (not sent)", fields:{to, subject, body, in_reply_to}, identified_email, warnings}`. `in_reply_to` and `identified_email` come from `ctx` (`{sender, subject}` taken from parsed headers in code, plan §8.6.4), each string length-capped and rendered as plain text. Title text is a constant. The `kind="generic"` value in the plan model is unused today. `fields` has exactly the keys `to`, `subject`, `body`, `in_reply_to`, so no other key of `bound_params` (including `approval_grant_id`) can reach a preview; the `grant_key_sanitiser` (one function, used by the preview builder, the context sanitiser and every bus payload builder of `confirmation.py`, `estop.py` and the security `EVT_ACTIVITY` helper) strips any key named `grant_id` or `approval_grant_id` at any depth before an object is stored or published.
- Warnings: `missing recipient` when `to == ""`; `suspicious_content` when the body (or the Executor-reported `EmailContent.flags.suspicious` carried in `ctx`) matches a small heuristic list (URL shorteners, "password", "wire transfer", "gift card", "verify your account", "urgent"). Advisory only.

Explicit confirmation flow (plan §7.6 rules 2 to 4):

1. The Executor binds step N's parameters (`$ref`s resolved) and invokes step N-1 `request_confirmation{for_step: N}` through `McpServer.call_tool` with `inv.for_step_tool`, `inv.for_step_parameters` and `inv.for_step_context = {identified_email?, in_reply_to?}` set (only the Executor sets them; plan §7.2). There is no other context carrier.
2. `McpServer.call_tool` -> `SafetyGate.evaluate` (read tool, `Execute`) -> handler -> `registry.request(inv.task_id, for_step, inv.for_step_tool, inv.for_step_parameters, inv.for_step_context)` then `await_outcome`; the handler forwards the `for_step_*` values and never reads them itself. The tool result `{confirmation_id, outcome, grant_id?}` goes to the Executor, which keeps the grant in memory and removes `grant_id` from `StepResult.data` before the result is stored in the plan (plan §7.6 rule 6; orchestrator-owned).
3. The Executor passes the `grant_id` (and `approval_grant_id`) only in the `ToolInvocation` of step N's single call; `preflight` returns `Execute`; `evaluate` recomputes the hash from the real parameters of step N and consumes the grant. A mismatch is `denied_grant_invalid`.
4. If there is no explicit step and `preflight` returns `NeedApproval`, the Executor calls `request(..., context)` and `await_outcome` itself, once.

### EmergencyStop (`estop.py`)

```
engage(source: str, reason: str|None): idempotent
    engaged=True; since=now; source=source
    registry.cancel_all()
    bus.publish(EVT_TASK_CANCEL, {task_id: None, all: True, reason: "estop", session_id: None}); bus.publish(EVT_FUSION_CLEAR)
    click_lock.acquire("estop") (once)
    privacy.set_setting("gesture_control_armed", False)   # publishes EVT_SETTINGS_CHANGED {key, value}
    bus.publish(EVT_ESTOP, {engaged: True, source, since})
    bus.publish(EVT_MODULE_STATUS, {module: "security", state: "locked", detail: "estop"}); activity; audit
    # no whisp_state: PresenceController derives "blocked" from EVT_ESTOP
reset(session): require role dashboard; engaged=False; click_lock.release("estop")
    bus.publish(EVT_ESTOP, {engaged: False, source, since}); EVT_MODULE_STATUS ready; audit
```

Cancel vs e-stop (plan §8.3):

| Aspect | Cancel task | Emergency stop |
|---|---|---|
| Entry | `POST /api/task/{id}/cancel` (200 `{correlation_id, status}`), WS `control.cancel_task`, local stop phrases (browser sends `cancel_task`) | `POST /api/estop`, WS `control.estop`, "emergency stop" phrase, red button, `Ctrl+Alt+X` |
| Scope | one task (the session's single active task) | all tasks and confirmations |
| Confirmations | `cancel_for_task(id)` (REST), `cancel_pending_for_owner(owner)` (WS) | `cancel_all()` |
| Bus | `EVT_TASK_CANCEL{id\|None, false, "cancel", session_id}` | `EVT_TASK_CANCEL{None, true, "estop", None}`, `EVT_FUSION_CLEAR`, `EVT_ESTOP` |
| Fusion buffers | untouched | cleared via `EVT_FUSION_CLEAR` |
| ClickLock(estop) | no | held |
| `gesture_control_armed` | unchanged | set to false |
| Gate | unchanged | `Deny("estop")` for all tools (423) |
| Persistence | ends when task ends | until `POST /api/estop/reset` (dashboard); re-arm is a separate `POST /api/settings` |
| Roles | dashboard, overlay, demo (own task) | dashboard, overlay (demo: 403) |

Cancellation of the running task step itself (cooperative cancel token) is owned by the orchestrator, which consumes `EVT_TASK_CANCEL`.

### ClickLock (`click_lock.py`)

```
acquire(reason, session=None) / release(reason, session=None)    # reasons: confirmation_pending, consent_dialog, estop; counts per reason
locked: bool                            # any count > 0
reasons: set[str]
on_change -> bus.publish(EVT_CLICK_LOCK_CHANGED, {locked, reasons})        # local mode only
```
`consent_dialog` holds are tracked per session id so a closed WebSocket releases them (`release_all_for_session`). The cursor controller (gesture-engine) reads `locked` before every OS click; movement is unaffected. In demo mode the object exists with in-memory counts, `confirmation_pending` is not acquired and nothing is published (there is no cursor controller and no hardware module).

### Privacy, ConsentStore and EgressGuard (`privacy.py`)

```
PrivacyStore: load() -> Settings (defaults on missing/corrupt), set_setting(name, value), apply_policy(name, value)
Settings (plan §7.9): camera_enabled=True, mic_enabled=True, gesture_control_armed=False, wake_word_enabled=True,
                      speech_mode="local_only"|"cloud_allowed"
                      # speech_mode="cloud_allowed" refused (forbidden) unless cloud_speech consent; gesture_control_armed=true refused (estop_engaged) while e-stop engaged
ConsentStore (plan §7.6):
    get(flag, session_id=None) -> bool          # readable by any module. Local: global, session_id ignored. Demo: keyed by session_id; None -> False (fail closed)
    state(session_id=None) -> ConsentState      # callers pass the task owner's session id explicitly; no ambient context
    set(flag, value, session)                   # only Security routes call it; audits consent_changed; publishes EVT_SETTINGS_CHANGED {key: "consent.<flag>", value, session_id} (X18); local: persist; demo: in-memory per session
    purge(session_id)                           # demo: dropped with the session (called by SessionManager.end)
atomic write (local): temp file in same directory, os.replace
DataKind: transcript_text, screen_target_metadata, email_content, screenshot_crop, camera_frame, audio, credentials
KIND_TO_FLAG = { transcript_text: transcripts_to_llm, screen_target_metadata: transcripts_to_llm,
                 email_content: email_content_to_llm, screenshot_crop: screenshot_crops_to_llm }
NEVER = { camera_frame, audio, credentials }
authorize(kinds, purpose, session_id=None):                # exactly plan §7.6; flags read with ConsentStore.get(flag, session_id)
    empty -> ValueError
    any NEVER -> raise EgressDenied(code="denied_forbidden")
    any missing flag -> raise EgressDenied(code="consent_required", flag=...)
```

`audio` is never authorized by `EgressGuard` because application code never sends audio (plan §7.8 rule 9). The `cloud_speech` flag governs the browser's own recognition service and is enforced by the voice-engine frontend and by the backend check on `voice_event.source == "speech_cloud"` (drop, `error{code:"consent_required"}` to the sender via `ws_hub`, audit `cloud_speech_dropped`). In demo mode only `transcripts_to_llm` and `email_content_to_llm` can ever be true; the other two stay false because a demo session cannot set them.

### AuditLog (`audit.py`)

```
record(kind, **ids)   # allowlisted keys: session_id, task_id, step_index, confirmation_id, hash_prefix, tool, role,
                      #   flag, value, decision, kinds, purpose, source, reason_code
                      # no grant_id or approval_grant_id key exists in the allowlist (plan §7.6 rule 6); hash_prefix is a truncated action_hash
                      # any other key -> ValueError. String values pass through a length cap; kinds are enum names.
sink: local  -> %LOCALAPPDATA%\WhispHand\logs\security_audit.log, JSON lines, append, UTF-8
      demo   -> one JSON line per event on stdout; no file is opened, no IP, no cookie-derived value
```
`purpose` is a constant identifier chosen by the caller from a fixed set, not free text. The sink is chosen by `WHISPHAND_MODE` at construction; a test asserts that demo mode opens no file.

### Demo mode (plan §7.11, §8.7)

Same gate, registry, grants and hash binding as local mode. Differences owned here:

**Schedule.** P2 (Fri 13 and Sat 14 Nov) defines the `issue_demo_session` interface and the `DemoLimiter` result types (`Allowed`, `Limited{status, code, retry_after_s}`) and tests the demo-role guards, ownership checks and per-session consent with a fake limiter and test-created demo sessions. The pseudocode below (issuance, lifetime and store, `client_ip`, headers, `admit_task`, WebSocket cap) is implemented in P4 on Wed 18 Nov, wired to the real `DemoLimiter` of demo-mode (plan §12.2); Thu 19 Nov verifies it on the first deploy.

**Session issuance.**

```
issue_demo_session(origin, client_ip, access_code=None) -> Session        # demo mode only
    require origin in ALLOWED_ORIGINS                                     # Host already checked by middleware
    if DEMO_ACCESS_CODE set and not constant_time_equal(access_code, DEMO_ACCESS_CODE): reject 401, audit session_rejected
    r = DemoLimiter.check_session_issue(client_ip)                        # interface owned by demo-mode
    if r is Limited: reject r.status / r.code (429 rate_limited | 503 unavailable), Retry-After = r.retry_after_s if not None
    evict if len(store) >= DEMO_MAX_SESSIONS: expired first, then oldest last_seen (purge path)
    create Session(role="demo", session_id=uuid4().hex, cookie_secret=256 bits, csrf_token=256 bits)
    audit session_created; return Session
POST /api/session  body {} | {access_code}  -> 200 {csrf_token, role:"demo", expires_at}     # expires_at = unix seconds (X4) of the absolute expiry
    Set-Cookie: <name>=<secret>; HttpOnly; SameSite=Strict; Secure; Path=/
```

**Lifetime and store.** Idle `DEMO_SESSION_IDLE_MIN` (30), absolute `DEMO_SESSION_MAX_MIN` (120), monotonic clock. A background sweep is not needed: expiry is evaluated on `verify`, on issuance and on a periodic call by the status aggregator tick if one exists; expired sessions are removed lazily and on eviction. The store is a dict capped at `DEMO_MAX_SESSIONS` (200).

**End, expiry and eviction path (`end(session, reason)`).** Close sockets; `registry.cancel_pending_for_owner(session_id)` (the session's pending confirmations); `ConsentStore.purge(session_id)`; then call each hook registered with `SessionManager.register_purge_hook(fn(session_id))` (plan X1) so demo-mode's `DemoStore.purge` deletes the session's tasks and mock drafts and cancels its active task (`DELETE /api/session` per plan §7.3, §8.7 item 8). Security does not publish `EVT_TASK_CANCEL` on purge (plan §7.10: the demo store does). Hook exceptions are caught and do not stop other hooks or the session end.

**Ownership.** Security defines no ownership table and no registrar. It uses the plan's `TaskOwners` protocol (`core/types.py`, plan X1: `register(task_id, session_id)`, `owner_of(task_id)`, `forget(task_id)`), implemented by the orchestrator's `TaskManager`. `ConfirmationRegistry` and the route guards receive the implementation at construction (a `FakeTaskOwners` in P2) and call only `owner_of(task_id)`. The registry records the owner key on each pending confirmation at `request` time. Local mode uses the owner key `None` (plan X17).

```
require_task_owner(session, task_id)       # route guard; used by Security's routes and by the orchestrator's GET /api/task/{id}
    demo:  if TaskOwners.owner_of(task_id) != session.session_id: raise NotFound   # also for unknown ids
    local: pass                                                                     # the handler's own lookup decides unknown ids
```
Any read, confirm or cancel on another session's id yields 404 `not_found` with a body identical to an unknown id (no existence oracle). Hub routing per session is implemented by `ws_hub` from the `session_id` that Security attaches to its payloads and binds to sockets (plan §7.4).

**Consent.** `ConsentStore` is keyed by `session_id` in demo mode and global in local mode (`session_id` ignored, plan X17). A demo session may set only `transcripts_to_llm` and `email_content_to_llm`. Never persisted in demo mode. Every change publishes `EVT_SETTINGS_CHANGED {key: "consent.<flag>", value, session_id}` (plan X18), which makes `ws_hub` re-send `system_status` to the affected session. Readers (`EgressGuard`, the orchestrator) pass the task owner's session id explicitly. `GET /api/status` for a demo session returns its own `consent`.

**Client IP.**

```
client_ip(request):
    local: return transport peer address                       # X-Forwarded-For ignored
    demo:  parts = [p.strip() for p in header "X-Forwarded-For".split(",")]     # header absent -> []
           if len(parts) >= TRUSTED_PROXY_HOPS: return parts[len(parts) - TRUSTED_PROXY_HOPS]
           return transport peer address, or "unknown" if there is none         # plan §7.6 rule 7
```
With `TRUSTED_PROXY_HOPS=1` (Cloud Run front end, verified at first deploy, plan R15) the right-most entry is the one appended by the trusted proxy. Entries a client prepends cannot change the result. The IP is passed to `DemoLimiter` and is never logged or audited.

**Response headers (plan §8.7 item 9, X8).** Security supplies the middleware only, applied through the hook of `core/security_port.py` (its interface is not in the plan, open item G11). Static mounts and the disabling of `/docs`, `/redoc` and `/openapi.json` in demo mode belong to project-scaffold (plan X7). `/healthz` is exempt from the cookie, Host and Origin checks; static GETs need only the Host allowlist (plan X7).

| Header | Value (verbatim from plan X8) |
|---|---|
| `Content-Security-Policy` | `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'` |
| `X-Content-Type-Options` | `nosniff` |
| `Referrer-Policy` | `no-referrer` |

No inline script or style, no third-party scripts, fonts or analytics. A test compares the CSP value to the plan X8 string. Local mode sets only `nosniff` and `no-referrer`.

**Interaction with other modules.** `POST /api/task` in demo mode: Security authenticates and authorizes (role `demo`), `DemoLimiter.check_task` and `submit_typed` are called by demo-mode and ai-orchestrator. Security's e-stop is never engaged in demo (no route reaches it) but the gate still checks it.

### Routes in `main.py` (security parts)

| Route | Roles | Behaviour |
|---|---|---|
| `POST /api/session` | none (local: `{launch_token}`; demo: `{}` or `{access_code}`) | exchange or issue, set cookie, `{csrf_token, role, expires_at}` |
| `DELETE /api/session` | any | end session, purge path; 204 no body (plan X5) |
| `GET /healthz` | none | `{status, mode, version}` (owned by scaffold; Security only exempts it) |
| `POST /api/task/confirm` | dashboard, overlay, demo | only resolve path; 200 `{confirmation_id, outcome}`, 404, 409 (reason), 403, 422, 423 |
| `POST /api/task/{id}/cancel` | dashboard, overlay, demo (owner) | `cancel_for_task` + `EVT_TASK_CANCEL`; 200 `{correlation_id, status}` (plan X5; the `status` value is open item G12) |
| `POST /api/estop` | dashboard, overlay | `engage("api", ...)`; 200 `{engaged, since, source}` (plan X5) |
| `POST /api/estop/reset` | dashboard | `reset`; 200 `{engaged: false}` (plan X5) |
| `GET /api/settings` | dashboard, overlay, demo | settings object; for `demo` the read-only defaults (plan §7.3) |
| `POST /api/settings` | dashboard | partial settings change; 200 full settings object (plan X5). Body shape is not in the plan (open item G6) |
| `POST /api/settings/consent` | dashboard, demo (2 flags) | consent flag; 200 `ConsentState` of the caller (plan X5); `demo` limited to `transcripts_to_llm` and `email_content_to_llm` |
| `GET /api/status` (security fields) | any | `estop`, `consent` (caller's), `settings`, `speech_mode`, `modules.security`; for `demo` demo-safe values (plan §7.3) |
| WS `/ws/events`, `/ws/camera` | per matrix | handshake and `control` routing |
`POST /api/task`, `GET /api/task/{id}`, `GET /api/browser/status` and `POST /api/browser/setup` are owned by other specs (the `/api/browser/*` handlers by execution-layer). This spec supplies only their authentication, role and ownership dependencies; `GET /api/browser/status` is readable by every role and a demo session gets the demo-safe value `not_initialized`.

HTTP error codes (plan §7.3, closed set): `unauthenticated` 401, `forbidden` 403, `not_found` 404, `conflict` 409 (`details.reason`), `invalid_request` 422, `estop_engaged` 423, `rate_limited` 429, `unavailable` 503. Task and tool failures use plan §7.7 codes.

### Confirmation sequence (Demo C approval, AT-06 security half)

```mermaid
sequenceDiagram
    participant E as Executor (fake here)
    participant G as SafetyGate
    participant R as ConfirmationRegistry
    participant B as Event bus / ws_hub
    participant U as User session (dashboard, overlay or owning demo session)
    participant M as McpServer.call_tool (fake here)
    E->>M: call_tool(request_confirmation, for_step_tool, for_step_parameters, for_step_context)
    M->>G: evaluate (read tool) -> Execute
    M->>R: request(task, N, tool, for_step_parameters, for_step_context)
    R->>B: EVT_CONFIRMATION_REQUESTED (preview built by Security, session_id) + ClickLock (local)
    M->>R: await_outcome(id)
    U->>R: POST /api/task/confirm {ids, approved:true} (cookie + CSRF)
    R->>B: EVT_CONFIRMATION_RESOLVED
    R-->>M: ConfirmationOutcome(approved, grant_id)
    M-->>E: {confirmation_id, outcome, grant_id}
    E->>M: call_tool(create_email_draft, grant_id)
    M->>G: evaluate(inv)
    G->>R: consume_grant(grant, task, N, action_hash(real params))
    R-->>G: true (once)
    G-->>M: Execute
```

## Data Models

Security models reuse plan §7.2 unchanged: `ToolInvocation` (including `for_step_tool`, `for_step_parameters`, `for_step_context`), `ToolResult`, `ErrorInfo`, `ConfirmationPreview`, `PendingConfirmation`, `ConfirmationOutcome`, `ModuleStatus`, `ConsentState`. Added internal types (no plan definition, internal to `backend/security/`):

```
Decision = Execute | NeedApproval(reason: str) | Deny(code: str)
Resolved { confirmation_id, outcome: "approved"|"rejected" }
Stale    { reason: "unknown"|"already_resolved"|"expired"|"cancelled"|"not_pending" }
Grant    { grant_id, task_id, step_index, action_hash, expires_at, used: bool }
Session  { session_id, role: "dashboard"|"overlay"|"demo", csrf_token, cookie_secret, created_at, last_seen, absolute_ttl_s, idle_ttl_s }
ToolPolicy { risk: "read"|"write", sensitive: bool, approval_required: bool }
EgressDenied { code: "consent_required"|"denied_forbidden", flag: str|None }
```
`Stale("unknown")` maps to 404; others map to 409 with `details.reason`. Internally each pending confirmation also stores `owner_session_id`.

HTTP error body: `{"error": {"code": str, "message": str, "details"?: object}}` (plan §7.3).

## Correctness Properties

### Property 1: Forbidden tools never execute
For any invocation whose tool name is `send_email`, `delete_email`, or any case, separator or suffix variant containing send or delete, with any parameters, grant id, approval state, and e-stop state, `preflight` and `evaluate` never return `Execute`, and the decision is `Deny("denied_forbidden")` when e-stop is not engaged.
**Validates: Requirements 5.4, 5.8, 17.4**

### Property 2: Unknown tools are denied
For any tool name not in the policy table and not forbidden, both functions return `Deny("denied_unknown_tool")`.
**Validates: Requirements 5.5, 5.8**

### Property 3: Grants are single use
For any approved confirmation, among N sequential or concurrent `consume_grant` calls with matching arguments, exactly one returns true. After a true result, `evaluate` with the same grant returns `Deny("denied_grant_invalid")`.
**Validates: Requirements 6.11, 6.12, 5.7**

### Property 4: Grants are bound to hash, task and step
For any grant and any `(task_id', step_index', action_hash')` differing from the bound triple in at least one component, `consume_grant` returns false and `evaluate` returns `Deny("denied_grant_invalid")`. A one-character change in `to`, `subject`, `body` or `reply_to_thread_id` between the previewed `for_step_parameters` and the executed parameters changes the hash and is denied. Changing `approval_grant_id` or the display `context` alone does not change the hash.
**Validates: Requirements 5.7, 6.3, 6.4, 6.5, 6.10, 6.11, 8.4, 8.6**

### Property 5: Approval-required tools never execute without a valid grant
For any sequence of generated operations (request, resolve approved or rejected, cancel, expire via clock advance, e-stop, reset, consume, call_tool with random grant ids), a recording tool handler behind a fake `McpServer.call_tool` for `create_email_draft` runs only when the call consumed a grant that was approved, unexpired, unused and bound to that call's hash, task and step.
**Validates: Requirements 5.7, 5.8, 17.5**

### Property 6: Approval is impossible without an authenticated session
For any request to `POST /api/task/confirm` that lacks a session cookie, carries an expired or unknown cookie, lacks or has a wrong CSRF header, has a disallowed Origin or Host, or comes from a role outside {dashboard, overlay, demo}, the response is 401 or 403 and no confirmation changes state and no grant exists. No WebSocket message type can resolve a confirmation.
**Validates: Requirements 1.8, 2.5, 2.7, 7.1, 7.2, 9.1, 9.2**

### Property 7: E-stop denies everything and leaves nothing pending
After `engage`, for any invocation of any tool name, `preflight` and `evaluate` return `Deny("estop")`; the registry has no pending confirmation; no unused grant is consumable; `ClickLock.locked` is true (local); confirm returns 423. `EVT_ESTOP`, `EVT_TASK_CANCEL{None, true, "estop"}` and `EVT_FUSION_CLEAR` are published, and no `whisp_state` is. After `reset`, `ClickLock("estop")` is released and `gesture_control_armed` remains false.
**Validates: Requirements 5.3, 11.2, 11.3, 11.4, 11.5, 11.6, 21.1**

### Property 8: Voice and control messages never approve
For any generated WebSocket message of any type or payload (including transcripts "yes", "confirm", "approve"), the set of resolved confirmations is unchanged.
**Validates: Requirements 9.1, 7.1**

### Property 9: Preview is built from bound parameters only
For any bound parameters and any additional adversarial inputs (extra keys, a supplied `preview` dictionary, title or warnings), the preview `fields` equal the bound parameters exactly, the title is a constant, and no caller argument influences them. `body` appears in full. The `context` affects only `in_reply_to` and `identified_email`, as plain length-capped text.
**Validates: Requirements 6.5, 6.6, 8.2, 8.3**

### Property 10: Lifetimes follow the monotonic clock
For any sequence of clock advances, a confirmation unresolved after 120 s is `expired`; a grant unused 120 s after approval fails `consume_grant`; local sessions expire at 12 h absolute or 2 h idle; demo sessions at 120 min absolute or 30 min idle; wall-clock jumps change nothing.
**Validates: Requirements 1.9, 6.9, 6.10, 6.17, 16.3, 18.6**

### Property 11: Launch tokens are single use and short lived
For any token, the first exchange before 60 s succeeds, any later exchange fails, and any exchange at or after 60 s fails. Tokens are 32 random bytes and distinct across issues.
**Validates: Requirements 1.1, 1.2, 1.3, 1.6**

### Property 12: ClickLock reference counting
For any interleaving of `acquire` and `release` over the three reasons, `locked` equals "some reason has a positive count", counts never go negative, and any other reason raises `ValueError`.
**Validates: Requirements 10.1, 10.2, 10.3**

### Property 13: Confirmation pending holds the lock
For any number of concurrent pending confirmations in local mode, `ClickLock.locked` is true until each has been resolved, expired or cancelled; a fake cursor controller performs no click while locked.
**Validates: Requirements 9.3, 9.4, 10.6**

### Property 14: EgressGuard consent mapping
For any subset of kinds and any consent state, `authorize` succeeds iff the subset is non-empty, contains none of `camera_frame`, `audio`, `credentials`, and each kind's mapped consent flag is true. A missing flag yields `EgressDenied(consent_required)`; a never-authorized kind yields `EgressDenied(denied_forbidden)`.
**Validates: Requirements 13.2, 13.3, 13.4, 13.5**

### Property 15: Cloud speech events are dropped without consent
For any `voice_event` with `source == "speech_cloud"` and `cloud_speech == false`, nothing is forwarded to `voice_gateway` and `error{consent_required}` is returned. With `source` of `speech_local` or `typed` the event is forwarded.
**Validates: Requirements 13.8, 13.9**

### Property 16: Audit log never contains message text or secrets
For any random strings used as transcript, email body, subject, recipient, cookie, CSRF token, launch token, access code, client IP and API key pushed through every audited path in both modes, no written line contains any of them, and every key in a written line is in the allowlist. A generated `grant_id` (and `approval_grant_id`) fed into `bound_params`, `context` and activity data appears in no audit line, log record, preview, or payload published for `EVT_CONFIRMATION_REQUESTED`, `EVT_CONFIRMATION_RESOLVED` or security `EVT_ACTIVITY` (plan §7.6 rule 6); `AuditLog.record` raises `ValueError` for a `grant_id` key.
**Validates: Requirements 7.14, 14.2, 14.3, 14.4, 15.1, 20.6**

### Property 17: Role matrix enforcement
For every (role, route) pair, the response is allowed or 403 exactly as in the role matrix; for `overlay`, consent and settings values are unchanged after any attempt.
**Validates: Requirements 4.1, 4.2, 4.3, 12.5**

### Property 18: Resolve is exactly-once under replay
For any number of repeated or concurrent `POST /api/task/confirm` calls for one confirmation, exactly one returns 200, the rest return 409 `already_resolved`, and at most one grant exists.
**Validates: Requirements 7.5, 6.12**

### Property 19: Default consent state
For any settings file content (missing, empty, random bytes, valid JSON with missing keys), loading never raises and unspecified consent flags are false and `gesture_control_armed` is false. A new demo session starts with all flags false.
**Validates: Requirements 12.1, 12.2, 12.3, 19.4**

### Property 20: Structural uniqueness
The code base has one `ConfirmationRegistry` class, one POST `/api/task/confirm` route, one `consume_grant` caller (`SafetyGate.evaluate`), a policy table of exactly seven tools with no send or delete name, and no `whisp_state` or unlisted `EVT_` reference under `backend/security/`.
**Validates: Requirements 6.1, 7.1, 17.1, 17.2, 17.3, 17.4, 17.7**

### Property 21: Session isolation
For any interleaving of operations by two or more demo sessions (issue session, create task, request confirmation, resolve, cancel, read task, set consent, end session), an operation by session A on a task, confirmation or consent owned by session B returns 404 (or has no effect for consent), never 403, with a body identical to the unknown-id case; B's state, grants and consent are unchanged; and no bus payload published for B's task carries A's `session_id`.
**Validates: Requirements 19.1, 19.2, 19.4, 19.6, 19.7, 7.3**

### Property 22: Demo role never reaches a forbidden route
For any generated HTTP method, path (from the route table plus random paths) and body, a demo session request either matches an allowed entry of Requirement 4.3 or yields 403/404/405/422 with no state change; in particular `/api/estop`, `/api/estop/reset`, `/api/settings`, `/api/browser/*`, `/ws/camera`, and consent for the flags `screenshot_crops_to_llm` and `cloud_speech` never succeed. Over WebSocket, any message type or `control` action outside the demo set closes the socket with 4403 and has no effect.
**Validates: Requirements 4.3, 4.4, 19.3, 19.9**

### Property 23: Gemini key canary
For any fake `GEMINI_API_KEY` value (including values with regex-significant characters), after driving every security route, error path, WebSocket handshake and audit path in both modes, the value and any 8-character substring of it appear in no response body, response header, WebSocket message, captured log record, or audit line.
**Validates: Requirements 15.1, 15.3, 20.6**

### Property 24: Demo issuance and caps
For any sequence of issue requests: the cookie always carries `HttpOnly`, `SameSite=Strict` and `Secure`; a `Limited` limiter result never creates a session; the store never exceeds `DEMO_MAX_SESSIONS` and an evicted session is rejected with 401; a session never has more than `DEMO_MAX_WS_PER_SESSION` sockets; `DELETE /api/session` invokes every purge hook once and the same cookie then yields 401.
**Validates: Requirements 18.3, 18.5, 18.7, 18.8, 3.8**

### Property 25: Client IP trusts only the configured hops
For any `X-Forwarded-For` value and any prefix a client prepends to it, `client_ip` in demo mode returns the entry `TRUSTED_PROXY_HOPS` from the right, or the peer address when the list is too short or invalid; in local mode it ignores the header.
**Validates: Requirements 20.3**

## Error Handling

All rows fail closed. "Audit" is the audit event kind (Requirement 14.5).

| Situation | Response or decision | Audit | Notes |
|---|---|---|---|
| No cookie, unknown cookie, expired session (local 12 h or 2 h idle; demo 120 or 30 min) | 401 `unauthenticated` | `session_expired` (if known) | Evaluated before role and CSRF |
| Bad Host | 403 `forbidden` | `session_rejected` | Before routing |
| Bad or missing Origin on a mutation | 403 `forbidden` | `session_rejected` | |
| Missing or wrong CSRF | 403 `forbidden` | `session_rejected` | Action not performed |
| Wrong role (overlay on consent, settings, reset, setup; demo on estop, reset, settings, browser, other consent flags) | 403 `forbidden` | `session_rejected` with role | State unchanged |
| Launch token unknown, expired or reused | 401 `unauthenticated` | `session_rejected` | No cookie set |
| Demo `POST /api/session` wrong or missing access code | 401 `unauthenticated` | `session_rejected` | No cookie |
| Demo `POST /api/session` limited by `DemoLimiter` | 429 `rate_limited` + `Retry-After` | `session_rejected` | No session, no cookie |
| Demo `POST /api/session` bad body | 422 `invalid_request` | none | |
| Demo store full | oldest idle evicted, issuance proceeds | `session_evicted` | Evicted session then 401 |
| Another session's task or confirmation, or unknown id (demo) | 404 `not_found` | none | Never 403, identical body |
| WS `hello` missing after 3 s, or first message not `hello` | close 4401 | `session_rejected` | |
| WS `hello` with wrong CSRF or wrong role | close 4403 | `session_rejected` | |
| WS malformed frame (not JSON, not the envelope, `control` `ui_lock`/`ui_unlock` with another reason) | close 1007 | none | No forwarding |
| WS upgrade over `DEMO_MAX_WS_PER_SESSION`, or demo/overlay on `/ws/camera` | socket closed with 1008 (cap) or 4403 (role/channel) before any message is delivered (plan X6) | `session_rejected` | |
| WS message not allowed for the role | socket closed with 4403 (plan X6) | none | No forwarding, no action |
| Replayed confirm (already resolved) | 409 `conflict`, `reason: already_resolved` | none beyond first | No second grant |
| Confirm after task cancel | 409 `conflict`, `reason: cancelled` | | |
| Confirm after e-stop | 423 `estop_engaged` | | Registry already cancelled by e-stop |
| Confirm after expiry (>120 s) | 409 `conflict`, `reason: expired` | `confirmation_expired` (once) | |
| Confirm with unknown id, or ids that do not match one confirmation | 404 `not_found` | | |
| Confirm body invalid | 422 `invalid_request` | | |
| Grant reuse | `Deny("denied_grant_invalid")` | `grant_denied` | |
| Hash mismatch (parameters changed after preview or approval) | `Deny("denied_grant_invalid")`, grant remains unused | `grant_denied` | Executor reports `denied_grant_invalid` |
| Grant expired (>120 s after approval) | `Deny("denied_grant_invalid")` | `grant_denied` | |
| Confirmation timeout (120 s) | outcome `expired`; step ends with `approval_expired` (Executor) | `confirmation_expired` | ClickLock released (local) |
| Reject | outcome `rejected`; Executor reports `approval_rejected` | `confirmation_rejected` | |
| `request` for a tool without approval | `ValueError`; tool result `tool_exception`, `invalid_parameters` | none | |
| Restart with pending confirmations | All lost. Old ids give 404; old grants are denied; sessions invalid (401) | none | In-memory by design |
| Clock skew (wall clock jump) | No effect; monotonic clock | none | Tested with fake clock |
| Forbidden tool name | `Deny("denied_forbidden")` | `tool_denied` | |
| Unknown tool | `Deny("denied_unknown_tool")` | `tool_denied` | |
| E-stop engaged, any tool | `Deny("estop")` (423 `estop_engaged` on routes) | `tool_denied` | |
| `speech_cloud` event without consent | drop + `error{consent_required}` | `cloud_speech_dropped` | |
| Egress without consent | `EgressDenied` -> `consent_required` | `egress_denied` | |
| Egress of camera, audio or credentials | `EgressDenied` -> `denied_forbidden` | `egress_denied` | |
| `settings.json` unreadable or corrupt | defaults (all consent false) | none | Local only |
| `settings.json` unwritable | 503 `unavailable`; in-memory value unchanged | none | Local only |
| Audit write failure on an approval | 503 `unavailable`, approval not recorded | none | Fails closed; denials still deny |
| Purge hook raises on session end | other hooks still run; session still ended | `session_ended` | No content logged |
| Internal exception in gate | deny, never `Execute` (`denied_grant_invalid` for approval tools, `tool_exception` otherwise; gap G3) | `tool_denied` | |

## Testing Strategy

CI uses mocks only: no network, camera, Gemini or real Gmail (plan §11.2). Stack: pytest, pytest-asyncio, Hypothesis, FastAPI `TestClient` and its websocket test client, an injectable fake monotonic clock, `tmp_path` for settings and audit paths (via an env override of the base directory), `capsys`/`caplog` for the demo stdout audit sink, and these fakes: `FakeExecutor` (drives `preflight`, `request` with `context`, `await_outcome`, and `for_step_context` on `request_confirmation`), `FakeTaskOwners` (implements the plan X1 `TaskOwners` protocol), `FakeMcpServer` (`call_tool` -> `evaluate` -> recording handler), `FakeCursorController` (counts clicks, reads `ClickLock`), `FakeBus` (records published events and asserts the topic is in the closed set), `FakeHub` (records messages), `FakeDemoLimiter` (`Allowed | Limited(retry_after)`), and a recording purge hook. Tests run with `WHISPHAND_MODE` set to `local` and to `demo` through a fixture.

Tests by acceptance test:

| AT | Tests |
|---|---|
| AT-04 | structural test (one class, one route, one `consume_grant` call site, seven-tool policy, no `whisp_state`); Properties 1, 2, 3, 4, 5, 20 |
| AT-05 local | no cookie 401; bad Origin, Host, CSRF 403; overlay consent 403; WS no hello closes 4401; Properties 6, 17 |
| AT-05 demo | anonymous session issue (body `{}`, access code case); `Secure` cookie flag asserted (and absent in local); role matrix for `demo`; cross-session 404; per-session consent (flag set in A not visible in B; two-flag limit); CSRF required; Origin and Host allowlist from `ALLOWED_ORIGINS`/`ALLOWED_HOSTS`; WS `hello` timeout, wrong CSRF, socket cap; Properties 21, 22, 24, 25 |
| AT-06 (security half) | hash mismatch denied; preview has full body; `context` never in hash |
| AT-07 (security half) | gate denies send names (Property 1) |
| AT-08 (backend half) | `speech_cloud` dropped without consent (Property 15) |
| AT-09 (security half) | cancel cancels confirmations and publishes `EVT_TASK_CANCEL`; e-stop cancels all, denies tools, holds lock, disarms, publishes `EVT_ESTOP`, no `whisp_state` (Property 7) |
| AT-14 (lock half) | fake cursor controller makes no click while confirmation pending (Property 13) |
| AT-15 (partial) | settings and audit paths are outside repo; `.env` ignored; demo mode opens no file |
| AT-18 (security part) | canary: fake `GEMINI_API_KEY` never in any response, header, WS message, log or audit line (Property 23) |
| AT-20 (security part) | session isolation, purge hooks, no files written in demo (Properties 21, 24); the TTL eviction of tasks and drafts is demo-mode's |

Integration tests that need real modules are not in this spec and are named dependencies: Executor flows (AT-06, AT-09, AT-10, AT-13 in ai-orchestrator), real `McpServer.call_tool` gate wiring and Send-click counter (AT-07 in execution-layer), real cursor controller (AT-14 in gesture-engine), browser speech consent (AT-08 frontend half in voice-engine), real `DemoLimiter`, store and purge hook (AT-19, AT-20 in demo-mode, P4), deployed header and `X-Forwarded-For` verification (AT-24 in cloud-run-deployment).

Hypothesis profile: `max_examples=200` locally; stateful testing (`RuleBasedStateMachine`) for Property 5 with rules request, resolve, cancel, advance clock, e-stop, reset, call_tool, and for Property 21 with rules over two or three demo sessions.
