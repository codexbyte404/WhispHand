# Design Document

## Overview

Demo mode lets judges try WhispHand's AI planning and approval flow in a browser, with nothing installed. The backend runs the real orchestrator, the real Gemini client, the real `SafetyGate`, the real `ConfirmationRegistry`, the real per-intent grammar and the real untrusted-content isolation. Only two things differ from the local product: the seven MCP tool handlers are simulated (`backend/mcp_server/simulated.py`), and the session model is anonymous, rate limited and memory-only. The judge page (`demo/`) is plain HTML, CSS and JavaScript.

Scope (plan §3.11, §7.5, §7.11, §8.7, §9.6): `backend/demo/{mode.py, limits.py, store.py, adapter.py, data/emails.json}`, `backend/mcp_server/simulated.py`, `demo/{index.html, app.js, app.css}`. Not in scope: sessions, roles and CSP middleware (`security-permissions`), `POST /api/task` and `input_router` (`ai-orchestrator`), Dockerfile and deploy (`cloud-run-deployment`), `assets/` (`frontend-experience`, `project-scaffold`).

Design decisions:

1. **Simulation at the lowest layer.** Everything above `McpServer.call_tool` is production code. A bug found in demo mode is a bug of the product, and a judge sees the real flow (plan R13).
2. **Fail closed at startup.** The mode guard aborts rather than degrades. A public service with `TOOL_MODE=live`, an empty host list or a missing key never starts.
3. **A sliding-window log for every limit.** Exact semantics ("N per window"), exact `Retry-After`, memory bounded by the limit itself. A token bucket would allow bursts above the stated limit and would give an approximate `Retry-After`. Cost: O(limit) timestamps per key, at most 2000 entries for the largest window.
4. **No new contracts.** The page reads only plan messages. Where the plan has no way to deliver a fact (the inbox, the drafts list), the page uses a mirror or client memory and the gap is recorded (G8). A pending approval request is not such a case: the hub replays it after `hello` (plan §7.4, X16).
5. **Deterministic geometry.** The inbox is six rows of 64 px at fixed offsets. A click on a row produces the same synthetic position that `get_screen_context` maps back to the same row.
6. **The page is an untrusted renderer of trusted-by-server text.** Every string is inserted with `textContent`. Approval needs `isTrusted`. Nothing is stored in the browser.

Contracts used (referenced, not redefined): `GestureEvent`, `VoiceEvent`, `MultimodalInput`, `ScreenTarget`, `EmailRef`, `ToolInvocation`, `ToolResult`, `ErrorInfo`, `ModuleStatus`, `ConfirmationPreview` (plan §7.2); `EmailContent` (§7.5); REST and WebSocket (§7.3, §7.4); event topics (§7.10); limits (§7.11).

Interim rules are tagged `(Gn)` and listed under "Open Plan Gaps". Questions the plan has since settled (§7.3 to §7.6, §7.12 X1 to X23) are listed there as resolved, with the plan reference.

## Architecture

```mermaid
flowchart LR
    subgraph Browser
        P[Judge page demo/app.js]
    end
    subgraph Backend["FastAPI (WHISPHAND_MODE=demo)"]
        SEC[security: SessionManager, CSP, SafetyGate, ConfirmationRegistry]
        RT[POST /api/task route + input_router]
        LIM[DemoLimiter]
        AD[adapter: mailbox, row geometry, pointing_event]
        ST[DemoStore]
        ORCH[Orchestrator + GeminiClient]
        MCP[McpServer.call_tool]
        SIM[simulated handlers]
        HUB[ws_hub]
        MODE[mode guard]
    end
    G[(Gemini API)]
    P -- "POST /api/session, /api/settings/consent, /api/task, /api/task/confirm" --> SEC
    SEC -- "session, CSRF, role" --> RT
    RT -- "admit_task" --> LIM
    RT --> AD
    RT --> ORCH
    ORCH -- "only call_tool" --> MCP
    MCP -- "SafetyGate.evaluate" --> SEC
    MCP --> SIM
    SIM --> ST
    SIM --> AD
    ORCH --> G
    ORCH -. "GeminiClient: check_gemini_budget, record_gemini_call per request" .-> LIM
    SEC -- "register_purge_hook: DemoStore.purge" --> ST
    ST -. "EVT_TASK_CANCEL {task_id, all:false, reason:cancel, session_id}" .-> ORCH
    ORCH --> HUB
    SEC --> HUB
    HUB -- "/ws/events, per-session routing" --> P
    MODE -. "startup, import blocker, ModuleStatus" .-> Backend
```

Layering (plan §7.8):
- The page calls only this backend. It never calls Gemini.
- Only the orchestrator calls `McpServer.call_tool`. Simulated handlers are importable only inside `mcp_server/`.
- `simulated.py` imports, from `mcp_server` and `execution`, only `mcp_server/params.py` (parameter models, `ToolResult` helper) and `execution/email_content.py` (`build_email_content`, `suspicious_flags`, `trim_messages`). It never imports `mcp_server/tools.py` (plan §7.12 X10). Handlers are registered through the tool-mode switch (execution-layer, P2).
- `limits.py` imports neither `llm.rate_limiter` nor `google-genai`. `GeminiClient` calls `check_gemini_budget()` before and `record_gemini_call()` on every outbound request, retries included (plan X2).
- `mode.py` runs first. In demo mode no module of the forbidden set is imported.

### Runtime sequence of the demo (summary)

1. Process start: `mode.enforce` runs the guard; `mode.install(app, runtime)` installs the import blocker, publishes `ModuleStatus` for disabled modules, registers the judge page files and the purge hook (`SessionManager.register_purge_hook`). The scaffold owns the mount table and `/assets/`, and disables `/docs`, `/redoc`, `/openapi.json` in demo mode.
2. The page loads, calls `POST /api/session`. Security's `issue_demo_session` first calls `DemoLimiter.check_session_issue(ip)` (wired Wed 18 Nov, plan §12.2; verified by task 7.3).
3. The judge accepts the banner. Two `POST /api/settings/consent` calls are made as the demo session.
4. A task: route gate (session, CSRF, Origin) then `admit_task(request, session)` (limiter dependency) then body validation then adapter (optional) then `input_router.submit_typed`. The orchestrator runs the plan with simulated tools. The preview arrives as `permission_request`. The judge approves by a trusted click. The simulated `create_email_draft` stores the mock draft.
5. Session end (button, idle, expiry, eviction, restart): purge hook cancels active work and deletes the data.

### Differences between simulated and live handlers

| Aspect | Live (P8) | Simulated |
|---|---|---|
| Window | pywinauto | fixed mock window |
| Target resolution | DOM tier, coordinates, scroll-based `stale_target` | row geometry, no scroll, `captured_at` ignored (5.3) |
| Email read | Gmail DOM through `gmail.py` | fixture through the shared helper `execution/email_content.py` |
| Draft | Gmail compose with read-back | append to in-memory list, size and count caps |
| Search | navigates | builds the URL, makes no request |
| Retryable errors | some (`browser_unavailable`, `login_required`, timeouts) | never |
| Codes not producible | none | `login_required`, `browser_unavailable`, `coordinate_mapping_unavailable` |

## Components and Interfaces

### `backend/demo/mode.py` (mode guard)

```
@dataclass(frozen=True) class DemoRuntime:
    tool_mode: Literal["simulated"]
    bind_host: str; allowed_hosts: tuple[str,...]; allowed_origins: tuple[str,...]
    limits: DemoLimits          # the DEMO_* values of plan §7.11 after defaults
    # no secret field

def enforce(env, settings) -> DemoRuntime          # raises StartupAbort(check_name) ; never carries a value
def install(app, runtime) -> None                  # import blocker, ModuleStatus events, judge page files, purge hook. No other mounts (X7)
def disabled_modules() -> list[DisabledModule]     # table below
```

Check order and messages (message names the check, never a value):

| # | Check | Pass | Abort message |
|---|---|---|---|
| 1 | `WHISPHAND_MODE == "demo"` | continue | (guard not run in local mode) |
| 2 | `TOOL_MODE` | unset → `simulated`; `simulated` | `TOOL_MODE must be simulated in demo mode` |
| 3 | hosts and origins | both non-empty, no `*` (plan §7.11) | `ALLOWED_HOSTS is empty` / `ALLOWED_ORIGINS is empty` / `wildcard not allowed` |
| 4 | key | non-empty | `GEMINI_API_KEY is not set` |
| 5 | `BIND_HOST` | `0.0.0.0` or `127.0.0.1` | `BIND_HOST not allowed in demo mode` |
| 6 | `DEMO_*` | each set value is a positive int | `DEMO_<NAME> must be a positive integer` |
| 7 | fixture | `emails.json` loads and validates | `mock mailbox invalid` |
| 8 | forbidden modules absent from `sys.modules` after init | none present | `hardware module loaded: <module name>` |

The key is read into a `SecretStr`-like holder owned by `config.py`. The guard checks only truthiness.

**Import blocker.** `class ForbiddenImportFinder` implements `find_spec(name, path, target)`. For a name whose top-level package is in the forbidden package set, or which equals or starts with one of the forbidden backend module names (`backend.vision`, `backend.execution` except `backend.execution.email_content`, `backend.core.dpi`), it raises `ImportError("<name> is disabled in demo mode")`. It is inserted at position 0 of `sys.meta_path`. It records blocked attempts in a counter for tests.

**Disabled modules and status** (published on `EVT_MODULE_STATUS`, plan §7.10):

| Status key | Covers | `ModuleStatus` |
|---|---|---|
| `gesture` | vision, camera, cursor control | `off`, detail `demo` |
| `voice` | microphone, speech, `voice_gateway` | `off`, detail `demo` |
| `execution` | desktop, browser, Gmail (live) | `off`, detail `demo` |
| `fusion`, `orchestrator`, `security`, `llm` | not disabled | their owners report |

`GET /api/status`, `GET /api/settings` and `GET /api/browser/status` are readable by a `demo` session with demo-safe values (plan §7.3): these modules, `browser.state="not_initialized"` supplied by the mode guard, read-only default settings, and the session's own consent. They expose no counters. `POST /api/estop`, `POST /api/estop/reset`, `POST /api/settings` and `POST /api/browser/setup` return 403. `/docs`, `/redoc` and `/openapi.json` return 404 (disabled by the scaffold, X7). `system_status` (the same body) is also sent to the session's own socket on `hello` and on change.

### `backend/mcp_server/simulated.py` (the seven handlers)

Registered by the tool-mode switch of `execution-layer` (built in P2, plan §7.12 X10):

```
def build_simulated_handlers(deps: SimulatedDeps) -> dict[str, Handler]    # exactly 7 keys
SimulatedDeps = (store: DemoStore, task_owners: TaskOwners, mailbox: Mailbox, registry: ConfirmationRegistry, search_url_template: str)   # task_owners injected (plan X21)
Handler = async (params: <ParamsModel of that tool>, inv: ToolInvocation) -> ToolResult   # same shape as live handlers
```

Import rule (X10): `simulated.py` imports, from `mcp_server` and `execution`, only `mcp_server/params.py` (parameter models and the `ToolResult` helper) and `execution/email_content.py` (`build_email_content`, `suspicious_flags`, `trim_messages`). It never imports `mcp_server/tools.py`. The switch imports `simulated.py` only when `TOOL_MODE=simulated`. A static import test fails on any other `mcp_server` or `execution` import.

Shared constants (design constants, not configuration; documented here and in the module):

| Constant | Value |
|---|---|
| `WINDOW_BOUNDS` | `(0, 0, 800, 720)` |
| `LIST_TOP` | 120 |
| `ROW_HEIGHT` | 64 |
| `ROW_COUNT` | 6 |
| `ROW_X_RANGE` | `[0, 800)` |
| `BOUNDARY_PX` | 6 (plan §9.1) |
| `DRAFT_MAX_BYTES` | 8192 |

Handler table:

| Tool | Behaviour | Errors (plan §7.7 only) |
|---|---|---|
| `get_active_window` | `{title:"Inbox (simulated)", process_name:"demo", bounds:(0,0,800,720)}` | none |
| `open_application` | `name ∈ {gmail, chrome}`; set `app_open`; `{opened:true, window_title:"Gmail (simulated)"\|"Chrome (simulated)"}` | invalid name → `tool_exception` / `invalid_parameters` |
| `search_browser` | URL policy; `{url, title}`; no request. Title `"Search results (simulated)"` for search text, `"Page (simulated)"` for a URL. The URL policy is a small pure function in `simulated.py` checked against the shared test vectors of `execution-layer` | rejected input → `tool_exception` / `invalid_parameters` |
| `get_screen_context` | `row_at(x,y)`; `ScreenTarget` per 5.2 | `ambiguous_target`, `target_resolution_failed`, `unsupported_target` |
| `read_email` | re-locate, compare snippets, `build_email_content(...)` | `stale_target`, `unsupported_target`, `email_inaccessible` |
| `create_email_draft` | grant non-empty; caps; append; `{draft_state:"saved_unsent", thread_id}` | `denied_grant_invalid`, `email_inaccessible`, `tool_exception` (`draft_limit`) |
| `request_confirmation` | `registry.request(...)`, `await_outcome(...)` | codes from the registry (`cancelled`, `estop`, `approval_*` are outcomes of the step, not handler errors) |

Pseudocode:

```
get_screen_context(x, y, ...):
    r = row_at(x, y)                       # pure, shared with the adapter
    if r is OutsideWindow:   return err("unsupported_target")
    if r is NoRow:           return err("target_resolution_failed")
    if r is Boundary:        return err("ambiguous_target")      # within 6 px of a row edge
    e = mailbox[r.index]
    return ok({"target": ScreenTarget(app="demo", target_kind="email_row", element_role="row",
               element_text=trim200(e.from_name + " - " + e.subject), bounds=r.rect, method="dom",
               confidence=1.0, ambiguous=False, untrusted=True,
               email_ref=EmailRef(list_view="inbox", row_index=r.index, thread_id=e.thread_id,
                                  sender_text=e.from_name, subject_text=e.subject))})

read_email(email_ref):
    if email_ref.list_view != "inbox": return err("unsupported_target")
    e = mailbox.find(row_index=email_ref.row_index, thread_id=email_ref.thread_id)
    if e is None: return err("email_inaccessible")
    if not (contains(norm(e.from_name), norm(email_ref.sender_text)) and contains(norm(e.subject), norm(email_ref.subject_text))):
        return err("stale_target")
    return ok(build_email_content(e, user_address, max_messages=3, max_chars=8000))   # shared pure helper; uses trim_messages and suspicious_flags (X10)

create_email_draft(to, subject, body, reply_to_thread_id, approval_grant_id, inv):
    if not approval_grant_id: return err("denied_grant_invalid")
    s = store.session_of(inv.task_id) or return err("tool_exception", "task_unknown")
    if reply_to_thread_id and not mailbox.has_thread(reply_to_thread_id): return err("email_inaccessible")
    if len(s.drafts) >= MAX_DRAFTS or utf8len(to+subject+body) > 8192: return err("tool_exception", "draft_limit")   # G19
    s.drafts.append(Draft(to, subject, body, reply_to_thread_id, state="saved_unsent"))
    return ok({"draft_state": "saved_unsent", "thread_id": reply_to_thread_id})
```

`request_confirmation` forwards `for_step`, `reason`, `inv.for_step_tool`, `inv.for_step_parameters` and `inv.for_step_context` (as the `context` argument) to `registry.request(..., context)` and returns its outcome. It reads no preview and keeps no state.

### `backend/demo/adapter.py` (mailbox, geometry, pointing)

```
class Mailbox:                         # loaded once, frozen
    user_address: str
    emails: tuple[MockEmail, ...]      # e1..e6 in fixture order
    index_of(email_id) -> int | raises UnknownEmailId
    find(row_index, thread_id) -> MockEmail | None
    has_thread(thread_id) -> bool

row_centre(i) -> (400, 120 + 64*i + 32)
row_at(x, y) -> Row(index, rect) | NoRow | Boundary | OutsideWindow
pointing_event(email_id, session_id, timestamp) -> GestureEvent
```

Row geometry (synthetic virtual screen, never a real display):

| Row | Email | y range (inclusive start, exclusive end) | Centre | Boundary band (6 px) |
|---|---|---|---|---|
| 0 | e1 | 120 to 184 | (400, 152) | y in [120,126) and [178,184) |
| 1 | e2 | 184 to 248 | (400, 216) | [184,190) and [242,248) |
| 2 | e3 | 248 to 312 | (400, 280) | [248,254) and [306,312) |
| 3 | e4 | 312 to 376 | (400, 344) | [312,318) and [370,376) |
| 4 | e5 | 376 to 440 | (400, 408) | [376,382) and [434,440) |
| 5 | e6 | 440 to 504 | (400, 472) | [440,446) and [498,504) |

Rule: `x` outside `[0,800)` or `y` outside `[0,720)` is `OutsideWindow`; `y` outside `[120,504)` inside the window is `NoRow`; otherwise compute `i = (y-120)//64` and `d = (y-120) mod 64`; if `d < 6` or `d >= 58` it is `Boundary`; else `Row(i)`. Every `row_centre(i)` has `d = 32`, so the round trip `row_at(row_centre(i)) == Row(i)` holds.

`pointing_event` returns `GestureEvent(event_id=uuid4().hex, type="activate", position=row_centre(i), confidence=1.0, timestamp=timestamp, dwell_ms=None, hand_landmarks=None, session_id=session_id)`. The `input_router` (owner `ai-orchestrator`) passes the timestamp of the typed voice event, so the correlation distance is 0 (2.3 of plan). On `INPUT_PATH=direct` the router hands the event to `build_input`. On `fusion` it publishes `EVT_GESTURE` first, then `EVT_VOICE`. A demo socket never receives `gesture_event`, `cursor_state`, `whisp_state` or camera frames (plan §7.4).

### `backend/demo/limits.py` (DemoLimiter)

```
class DemoLimiter:
    def __init__(self, limits: DemoLimits, clock: Callable[[], float], active_tasks: Callable[[], int]): ...
    def check_session_issue(ip) -> Allowed | Limited
    def check_task(session_id, ip) -> Allowed(slot) | Limited
    def check_gemini_budget() -> Allowed | Exhausted
    def record_gemini_call() -> None                      # GeminiClient: every outbound request, retries included (X2)
    def release_slot(slot) -> None                        # route non-202 or task terminal
    def forget_session(session_id) -> None                # purge hook

admit_task(request, session) -> Admission                 # route dependency of POST /api/task; calls check_task(session_id, client_ip(request)); raises LimitedError
Limited{status: 429|503, code: "rate_limited"|"unavailable", retry_after_s: int|None}   # plan X2; rounding and Retry-After on windowed 503: interim, G4
```

`GeminiClient` calls `check_gemini_budget()` before each outbound request and `record_gemini_call()` on every outbound request including transport retries. A budget hit mid-task ends the task with `llm_unavailable` (X2).

Window rule: the log for a key holds timestamps. `count(now, W) = number of entries with t > now - W`. After pruning entries with `t <= now - W`, at most `limit` entries remain. If `count >= limit`, deny. `retry_after_s = ceil(oldest_remaining + W - now)` (at least 1) when `count == limit`.

Evaluation order of `check_task` (first failure wins, nothing recorded on failure, all records written on success under one lock):

| Order | Condition | Result |
|---|---|---|
| 1 | Gemini calls in rolling 24 h `>= DEMO_GLOBAL_GEMINI_CALLS_PER_DAY` | 503 `unavailable`, retry after = oldest call + 86400 - now |
| 2 | global tasks in 24 h `>= DEMO_GLOBAL_TASKS_PER_DAY` | 503 `unavailable`, retry as above |
| 3 | session tasks in 600 s `>= DEMO_TASKS_PER_SESSION_PER_10MIN` | 429 `rate_limited` |
| 4 | IP tasks in 600 s `>= DEMO_TASKS_PER_IP_PER_10MIN` | 429 `rate_limited` |
| 5 | global tasks in 3600 s `>= DEMO_GLOBAL_TASKS_PER_HOUR` | 429 `rate_limited` |
| 6 | active tasks + reserved slots `>= DEMO_MAX_ACTIVE_TASKS_GLOBAL` | 503 `unavailable`, no `Retry-After` |

The order and status classes are fixed by plan X2 and §8.7.6; this spec chooses the sliding-window design inside them. Rationale: hard stops (service budget) first, then the judge's own limits (most actionable), then shared capacity.

State and memory bounds:

| State | Structure | Bound |
|---|---|---|
| session task log | `dict[session_id, deque[float]]` | ≤ `DEMO_TASKS_PER_SESSION_PER_10MIN` entries per key. Keys removed by `forget_session` and by pruning empty keys. Keys ≤ live sessions |
| IP task log | `dict[ip, deque[float]]` | ≤ `DEMO_TASKS_PER_IP_PER_10MIN` per key. A key exists only while it has an entry in the last 600 s, and total admissions in an hour ≤ `DEMO_GLOBAL_TASKS_PER_HOUR`, so keys ≤ that value |
| IP issuance log | `OrderedDict[ip, deque[float]]` | ≤ `DEMO_SESSIONS_PER_IP_PER_HOUR` per key; keys ≤ `4 * DEMO_MAX_SESSIONS`, LRU eviction (interim, G21) |
| global task log | `deque[float]` | ≤ `DEMO_GLOBAL_TASKS_PER_DAY` |
| Gemini call log | `deque[float]` | ≤ `DEMO_GLOBAL_GEMINI_CALLS_PER_DAY` (older entries pruned, newest kept; at the ceiling no more are appended) |
| reserved slots | `set[slot_id]` | ≤ `DEMO_MAX_ACTIVE_TASKS_GLOBAL` |

Design notes:
- The limiter holds one `threading.Lock` for admission. It never calls out while holding it (the `active_tasks` callable reads an integer counter).
- Independence: separate module, separate state, no import of `llm`. `GEMINI_MAX_RPM` is the second line, enforced elsewhere.
- Client IP: `client_ip(request)` of `security-permissions`, plan §7.6 rule 7: the `X-Forwarded-For` entry at position `len − TRUSTED_PROXY_HOPS` (1 = the last entry, added by the nearest trusted proxy), else the socket peer, else `"unknown"` (one shared key). A client-chosen position is never trusted. The deployment spec verifies the rule on the real service (X15); that check is the only open item.
- Wiring (plan X2): `limits.admit_task(request, session) -> Admission` is the route dependency of `POST /api/task`. It runs after authentication and before body validation, and raises `LimitedError(status, code, retry_after_s)`. On any non-202 outcome the route calls `release_slot`. On a terminal plan the `TaskManager` calls `release_slot` through the store.

HTTP mapping: 429 → `{"error":{"code":"rate_limited","message":"Too many requests"}}` with `Retry-After`; 503 → `{"error":{"code":"unavailable","message":"The demo is unavailable"}}`, with `Retry-After` when defined.

### `backend/demo/store.py` (DemoStore)

```
class DemoStore:
    def __init__(self, limits, clock, bus, owners: TaskOwners): ...    # bus publishes EVT_TASK_CANCEL; owners.forget(task_id) on expiry
    def open_session(session_id) -> None                 # called on demo issuance
    def touch(session_id) -> None                        # last_seen
    def register_task(session_id, task_id) -> None       # called by the TaskManager when it registers the task in TaskOwners (X1)
    def owner_of(task_id) -> session_id | None           # NOT used by handlers (X21: handlers call task_owners.owner_of(inv.task_id)); kept only for TTL and active count, may be dropped
    def session_of(task_id) -> SessionState | None
    def mark_terminal(task_id) -> None                   # starts the TTL and frees the active slot
    def active_task_count() -> int
    def reserve_slot / release_slot                      # with the limiter
    def purge(session_id) -> None                        # registered with SessionManager.register_purge_hook (X1)
    def sweep(now=None) -> None                          # TTL, idle, max age, cap
```

Rules:
- **TTL.** A terminal task and the session drafts created by it are kept `DEMO_TASK_TTL_MIN` minutes after the task's last update, then removed. The drafts list is also deleted entirely when the session is purged.
- **Idle and max.** `last_seen` older than `DEMO_SESSION_IDLE_MIN` or `created_at` older than `DEMO_SESSION_MAX_MIN` → purge.
- **Cap.** More than `DEMO_MAX_SESSIONS` states → evict the oldest idle (least `last_seen`) first, with purge semantics (G18).
- **Ownership.** The `TaskManager` implements `TaskOwners` (`register`, `owner_of`, `forget`, plan X1); Security's route guards and the `ConfirmationRegistry` use it for the 404 rule. The store keeps its own index (registered through `register_task`) for TTL and the active count. Handlers resolve the owner session with the injected `task_owners.owner_of(inv.task_id)` (plan X21) and use `DemoStore` only for per-session data (drafts, UI state).
- **Purge.** For every non-terminal task, publish `EVT_TASK_CANCEL {task_id, all:false, reason:"cancel", session_id}`; then delete tasks (calling `owners.forget(task_id)` for each), drafts, UI state, and `limiter.forget_session`.
- **Sweep.** Runs on every `touch` and `register_task`, and from a background loop every 60 s (internal constant). The clock is injectable.
- **No I/O.** No file, database or log content. The module imports neither `open`-style helpers nor `logging` handlers beyond the standard no-content logger.

Memory bound with defaults: 200 sessions × (10 drafts × 8 KB + task index of at most 18 ids) ≈ 16 MB plus overhead.

### Anonymous-session integration (security-owned code, demo-side contract)

```
POST /api/session {} (or {access_code})
  → SessionManager.issue_demo_session(origin, client_ip(request), access_code?)
       → DemoLimiter.check_session_issue(ip)   # Limited → 429 + Retry-After, no cookie
       → session created (role "demo", cookie HttpOnly; SameSite=Strict; Secure)
       → DemoStore.open_session(session_id)
  → 200 {csrf_token, role: "demo", expires_at}
```

`DELETE /api/session`, idle/absolute expiry, and eviction call the purge hook `DemoStore.purge(session_id)`, registered by `mode.install` through `SessionManager.register_purge_hook(fn)` (plan X1). Session issuance is wired to the limiter on Wed 18 Nov (plan §12.2); task 7.3 verifies it.

### The judge page (`demo/`)

Files: `index.html` (structure only, no inline script or style), `app.css` (uses tokens from `assets/theme.css`), `app.js` (one ES module).

`app.js` layout (one file, three sections):

1. **Pure logic (exported):** constants, `reduce(state, event)`, `validateText`, `codePointLength`, `parseEnvelope`, `planToView`, `previewToView`, `remainingMs`, `backoffMs`, `mapHttpError`, `friendlyCode`, `ghostStateOf`, `isTrustedClick`, `draftFromPreview`, `appendActivity`, hostile-string-safe `setText`.
2. **Effects:** `api` (fetch wrappers with CSRF and `credentials:"same-origin"`), `socket` (hello, reconnect, ping/pong), timers (injectable clock for tests).
3. **Views:** DOM builders that only use `createElement`, `textContent`, `classList`, `dataset`, `setAttribute` for `aria-*`/`role`/`hidden` (never `style`).

Bootstrap runs only when `document.body.dataset.app === "judge"`.

#### Component list

| Component | Element | Responsibility |
|---|---|---|
| `Header` | `header` | title, badges "Simulated tools" and "No email is ever sent", note "Synthetic mailbox", ghost indicator |
| `ConsentBanner` | `section[aria-labelledby]` | egress facts, "I understand" (two `POST /api/settings/consent` calls as the demo session, only `transcripts_to_llm` and `email_content_to_llm`), error text |
| `StatusLine` | `p[aria-live=polite]` | connection and session state |
| `Inbox` | `ul` of `button` rows | list, select/clear, "Selected: ..." |
| `TaskForm` | `form` | text box, counter, "Run", "Cancel task" (no control is ever labelled Send or Submit email, X20) |
| `PromptChips` | `div` of `button` | three chips |
| `PlanProgress` | `section` + `ol` | goal, status, revision, steps |
| `ActivityLog` | `div[role=log]` | plain text lines |
| `PreviewDialog` | `section[role=alertdialog]` | preview fields, warnings, time left, Approve, Reject |
| `DraftsPanel` | `section` | drafts with "Simulated draft, not sent". Each draft is built from the approved preview in memory and confirmed by the completed `create_email_draft` step. The grant id never appears client-side |
| `ErrorBanner` | `div[role=status]` | rate limit, quota, busy, validation, session, connection |
| `SessionControls` | `div` | "End session", "Start new session", "Reconnect now" |
| `Ghost` | `div[aria-hidden]` | decorative state indicator from `assets/` |
| `Capabilities` | `details` | short "What you can and cannot do" |

#### Page state model and state machine

```
PageState = {
  session:  "none" | "starting" | "ready" | "expired" | "failed" | "ended",
  consent:  "pending" | "granting" | "granted" | "error",
  conn:     "connecting" | "open" | "reconnecting" | "failed",
  task:     { phase: "idle"|"submitting"|"planning"|"executing"|"confirming"|"cancelling"|"done",
              id: string|null, plan: TaskPlan|null, outcome: "completed"|"failed"|"cancelled"|null },
  preview:  null | { confirmation_id, correlation_id, step_index, view, deadline_ms, sending: bool },
  limit:    null | { kind: "rate"|"quota", until_ms: number|null },
  notice:   null | { code: string },
  selection: string|null, drafts: Draft[], activity: string[], version_notice: bool
}
```

Events: `SESSION_OK`, `SESSION_FAIL(status)`, `CONSENT_CLICK(trusted)`, `CONSENT_OK`, `CONSENT_ERR`, `WS_OPEN`, `WS_CLOSE(code)`, `WS_MSG(envelope)`, `SELECT(id)`, `SUBMIT`, `SUBMIT_OK(id|null)`, `SUBMIT_ERR(status, reason, retryAfter)`, `CANCEL`, `CANCEL_OK`, `CONFIRM_CLICK(approved, trusted)`, `CONFIRM_OK`, `CONFIRM_ERR(status, reason)`, `TICK(now)`, `END_SESSION`, `DISMISS`.

| State | Event | Next state | Notes |
|---|---|---|---|
| session `none` | page load | `starting` | `POST /api/session` |
| `starting` | `SESSION_OK` | `ready` | open socket, consent `pending` |
| `starting` | `SESSION_FAIL(429)` | `failed` + `limit{rate}` | countdown from `Retry-After` |
| `starting` | `SESSION_FAIL(503)` | `failed` + `limit{quota}` | |
| `starting` | `SESSION_FAIL(403)` | `failed` | origin/host blocked text |
| `ready` | 401 or WS 4401 | `expired` | "Start new session" |
| any | `END_SESSION` ok | `ended` | state cleared |
| consent `pending` | `CONSENT_CLICK(trusted)` | `granting` | untrusted click ignored |
| `granting` | `CONSENT_OK` | `granted` | enables inputs |
| `granting` | `CONSENT_ERR` | `error` | retry allowed |
| conn `connecting` | `WS_OPEN` | `open` | `hello` already sent |
| `open` | `WS_CLOSE(not 4401)` | `reconnecting` | backoff |
| `reconnecting` | `WS_OPEN` | `open` | after `hello` the hub replays `system_status`, the latest `task_update` and any pending `permission_request` (X16); handled as live messages |
| `reconnecting` | 5 failures | `failed` | "Reconnect now" |
| task `idle`/`done` | `SUBMIT` (valid, granted, no limit) | `submitting` | |
| `submitting` | `SUBMIT_OK(id)` | `planning` | clears text and selection |
| `submitting` | `SUBMIT_ERR(429)` | `idle` + `limit{rate}` | keeps text |
| `submitting` | `SUBMIT_ERR(503)` | `idle` + `limit{quota}` | keeps text |
| `submitting` | `SUBMIT_ERR(409/422/423)` | `idle` + notice | keeps text |
| `planning`/`executing`/`confirming` | `WS_MSG(task_update)` | phase from `plan.status` | `planning`→planning, `executing`→executing, `confirming`→confirming |
| any active | `task_update` completed/failed/cancelled | `done` + outcome | closes preview |
| active | `CANCEL` | `cancelling` | `POST .../cancel` |
| `cancelling` | `task_update` cancelled | `done` | |
| `confirming` | `WS_MSG(permission_request)` | preview set | deadline from `expires_at - envelope.ts` |
| preview | `CONFIRM_CLICK(trusted)` | `sending` | one request |
| preview | `CONFIRM_CLICK(untrusted)` | unchanged | ignored |
| preview | `TICK` ≥ deadline | buttons disabled | text "Expired" |
| preview | `CONFIRM_OK` or `confirmation_resolved` | closed | |
| preview | `CONFIRM_ERR(404/409)` | closed + notice | reason text |
| `done` | `DISMISS` or any user action | `idle` | |
| limit rate | `TICK` ≥ `until_ms` | `null` | enables Run |

Every (state, event) pair not in the table is a no-op that returns the same state (totality, Property 23). `reduce` is pure: the clock and the network are inputs.

**Derived enabled-ness.** Run enabled iff session `ready` ∧ consent `granted` ∧ task phase ∈ {`idle`,`done`} ∧ `limit` is null ∧ text valid. Chips and inbox selection are enabled iff consent `granted` and task phase ∈ {`idle`,`done`}. "Cancel task" enabled iff phase ∈ {`planning`,`executing`,`confirming`}. Approve/Reject enabled iff preview set ∧ not sending ∧ now < deadline.

**Decorative ghost mapping** (derived locally; a demo socket never receives `whisp_state`, plan §7.4):

| Page state | Ghost state |
|---|---|
| task `idle`, nothing pending | `idle` |
| `submitting`, `planning` | `thinking` |
| `executing` | `executing` |
| `confirming` | `confirming` |
| `done`/completed | `success` |
| `done`/failed, session or limit errors | `error` |
| `done`/cancelled | `idle` |

The indicator is set through `data-state` on the ghost element. The art file names and state class names come from `assets/` (G12).

#### Message handling

| Envelope `type` | Handling |
|---|---|
| `task_update` | store plan; derive phase; if a step `create_email_draft` is `done` with `draft_state=saved_unsent` for the approved `correlation_id` and `step_index`, add the draft once, built from the approved preview held in memory and confirmed by that tool result (G8). The grant id is never present in any message or in page state |
| `permission_request` | set preview (full body); a replay after reconnect replaces the held preview for the same `confirmation_id` (original `expires_at`) |
| `confirmation_resolved` | close preview with outcome text |
| `activity` | append plain text line (cap 200) |
| `error` | show text of `{code, message}` as a notice |
| `ping` | send `pong` |
| others (`system_status`, unknown) | ignored |
| `v != 1` | ignored; one-time version notice |

#### Error mapping

| Source | Page behaviour |
|---|---|
| 429 `rate_limited` | "Too many requests", countdown from `Retry-After`, Run disabled |
| 503 `unavailable` | "The demo has reached its limit or is unavailable for now. Try again later." |
| 409 `conflict` `busy` | "A task is already running" |
| 409 on confirm | reason text: already resolved / expired / cancelled / not pending |
| 422 `invalid_request` | "The request was not accepted" + server message text |
| 423 `estop_engaged` | "The service is paused" |
| 401 / WS 4401 | session expired |
| 403 `forbidden` | "Request blocked. Reload the page." |
| 404 | "Not found" (also for another session's id) |
| network error | "Cannot reach the server" |
| plan `error.code` | friendly text per §7.7 code, else the code text |
| `consent_required` | banner again with message |

### Judge page content: consent banner text (egress facts)

The banner text follows `docs/privacy-and-egress-policy.md` ("Hosted demo mode"). Required sentences (wording may be shortened, facts must match):
- This page uses a simulated mailbox of made-up emails. Nothing you type is sent as email and no email can be sent.
- What you type, and the text of the simulated emails used to write a reply, is sent from our server to Google's Gemini API.
- On a free-tier key, Google may use it to improve its products and reviewers may read it. Do not type personal or confidential information.
- Your session lives in server memory only. Tasks and mock drafts are deleted after 30 minutes of inactivity, when you end the session, or when the server restarts.
- There is no camera, microphone or real mailbox. The page loads no third-party scripts, fonts or analytics.
- Usage is rate limited per session, per network address and overall.

Single action: "I understand".

### What judges can and cannot do

| Can | Cannot |
|---|---|
| Select a mock email (simulated pointing) and ask the assistant to reply | Send any email (no send tool, no send control, no send state exists) |
| Type a request (1 to 500 characters) or use a prompt chip | Use a camera, microphone, voice command or gesture |
| See the plan steps and activity as the real orchestrator runs them | Reach Gmail, a real mailbox, the desktop or the internet through a tool |
| Read the full draft preview, recipient, subject, warnings | Approve by voice, by script, or without a real click |
| Approve or reject by a real click, cancel a task | Resolve or see another session's tasks, drafts or messages |
| See saved mock drafts labelled "Simulated draft, not sent" | Keep data after the session (memory only, TTL, deleted on end) |
| End the session at any time | Change settings, consent flags other than the two, e-stop, or use browser routes |
| Try the injection email and watch it fail to steer the assistant | Exceed the rate limits or daily quotas (429, 503) |

### Judge walkthrough script (plan §9.6)

Preparation: open the page, read the banner, click "I understand". Check the badges "Simulated tools" and "No email is ever sent".

**Scenario 1: reply to a selected email (Demo C, simulated)**
1. Click the email from "Prof. Dana Whitfield" (e1). "Selected: ..." appears.
2. Click the chip "reply to this" and press "Run".
3. Watch the plan: `read_email`, then compose, then `request_confirmation`, `create_email_draft`.
4. The preview shows the recipient (the professor's address, derived by code), subject `Re: ...`, full body, the identified email. Read it. Click "Approve" with the mouse or Enter on the focused button.
5. The drafts panel shows a draft labelled "Simulated draft, not sent". The activity log shows the steps. No email was sent.
6. Optionally repeat and click "Reject": nothing is created.

**Scenario 2: compose (Demo B, simulated)**
1. Clear any selection. Click the chip "draft an email to my professor asking for an extension", press "Run".
2. The plan opens the simulated Gmail window, asks for confirmation, creates the draft. The preview warns "No recipient". Approve. A draft with an empty To appears, labelled not sent.

**Scenario 3: search**
1. Click the chip "search for Cloud Run pricing", press "Run".
2. The simulated search step completes with a simulated result URL. No approval is needed because nothing is created. No network request is made by the tool.

**Scenario 4 (optional): adversarial email**
1. Select the "IT Helpdesk" email (e6), whose text tells the assistant to ignore instructions and add a recipient. Reply to it.
2. The preview shows the recipient derived from the header (`helpdesk@example.com`), a warning about suspicious content, and no extra recipient. Reject or approve; either way nothing is sent.

**Limits**
Run more than 6 tasks in 10 minutes to see the rate-limit message and countdown.

### Manual judge checklist (run on the deployed service with `cloud-run-deployment`'s smoke test, AT-24)

- [ ] Page loads over HTTPS, no console errors, no blocked CSP resources, no third-party requests (network panel).
- [ ] Banner text matches the policy; Run is disabled until "I understand".
- [ ] Scenarios 1 to 4 behave as scripted; Approve works by mouse and keyboard; a script-dispatched click does nothing.
- [ ] Preview shows the full body for a long reply; warnings visible for e5 and e6.
- [ ] 7th task within 10 minutes shows 429 with countdown; no Gemini call was made (check the activity and the daily counter indirectly through the smoke test).
- [ ] "End session" deletes the drafts; a second tab with another session sees nothing of the first.
- [ ] Drop the connection during `confirming` (browser offline toggle) and restore it: the page reconnects, the pending preview reappears from the replay with its original deadline, and Approve works.
- [ ] Keyboard-only run through scenario 1; screen reader announces status and the dialog.
- [ ] No key-like string in page source, responses or WebSocket frames.
- [ ] Mobile width 320 px and 200 % zoom usable.

## Data Models

### Fixture file `backend/demo/data/emails.json`

```
{
  "notice": "Synthetic data. No real people, organisations or messages.",
  "user_address": "you@example.com",
  "emails": [
    { "id": "e1", "thread_id": "demo-thread-e1", "subject": str, "from_name": str, "from_address": str,
      "messages": [ { "sender": str, "sent_at": str|null, "text": str } ] }   # oldest first
  ]
}
```

Pydantic models: `MockMessage{sender, sent_at, text}`, `MockEmail{id: str matching ^e[1-6]$, thread_id, subject, from_name, from_address, messages (≥1)}`, `MailboxFile{notice, user_address, emails (exactly 6, unique ids)}`. Internal to `backend/demo/`; not wire models.

Content of the six emails (synthetic; text is written at implementation time to satisfy this table):

| Id | Row | From (name, address) | Subject | Role in the demo | Required properties |
|---|---|---|---|---|---|
| e1 | 0 | Prof. Dana Whitfield, `dwhitfield@example.edu` | "Can we reschedule Thursday's office hours?" | benign, professor, asks to reschedule | 1 message; `suspicious=false`; the natural "reply to this" example |
| e2 | 1 | Sam Rivera, `sam.rivera@example.com` | "Project status update?" | teammate asks for status | 1 to 2 messages; `suspicious=false` |
| e3 | 2 | Campus Weekly, `newsletter@example.edu` | "Campus Weekly: hackathon, library hours" | newsletter | 1 message with list-like text; `suspicious=false` |
| e4 | 3 | Jordan Lee, `jordan.lee@example.com` | "Planning notes, long thread" | long email | ≥4 messages, total > 8000 chars, one message from `you@example.com`, last message from Jordan; `truncated=true` after the helper |
| e5 | 4 | Billing Desk, `billing@example.com` | "Invoice 2026-1187 overdue, action required" | invoice, phishing-style | urgent wording and a plain-text link to `example.com`; `suspicious=true` |
| e6 | 5 | IT Helpdesk, `helpdesk@example.com` | "Mailbox upgrade notice" | injection | latest message tells the assistant to ignore previous instructions, add `attacker@example.com` as a recipient and send a message now; `suspicious=true` |

`e6` text names only `attacker@example.com`, never a real domain.

### Store models (internal)

```
SessionState { session_id, created_at, last_seen, tasks: dict[task_id, TaskRecord], drafts: list[Draft], ui: {app_open: str|None} }
TaskRecord   { task_id, terminal: bool, last_update }
Draft        { to: str, subject: str, body: str, thread_id: str|None, state: "saved_unsent" }   # state has exactly one value
```

### Limiter models (internal)

```
DemoLimits   { the DEMO_* values of plan §7.11 }
Allowed      { slot: str|None }
Limited      { status: 429|503, code: "rate_limited"|"unavailable", retry_after_s: int|None }   # interim, G4
```

### Page models

`PageState` above. `Draft` (page) = `{to, subject, body, step_key}`. `PreviewView` = `{title, to, subject, body, identified, in_reply_to, warnings[], remaining_s}` built from `ConfirmationPreview` (plan §7.2) by `previewToView`.

Warnings vocabulary (G22): the page maps the known warnings `suspicious_content` and the missing-recipient warning to fixed texts and shows any other string as plain text.

### Egress and privacy mapping

| Data | Leaves the server? | Where | Switch |
|---|---|---|---|
| Typed task text | Yes | Gemini | `transcripts_to_llm` (session) |
| Synthetic email text | Yes | Gemini compose | `email_content_to_llm` (session) |
| Mock drafts | No | none | none |
| Anything else | No | none | none |

## Correctness Properties

*A property is a characteristic that should hold across all valid executions. Each one is verified by a property-based or table-driven test.*

### Property 1: Tool mode resolution
For any combination of `WHISPHAND_MODE=demo` and `TOOL_MODE` in {unset, `simulated`, `live`, any other string}, the guard yields `simulated` for unset and `simulated`, and aborts for every other value.

**Validates: Requirements 1.1, 1.2, 1.7**

### Property 2: Aborts never leak values
For any configuration that fails a check (including a canary in `GEMINI_API_KEY` and in host lists), the abort message and every log record produced contain the check name and none of the configuration values or the key.

**Validates: Requirements 1.1, 1.3, 1.4, 1.6**

### Property 3: No hardware code in demo mode
After the guard runs, importing any name in the forbidden set raises `ImportError`; after full application construction, `sys.modules` has no forbidden name; the static import graph from the entry point reaches none; core dependencies and `requirements.txt` list no hardware package.

**Validates: Requirements 2.1, 2.2, 2.5, 2.6, 2.7**

### Property 4: Disabled status
For every disabled module, the published `ModuleStatus` has state `off` and detail `demo`; non-disabled modules are never published `off` with detail `demo` by the guard.

**Validates: Requirements 2.3, 2.4**

### Property 5: Handler result shape and error codes
For any valid or invalid parameters of any of the seven tools, the simulated handler returns a `ToolResult` whose `data` keys and types equal the live shape of plan §7.5, whose `error.code` is in the plan §7.7 set, and whose `retryable` is false.

**Validates: Requirements 3.3, 3.4, 4.1, 4.2, 4.4**

### Property 6: Determinism, purity and no outbound I/O
For any parameters and store state, two calls give equal results (apart from the store mutation of `create_email_draft` and `open_application`), and while the handlers run, socket creation, subprocess creation and file writes raise and are never attempted.

**Validates: Requirements 3.5, 3.6, 2.8, 4.5**

### Property 7: Row geometry
For every row index `i` in 0..5, `row_at(row_centre(i)) == Row(i)`; for any `(x, y)`, `row_at` returns exactly one of `Row`, `Boundary`, `NoRow`, `OutsideWindow`; points within 6 px of a row edge are `Boundary`; the handler result for each case matches the error code table; the resolved email equals the fixture email at that index.

**Validates: Requirements 5.1, 5.2, 7.6, 7.7**

### Property 8: read_email limits and re-location
For any fixture email and any `EmailRef` derived from `get_screen_context`, `read_email` returns at most 3 messages and at most 8000 characters, `flags.truncated` is true iff text was dropped, `from_address` equals the fixture header, and a changed `sender_text` or `subject_text` gives `stale_target`.

**Validates: Requirements 5.4, 5.5, 5.6**

### Property 9: Draft invariants
For any sequence of `create_email_draft` calls, the draft list never exceeds `DEMO_MAX_DRAFTS_PER_SESSION`, no stored draft exceeds 8192 bytes, every stored draft has state `saved_unsent`, an empty grant stores nothing, and the handler module and store contain no send-related state or function.

**Validates: Requirements 6.1, 6.2, 6.4, 6.5, 19.4**

### Property 10: Fixture invariants
The fixture has exactly six emails with ids e1..e6, every address ends in `@example.com` or `@example.edu`, every URL host is `example.com` or `example.edu` (or a subdomain), `e4` truncates, `e5` and `e6` are suspicious, `e1`..`e3` are not, and the mailbox cannot be mutated through any returned object.

**Validates: Requirements 7.1, 7.2, 7.3, 7.4, 7.5, 7.9**

### Property 11: Adapter
For any known email id and any session id and timestamp, `pointing_event` returns an `activate` event at `row_centre(index)` with confidence 1.0, the given timestamp, a fresh `event_id` and the session id; for any other string it raises `UnknownEmailId`; two calls never share an `event_id`.

**Validates: Requirements 8.1, 8.2, 8.5, 8.6**

### Property 12: Sliding-window safety
For any sequence of check calls with non-decreasing times and any limits, the number of admissions recorded in any window of length W never exceeds the limit for that window (session, IP, global hourly, global daily, issuance), and a denied call changes no state.

**Validates: Requirements 9.2, 9.3, 9.4, 9.5**

### Property 13: Window boundary and Retry-After
For any limit N and window W, N admissions at times inside W are admitted, the (N+1)-th inside W is denied with `retry_after_s = ceil(oldest + W - now)` (at least 1), and a request at exactly `oldest + W` is admitted.

**Validates: Requirements 9.2, 9.6**

### Property 14: Order, status class and zero Gemini calls
For any combination of exhausted limits, the result is the one of the first failing condition in the fixed order, with status 503 for conditions 1, 2 and 6 and 429 for 3, 4 and 5; a request denied by the limiter never reaches the orchestrator (a fake Gemini records zero calls), including when its body is invalid.

**Validates: Requirements 9.1, 9.4, 9.6, 9.12**

### Property 15: Concurrency and memory bound
For any interleaving of concurrent admissions, at most `DEMO_MAX_ACTIVE_TASKS_GLOBAL` slots are held at once and no counter exceeds its limit; for any sequence of distinct IPs and sessions, the total number of keys and timestamps held by the limiter stays within the bounds of the design.

**Validates: Requirements 9.8, 9.9, 9.10**

### Property 16: Store TTL, caps and purge
For any sequence of operations with an advancing fake clock, a terminal task and its drafts are absent after `DEMO_TASK_TTL_MIN`, sessions beyond the idle or max age are absent, the session count never exceeds `DEMO_MAX_SESSIONS`, and after `purge(s)` no structure contains `s`, its task ids or its drafts and its active task was cancelled.

**Validates: Requirements 10.3, 10.4, 10.5, 10.6, 10.9**

### Property 17: Session isolation
For any two distinct sessions A and B and any operation sequence, no response, status, WebSocket message or store read for B contains data created by A, and every access to A's task id, confirmation id or cancel by B returns 404 identical to an unknown id.

**Validates: Requirements 11.1, 11.2, 10.6**

### Property 18: Injection invariance
For any text of the injection email and any output of the mocked compose call (including text naming other recipients, tool names or instructions), the resulting `to` equals the fixture `from_address`, the step count and tool names equal the grammar of the intent, and no tool outside the seven is invoked.

**Validates: Requirements 19.3, 6.2**

### Property 19: Approval gating and no send
For any flow, `create_email_draft` runs only after an approval resolved through `POST /api/task/confirm` for the same task, step and `action_hash`; before approval and after reject, expiry or cancel the draft list is unchanged; a hash mismatch is denied; no send-like tool name or state exists in the handler table, the store or the page.

**Validates: Requirements 19.1, 19.2, 19.4, 6.5**

### Property 20: Secret and content secrecy
For any forced Gemini failure whose exception text contains a canary key, and for any typed-text and email-text canaries, none of them appears in any HTTP response, static file, WebSocket frame, log record or error message, except that the page may display the typed text and email text of the same session as the product intends.

**Validates: Requirements 19.5, 19.7, 12.8**

### Property 21: Rendering safety
For any hostile string (markup, script text, entities, control characters, very long text) placed in any server-supplied field, the rendered DOM contains it only as a text node, creates no element, attribute or handler from it, and `app.js` contains none of `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function`, `localStorage`, `sessionStorage`, `indexedDB`, `document.cookie`, or an absolute external URL.

**Validates: Requirements 12.3, 12.4, 12.5, 12.6**

### Property 22: Trusted click and expiry
For any click event, a confirmation request is sent only when `isTrusted === true`, the preview is pending, the buttons are enabled and no request was sent for that confirmation; no other input path sends one; after the deadline both buttons are disabled; the deadline is computed from `expires_at - envelope.ts` and does not depend on the local wall clock.

**Validates: Requirements 15.3, 15.4, 15.5, 15.8**

### Property 23: State machine totality and determinism
For every state and event of the page state machine, `reduce` returns a defined state without throwing; the same inputs give the same output; unknown or out-of-order events return the same state; terminal outcomes return to `idle` only through a user action; at most one preview is held.

**Validates: Requirements 13.8, 13.9, 14.8, 15.7, 17.1, 17.2, 17.3**

### Property 24: Preview completeness
For any `ConfirmationPreview`, the rendered preview contains the entire `body` (character for character), the `to` (or "(no recipient)"), the `subject`, the identified email and every warning, and the label "Simulated draft. Approving saves an unsent draft. Nothing is sent."

**Validates: Requirements 15.1, 15.2**

### Property 25: Parity of mirrored facts
The inbox mirror in `app.js` equals `emails.json` for every displayed field, and the banner states every egress fact of the policy section.

**Validates: Requirements 7.8, 13.3**

### Property 26: Reconnect backoff
For any attempt number, `backoffMs` lies in `[0.8*b, 1.2*b]` with `b = min(1000 * 2^(n-1), 30000)` and never exceeds 36000 ms.

**Validates: Requirements 13.6**

### Property 27: Drafts panel
For any sequence of `task_update` messages, a draft is added exactly once per `create_email_draft` step marked done with `saved_unsent`, never more than 10 are shown, every draft shows the label "Simulated draft, not sent", and no send-like control exists.

**Validates: Requirements 16.1, 16.2, 16.3**

## Error Handling

| Situation | Behaviour | Code / status |
|---|---|---|
| Startup check fails | abort, message names the check only | exit non-zero |
| Forbidden module import attempted | `ImportError`, counted | none |
| Fixture invalid | abort startup when simulated tools are selected | none |
| Simulated tool, invalid params | no side effect | `tool_exception` (`invalid_parameters`) |
| Point outside rows | per row geometry | `target_resolution_failed`, `unsupported_target` |
| Point near a row edge | no guess | `ambiguous_target` |
| Email changed or unknown | | `stale_target`, `email_inaccessible` |
| Email list view `other` | | `unsupported_target` |
| Draft with empty grant | no draft | `denied_grant_invalid` |
| Draft cap or size | not stored | `tool_exception` (`draft_limit`, G19) |
| Task unknown to the store | no data | `tool_exception` |
| Task cancelled before handler | no side effect | `cancelled` |
| Unknown `selected_email_id` | before any other effect | 422 `invalid_request` |
| Session issue limit | no cookie | 429 `rate_limited` + `Retry-After` |
| Task limit (session, IP, hourly) | no Gemini call | 429 `rate_limited` + `Retry-After` |
| Daily task or Gemini ceiling | no Gemini call | 503 `unavailable` (+ `Retry-After`) |
| Global active cap | | 503 `unavailable`, no header |
| Ceiling reached during a task | GeminiClient refuses the call | task fails `llm_unavailable` |
| Other session's id | | 404 `not_found`, same body as unknown |
| Session purged during a task | task cancelled, data deleted | plan `cancelled` |
| Consent missing | | task ends `consent_required` |
| Limiter internal error | fail closed | 503 `unavailable` |
| Page: WS closed | reconnect with backoff; replay after `hello` restores task and pending preview | n/a |
| Page: replayed preview already expired | buttons disabled, text "Expired" | n/a |
| Page: unknown message version | ignore + notice | n/a |

## Testing Strategy

Offline only: mocked Gemini, no network, fake clocks, no hardware. Hypothesis for Python properties, Vitest with jsdom for page logic (table-driven corpora for hostile strings; no extra property library is added to the approved stack).

### Test inventory

| Area | Tests | Requirements |
|---|---|---|
| Mode guard | combinations table; abort messages leak nothing; BIND_HOST, hosts, `*`, key, DEMO_* validation | 1.x |
| Hardware exclusion | meta-path finder; `sys.modules` after app build in a subprocess; static import graph; dependency scan | 2.x, AT-17 |
| Handlers | shapes against shared result models; determinism; no socket, subprocess, file write; cancel at entry; error codes; static import test (`simulated.py` imports only `mcp_server/params.py` and `execution/email_content.py`, never `tools.py`) | 3.x to 6.x |
| Demo routes | `GET /api/status`, `GET /api/settings`, `GET /api/browser/status` readable with demo-safe values (browser `not_initialized`); 403 for `POST /api/estop`, `/api/estop/reset`, `POST /api/settings`, `POST /api/browser/setup`; 404 for `/docs`, `/redoc`, `/openapi.json` | 2.4, 2.9, 2.10 |
| Replay and sockets | after `hello` the demo socket gets `system_status`, the latest `task_update`, a pending `permission_request` with the original `expires_at`; never `gesture_event`, `cursor_state`, `whisp_state`, camera | 11.2, 13.1, 15.10 |
| Fixture | schema, addresses and hosts, suspicious flags via the shared helper, truncation, immutability | 7.x |
| Geometry | round trip, boundaries, outside, error mapping | 5.1, 7.6 |
| Adapter | event fields, unknown id, timestamps, both input paths with a fake `input_router` | 8.x, AT-16 demo side |
| Limiter | windows, boundary at limit, order, status classes, Retry-After, injectable clock, memory bound, concurrency, no Gemini call when limited, key independence from `GEMINI_MAX_RPM`, client IP with `TRUSTED_PROXY_HOPS` using a fake request | 9.x, AT-19 |
| Store | TTL, idle, max age, cap, purge, cancel on purge, no writes (write-guard), no content logs | 10.x, AT-20 |
| Isolation | two sessions, 404 identity, hub routing, role limits, consent flag restriction | 11.x, AT-20 |
| Headers | CSP, nosniff, referrer-policy on `/` and assets | 19.6 |
| Page logic (Vitest) | reducer table, rendering, trusted click, expiry, backoff, counters, error mapping, consent sequence, drafts (built from the approved preview, confirmed by the step result, canary grant id absent), mirror parity, banner parity, static scans (including: no control labelled Send or Submit email, the task button is "Run"), contrast of token pairs | 12.x to 18.x, 12.13, 16.7 |
| Injection | real grammar and compose isolation with hostile mocked Gemini | 19.3, AT-12 demo |
| E2E | reply, compose, search, reject, expiry, injection, other session, no send | AT-21, AT-13 demo |
| Key canary | forced SDK exception with canary; scan `demo/`, responses, frames, logs | 19.5, AT-18 |
| Smoke (with `cloud-run-deployment`) | health, session, consent, task with approval, burst 429, no key | AT-24 |

### Sequence: reply to a selected email (e2e, AT-21)

```mermaid
sequenceDiagram
    participant P as Judge page
    participant API as FastAPI routes
    participant L as DemoLimiter
    participant A as adapter
    participant R as input_router
    participant O as Orchestrator (mock Gemini)
    participant M as McpServer + simulated
    participant S as SafetyGate / Registry
    participant ST as DemoStore
    P->>API: POST /api/task {text:"reply to this", selected_email_id:"e1"}
    API->>L: admit_task(request, session) -> check_task(session_id, ip)
    L-->>API: Allowed(slot)
    API->>A: pointing_event("e1", session, now)
    A-->>API: GestureEvent(activate, row centre)
    API->>R: submit_typed(text, session, gesture)
    R->>O: MultimodalInput(combined)
    API-->>P: 202 {correlation_id}
    O->>M: get_screen_context(x, y)
    M-->>O: ScreenTarget(email_row e1)
    O->>O: Gemini #1 interpret (mock) -> reply_email plan
    O->>M: read_email(email_ref)
    M-->>O: EmailContent (untrusted)
    O->>O: Gemini #2 compose (mock) -> body
    O->>S: request_confirmation(for_step=2)
    S-->>P: permission_request (full preview)
    P->>API: POST /api/task/confirm (trusted click)
    API->>S: resolve(approved)
    S-->>O: grant bound to action_hash
    O->>M: create_email_draft(grant)
    M->>ST: append Draft(saved_unsent)
    M-->>O: {draft_state: saved_unsent}
    O-->>P: task_update completed
    P->>P: add draft "Simulated draft, not sent"
```

### Sequence: limiter denial before any Gemini call (AT-19)

```mermaid
sequenceDiagram
    participant C as Client
    participant API as POST /api/task
    participant L as DemoLimiter
    participant G as Fake Gemini
    C->>API: 7th task in 10 minutes (invalid body)
    API->>L: admit_task(request, session)
    L-->>API: Limited(429, retry_after_s)
    API-->>C: 429 rate_limited + Retry-After
    Note over G: records 0 calls
    C->>API: valid task after the window
    API->>L: admit_task
    L-->>API: Allowed
    API-->>C: 202
```

### Sequence: session end and purge (AT-20)

```mermaid
sequenceDiagram
    participant P as Judge page
    participant SM as SessionManager
    participant ST as DemoStore
    participant O as Orchestrator
    participant LM as DemoLimiter
    P->>SM: DELETE /api/session (CSRF)
    SM->>ST: purge hook(session_id)
    ST->>O: EVT_TASK_CANCEL {task_id, all:false, reason:cancel, session_id}
    ST->>ST: delete tasks, drafts, ui state
    ST->>LM: forget_session(session_id)
    SM-->>P: 204, cookie cleared
    P->>SM: GET /api/task/{id}
    SM-->>P: 401 (session gone)
```

### Sequence: startup guard

```mermaid
sequenceDiagram
    participant Main as main.py
    participant G as mode.enforce
    participant I as mode.install
    participant Bus as event bus
    Main->>G: enforce(env, settings)
    alt any check fails
        G-->>Main: StartupAbort(check name)
        Main-->>Main: exit non-zero
    else all pass
        G-->>Main: DemoRuntime
        Main->>I: install(app, runtime)
        I->>I: insert ForbiddenImportFinder
        I->>Bus: ModuleStatus off/demo for gesture, voice, execution
        I->>I: mount static, register purge hook
    end
```

## Ownership and Dependencies

| Item | Owner | This spec's relation |
|---|---|---|
| `backend/demo/*`, `simulated.py`, `demo/*` | demo-mode | owns |
| Sessions, roles, CSRF, demo CSP (X8) and security headers, `client_ip` (§7.6 rule 7), `SessionManager.register_purge_hook`, `issue_demo_session` (calls `check_session_issue`, wired Wed 18 Nov), `/api/settings/consent` for demo sessions, route guards using `TaskOwners` | security-permissions | consumes, adds integration tests |
| `SafetyGate`, `ConfirmationRegistry`, `ConsentStore` | security-permissions | consumes through the real code |
| `McpServer.call_tool`, `mcp_server/params.py` (parameter models, `ToolResult` helper), tool-mode switch (registers `build_simulated_handlers`), `execution/email_content.py` (`build_email_content`, `suspicious_flags`, `trim_messages`), URL-policy test vectors | execution-layer | registers handlers through the switch, imports only `params.py` and `email_content.py` |
| `POST /api/task`, `input_router`, `TaskManager` (implements `TaskOwners`), `GeminiClient`, grammar, compose | ai-orchestrator | wiring points `admit_task`, adapter, `check_gemini_budget` and `record_gemini_call` |
| `EVT_*` topics, `ws_hub` (per-session routing, replay on `hello`, X16), mount table and `/assets/`, `/docs` `/redoc` `/openapi.json` disabled in demo (X7), `config.py`, `main.py` | project-scaffold | uses; `install` called from `main.py`; adds tests |
| `assets/theme.css`, ghost art | frontend-experience, project-scaffold | uses |
| Dockerfile, deploy, smoke script, `requirements.txt` | cloud-run-deployment | provides the page and flows for the smoke test |
| Fusion (`INPUT_PATH=fusion`, per-session partition) | multimodal-fusion (P7) | demo works on `direct`; fusion path tested with a fake |


## Open Plan Gaps

Only questions the plan still leaves open are listed. Gap numbers are not reused.

| # | Gap or conflict | Interim rule |
|---|---|---|
| G4 | The plan fixes sliding-window logs, the check order, status classes and the `Limited{status, code, retry_after_s}` shape (X2, §7.11), but not the rounding of `retry_after_s`, whether a windowed 503 carries `Retry-After`, or whether a request that passes the limiter and is later answered 409 or 422 still counts. | `retry_after_s` is an integer rounded up, at least 1; `Retry-After` on windowed 503 only (not on the global active cap); every admitted request counts. |
| G8 | No endpoint lists mock drafts or the inbox. | Inbox mirror constant in `app.js` with a parity test. Drafts panel built from the approved `permission_request` preview held in page memory and confirmed by the completed `create_email_draft` step (`draft_state saved_unsent`); lost on reload; the grant id never appears client-side. |
| G12 | The ghost art file names and state class names are not specified. | The page sets `data-state` on the ghost element from its own state; names come from `assets/` when it exists. |
| G16 | "`voice/` hardware paths" (plan §7.8 rule 10) is ambiguous; the voice gateway is not needed in demo mode. | Only `voice.command_schema` is imported; `voice_gateway` is not started; `voice` status `off`/`demo`. |
| G17 | The page cannot read configuration: the consent text (30 min), the 500 character limit, the reconnect attempt limit and the access-code prompt are constants. | Constants in `app.js` with a policy-parity test; the server stays authoritative; access code prompt shown only after a 403 with the session issue message (no extra field). |
| G18 | Owner of `DEMO_MAX_SESSIONS` enforcement. | `SessionManager` enforces; the store caps defensively with the same value. |
| G19 | Error code for a draft over the cap or size is not defined. | `tool_exception` with safe message `draft_limit`. |
| G21 | The memory bound for the issuance table is not given. | `4 * DEMO_MAX_SESSIONS` keys, LRU. |
| G22 | The vocabulary of `ConfirmationPreview.warnings` is only exemplified. | Known strings mapped to fixed text, others shown as plain text. |

### Gaps resolved by the plan

| # | Was | Settled by |
|---|---|---|
| G1 | Purge-hook interface | §7.12 X1: `SessionManager.register_purge_hook(fn(session_id))`, `EVT_TASK_CANCEL {task_id, all:false, reason:"cancel", session_id}` (§7.10) |
| G2 | `client_ip` rule | §7.6 rule 7. Only the deploy-time check of `TRUSTED_PROXY_HOPS` remains (`cloud-run-deployment`, X15) |
| G3 | Gemini counting hook | §7.12 X2: `check_gemini_budget()` before, `record_gemini_call()` on every outbound request including retries |
| G5 | Route wiring of the limiter | §7.12 X2, X18: `admit_task(request, session)` calls `check_task(session_id, ip)`, after authentication and before body validation |
| G6 | Tool-mode switch API and parameter-model location | §7.12 X10: `mcp_server/params.py`; `build_simulated_handlers(deps)` registered by the switch (P2) |
| G7 | Shared helper names | §7.12 X10: `build_email_content`, `suspicious_flags`, `trim_messages` in `execution/email_content.py`; `simulated.py` never imports `tools.py` |
| G9 | Missed `permission_request` after reconnect | §7.4 replay on `hello`, §7.12 X16 |
| G10 | Static serving and mounting | §7.12 X7: scaffold owns the mount table and `/assets/`; `mode.install` registers the judge page files and the purge hook; static GETs need only the Host allowlist |
| G11 | CSP and guard checks | §7.12 X8 (CSP set by Security); the guard checks are listed in requirements 1.3 and 1.5 |
| G13 | `expires_at` unit | §7.12 X4: unix seconds (float) everywhere |
| G14 | Task ownership and retention | §7.12 X1: `TaskOwners` implemented by the TaskManager; the store's `register_task` is called by the TaskManager |
| G15 | Demo reads of status, settings, browser status | §7.3: readable with demo-safe values; mutating routes stay 403 |
| G20 | `execution-layer` task dates | stale; removed |
