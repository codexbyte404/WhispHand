# Design Document

## Overview

`project-scaffold` (P1, Thu 12 Nov 2026) builds the base that every later spec uses: repo layout and hygiene, uv and pnpm workspaces, one settings table with fail-fast startup guards for the two runtime modes, the closed-set event bus, shared types and data-only models with a TypeScript mirror and contract snapshot, a WebSocket hub with per-session routing, a FastAPI app assembly with `/healthz`, mode-specific static mounts and named middleware hook points, a local-only launcher, the dashboard, overlay, demo page and assets shells, a structural import-graph helper, Kiro agents and hooks, and first-run Gemini model selection. Authority: `docs/architecture-plan.md` v2.1 (§2.4, §3.9, §3.10, §4, §5, §6, §7.1-7.4, §7.7, §7.8, §7.10, §7.11, §8.1, §8.7, §9.3, §9.4, §11.3, §12) and `docs/privacy-and-egress-policy.md`. Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST.

Design principles:

1. Plain and small. No runtime dependency beyond plan §6. The frontend adds only dev dependencies (Vitest, jsdom, Testing Library) and no router library.
2. Core has no security logic. `backend/core/` calls `SecurityPort`; `backend/security/` (P2) implements it. Until then `FailClosedSecurity` denies everything.
3. One table of constants (`config.py`). No module hard-codes a plan number.
4. Fail closed and loud. A mode/host/tool-mode mismatch, a missing demo key, or a data dir inside the repo or OneDrive stops startup with a message that never contains a secret.
5. No invented contract. P1 creates `GET /healthz`, `GET /api/status` and the `/ws/events` endpoint, all from the plan (`/ws/camera` is `gesture-engine`'s, plan §3.10). Names the plan does not define are listed in "Scaffold-only names" and must be reconciled.
6. Core never logs payload content. Bus and hub log topic or type, ids and sizes.
7. Demo mode imports no hardware code. The lazy-import convention is enforced by a structural helper, not by discipline alone.

## Architecture

```mermaid
flowchart LR
    subgraph Local mode only
      L[launcher.py] -->|in-process| U[uvicorn 127.0.0.1:BACKEND_PORT]
      L -->|fragment #launch=token| C[Chrome dashboard]
      L -->|env: BASE_URL, LAUNCH_TOKEN| E[Electron overlay shell]
    end
    D[Container: uvicorn backend.main:app] -->|demo mode, no launcher| A
    U --> A["app = create_app()"]
    A --> G[LoopbackGuard, local only]
    G --> BL[BodyLimit]
    BL --> SP[SecurityPort.install: Host/Origin/CSRF/CORS, security headers]
    SP --> R["/healthz, /api/status, /ws/events"]
    SP --> M["mount table (one per mode), mount_static"]
    R --> ST[StatusAggregator]
    R --> H[WsHub]
    CAP[capture thread and other threads] -->|publish, thread-safe| B[EventBus]
    B -->|call_soon_threadsafe| LOOP[asyncio loop handlers]
    LOOP --> H
    H -->|envelope, per-session routing| C
    H -->|envelope| E
    A --> CFG[config.Settings and startup guards]
```

### Process model

One FastAPI process (plan §2.1). In local mode the launcher runs uvicorn in its own Python process so shutdown is a single `server.should_exit`; Chrome (dashboard) and Electron (overlay) are separate processes; the Playwright Gmail Chrome is created later by `execution-layer`. In demo mode there is no launcher, no Chrome and no Electron: the container runs uvicorn directly with `uvicorn backend.main:app` (no `--factory`, plan X23); `cloud-run-deployment` defines the exact command, host and port arguments.

### Repository layout (P1 deliverables)

```
WhispHand/
├── .kiro/{specs/, steering/, agents/{vision-engineer,agent-systems-engineer,qa-engineer,security-engineer}.*, hooks/*.json}
├── docs/{architecture-plan.md, privacy-and-egress-policy.md, kiro-usage.md, kiro-evidence/README.md}
├── backend/
│   ├── __init__.py  main.py  config.py  launcher.py        # package `backend`, run from the repo root
│   ├── core/{__init__.py, event_bus.py, ws_hub.py, types.py, status.py, security_port.py, dpi.py, logging_setup.py}
│   ├── tools/{__init__.py, prereqs.py, select_gemini_model.py}
│   ├── fusion/{__init__.py, models.py}            # data-only models
│   ├── voice/{__init__.py, command_schema.py}     # ParsedIntent, data only
│   ├── orchestrator/{__init__.py, state.py}       # data-only models
│   ├── security/{__init__.py, models.py}          # data-only: ConfirmationPreview, PendingConfirmation, ConfirmationOutcome
│   ├── llm/{__init__.py, models.py}               # data-only: VisionResult
│   ├── vision/ execution/ mcp_server/ demo/       # __init__.py only (mcp_server/params.py is execution-layer, P2)
│   └── tests/{conftest.py, helpers/import_graph.py, contracts/{registry.py, schema_snapshot.json}, test_*.py}
├── frontend/{package.json, vite.config.ts, tailwind.config.js, postcss.config.js, tsconfig.json, index.html,
│            src/{main.tsx, routes/Dashboard.tsx, types/index.ts, styles/globals.css}}
├── overlay/{package.json, main.js, preload.js, renderer/{ghost.html, common.js}}   # plain JavaScript, no build step
├── demo/{index.html, app.js, app.css}
├── assets/{theme.css, ghost/{ghost.svg, ghost-states.css}}
├── tests/js/{overlay/*.test.js, demo/*.test.js}      # plain-JS Vitest tests (gap G15)
├── pyproject.toml  uv.lock                           # uv root (plan X14), single source of Python dependencies
├── package.json  pnpm-workspace.yaml  vitest.config.ts   # pnpm workspace root
├── requirements.txt                                  # exported from pyproject.toml (core only)
├── .gitignore  .env.example  README.md  LICENSE
```
`core/presence.py` belongs to `frontend-experience`, and `core/input_router.py` is reserved for `ai-orchestrator` (created in P3, plan §2.4). Neither is created in P1, and no P1 module imports `backend.core.input_router`; the typed-input path (`POST /api/task`) enters through that module later. `backend/demo/` holds `__init__.py` only; `demo-mode` fills it. `dist/` and `node_modules/` are build output and not committed.

### Import path decision

Plan §5 and X14: `pyproject.toml`, `uv.lock` and `requirements.txt` live at the repository root, and `backend/` is an importable package (`backend/__init__.py`) run from the root: `uvicorn backend.main:app` (plan X23: `backend/main.py` defines `create_app()` and the module-level `app = create_app()`; no `--factory`; tests call `create_app()`), `python -m backend.launcher`, `uv run ...`. pytest sets `pythonpath = ["."]` (the repo root) so `import backend.x` works. uv is configured with `package = false`. There is no `backend/pyproject.toml`, no `backend/uv.lock` and no `--project backend` flag anywhere.

### Dependency sets and uv variants

```toml
[project]            # core, installed in both modes and in the Docker image
dependencies = ["fastapi", "uvicorn[standard]", "websockets", "google-genai", "mcp",
                "pydantic>=2", "pydantic-settings", "python-dotenv"]
[project.optional-dependencies]
local = ["opencv-python", "mediapipe", "pyautogui", "pywinauto", "playwright", "pillow"]
[dependency-groups]
dev = ["pytest", "pytest-asyncio", "hypothesis", "ruff", "httpx"]
[tool.uv]
package = false
```
Version bounds are chosen at task time after `uv lock` (wheel availability). `google-generativeai` is absent.

| Use | Command (repo root) | Installs |
|---|---|---|
| Local development | `uv sync --extra local` | core + `local` + `dev` |
| Demo development and CI | `uv sync` | core + `dev`, no hardware package |
| Runtime only | `uv sync --no-dev` | core |

### Requirements export and drift check

```
uv export --no-dev --no-hashes --no-emit-project --locked -o requirements.txt
```
Run from the repo root; the file is committed. `--locked` makes the command fail when `uv.lock` is out of date, so a stale lock cannot produce a plausible file. `test_requirements_export.py` runs the same command into a temporary path and compares bytes with the committed file (normalising line endings). Content assertions: contains `google-genai`; contains none of the six hardware package names, `google-generativeai` or any dev tool. The Dockerfile that installs from this file belongs to `cloud-run-deployment`; Interim rule (gap G2): the plan fixes the contents ("core only, no dev group, no `local` extra, no project itself") but not the flags; `--no-hashes` is used, which the plan allows unless the deployment spec decides otherwise.

### Lazy-import convention and the import-graph helper

| Area | Rule |
|---|---|
| `backend/__init__`, `core/` (except `dpi.py`), `config.py`, `main.py`, `fusion/`, `voice/command_schema.py`, `orchestrator/`, `llm/`, `security/`, `mcp_server/`, `demo/`, `execution/email_content.py` | Import no hardware package anywhere (top level or deferred), directly or transitively. |
| `core/dpi.py` | Only `ctypes`. Imported lazily by `create_app` in local mode and first by `launcher.py`. Never imported in demo mode. |
| `vision/`, `execution/` (except `email_content.py`) | May import hardware libraries, but only when loaded in local mode through `app.state.mode_loaders`. Never imported at top level by anything above. |

`backend/tests/helpers/import_graph.py` (pure AST, no execution of the analysed code):

```
HARDWARE = ("cv2", "mediapipe", "pyautogui", "pywinauto", "playwright", "PIL")
module_imports(path) -> list[ImportRef(root, full, line, deferred: bool, relative: bool)]
reachable_backend_modules(entry: "backend.main", *, include_deferred=True) -> dict[module, via]
find_forbidden(entries, forbidden=HARDWARE|{"backend.core.dpi","backend.vision","backend.execution.browser"}) -> list[Chain]
Chain = [entry, ..., offending_module, forbidden_name]      # printed in the failure message
```
Resolution: `import a.b`, `from a import b` (b may be a module or a name; both candidates are tried), relative imports resolved against the package path; names that are not files under `backend/` are third-party roots. A second, dynamic test starts a subprocess with `WHISPHAND_MODE=demo` and a core-only environment, builds the app, and asserts that no forbidden root is in `sys.modules` (AT-17 uses both). `demo-mode` and `cloud-run-deployment` reuse the helper; the Docker image inspection is theirs.

### Startup sequence (launcher, local mode only)

```
ensure_dpi_aware()                          # first statement; launcher is local-only
settings = load_settings()                  # guards (§ Startup guards); mode must be "local" else exit 4
results  = prereqs.check_all(settings)      # fatal -> exit 3 or 5; warnings printed
assert_port_free(127.0.0.1, port)           # exit 2, no SO_REUSEADDR
import backend.main                        # builds the module-level app (no sockets, no hardware); same env, same settings\nsecurity = backend.main.app.state.security  # built by build_security in create_app. P1: FailClosedSecurity. P2 swaps build_security.
server   = uvicorn.Server(Config("backend.main:app",
                                 host="127.0.0.1", port=port, access_log=False))
task     = start(server.serve())
await server.started (<= LAUNCHER_READY_TIMEOUT_S)
try:    t_dash, t_over = security.issue_launch_token("dashboard"), security.issue_launch_token("overlay")
except SecurityNotInstalled: t_dash = t_over = None ; log one notice
open_chrome(url + ("#launch=" + t_dash if t_dash))
overlay = start_electron(env={WHISPHAND_BASE_URL, WHISPHAND_LAUNCH_TOKEN: t_over}) if available
wait(server task | signal) ; shutdown(): server.should_exit; overlay.terminate -> kill after grace
```

### Startup guards (fail fast, in `Settings` validators and `create_app`)

```
local : BIND_HOST == "127.0.0.1"                    else error(BIND_HOST, "local mode binds 127.0.0.1 only")
        TOOL_MODE == "live" and not LIVE_TOOLS_AVAILABLE -> error(TOOL_MODE, "live tools not available yet")
        DATA_DIR outside REPO_ROOT and not under OneDrive
demo  : TOOL_MODE == "simulated"                    else error(TOOL_MODE, "demo mode forces simulated tools")
        ALLOWED_HOSTS non-empty and ALLOWED_ORIGINS non-empty
        GEMINI_API_KEY present and non-empty         (message never prints it)
        BIND_HOST in ("127.0.0.1", "0.0.0.0")
both  : MAX_ACTIVE_TASKS == 1 ; GHOST_SIZE_PX clamped to [120,160] (no error)
```
`LIVE_TOOLS_AVAILABLE` is a module constant in `config.py`, false in P1; `execution-layer` flips it in P8 (gap G4). `format_config_error(exc)` prints the field name and the rule only; the launcher and the entry module map any failure to exit code 4.

## Components and Interfaces

### `config.py`

```
class Settings(BaseSettings):            # pydantic-settings, frozen, extra="ignore", env_file=<repo>/.env
    ... fields from the Settings table ...
    @model_validator(mode="after")       # the startup guards above
    effective_port, effective_allowed_hosts, effective_allowed_origins, cookie_secure
    chrome_profile_dir -> DATA_DIR/"chrome-profile"       # local mode
    settings_path      -> DATA_DIR/"settings.json"
    audit_log_path     -> DATA_DIR/"logs"/"security_audit.log"
get_settings() -> Settings               # lru_cache; tests build Settings(...) explicitly
LIVE_TOOLS_AVAILABLE = False             # flipped by execution-layer in P8
```
Environment names equal field names (no prefix). `GEMINI_API_KEY` is `SecretStr | None`.

### `core/dpi.py` (local mode only)

```
ensure_dpi_aware() -> DpiResult("per_monitor_v2"|"per_monitor"|"system"|"failed"|"not_windows")
  not Windows            -> not_windows
  try SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)
  else shcore.SetProcessDpiAwareness(2)
  else user32.SetProcessDPIAware()
  "access denied" means already set -> query the current context and report it (idempotent)
```

### `core/logging_setup.py`

```
install_logging(settings) -> Redactor
Redactor.add_secret(value)     # security registers launch tokens, session ids and CSRF tokens; create_app registers GEMINI_API_KEY
RedactingFilter                # replaces registered secrets and r"AIza[0-9A-Za-z_\-]{35}" with "***"
```

### `core/types.py` (exactly plan §7.2)

```
ErrorCode = Literal[ ...the 24 codes of plan §7.7... ]
ErrorInfo        code: ErrorCode; message: str; retryable: bool
ToolInvocation   task_id: str; step_index: int; tool: str; parameters: dict; grant_id: str|None
                 for_step_tool: str|None; for_step_parameters: dict|None; for_step_context: dict|None
ToolResult       ok: bool; data: dict; error: ErrorInfo|None
CancellationToken  cancelled: bool; reason: "cancel"|"estop"|None; wait(timeout_s) -> bool   # True if cancelled during the wait
                   cancel(reason) -> None                                                   # idempotent; called by the TaskManager only (plan §7.2)
ModuleStatus     state: "off"|"starting"|"ready"|"degraded"|"error"|"locked"; detail: str|None; since: float
BrowserStatus    state: "not_initialized"|"needs_login"|"ready"|"launching"|"crashed"|"closed"
                 detail: "profile_in_use"|"chrome_not_found"|"login_expired"|"crash_restart_failed"|"setup_running"|None
                 since: float; restart_count: int
ConsentState     transcripts_to_llm: bool; email_content_to_llm: bool; screenshot_crops_to_llm: bool; cloud_speech: bool

class TaskOwners(Protocol):            # plan X1; implemented by the TaskManager (ai-orchestrator), used by Security's route guards
    register(task_id: str, session_id: str|None) -> None       # owner key None in local mode (X17)
    owner_of(task_id: str)                                       # return for an unknown task: gap G17
    forget(task_id: str) -> None
SessionPurgeHook = Callable[[str], None]    # fn(session_id); registered through SecurityPort.register_purge_hook (plan X1)
```
`ConsentState` defaults are all false (plan §7.9). `ToolInvocation.for_step_*` (tool, parameters, context) are documented as set only by the Executor for `request_confirmation` (plan §7.2); `for_step_context` is display-only and never part of `action_hash`; P1 does not enforce either rule. `CancellationToken` is a plain class backed by `threading.Event` (not a Pydantic model); the contract registry records it as "class, not mirrored". `TaskOwners` and `SessionPurgeHook` are definitions only, with no implementation and no TypeScript mirror.

### Data-only models (owning files)

| File | Models |
|---|---|
| `fusion/models.py` | `GestureEvent`, `VoiceEvent`, `ScreenTargetRequest`, `ScreenTarget`, `EmailRef`, `MultimodalInput` |
| `voice/command_schema.py` | `ParsedIntent` (intent literal, application, actions, parameters, requires_confirmation, raw_transcript); the intent catalog is added by `voice-engine` |
| `orchestrator/state.py` | `PlannedStep`, `InterpretationResult`, `StepResult`, `TaskStep`, `TaskPlan` (imports `ErrorInfo` from `core/types.py`) |
| `security/models.py` | `ConfirmationPreview` (`kind`, `title`, `fields`, `identified_email`, `warnings`), `PendingConfirmation` (`confirmation_id`, `task_id`, `step_index`, `tool`, `action_hash`, `preview`, `created_at`, `expires_at`, `status`), `ConfirmationOutcome` (`outcome`, `grant_id`); plan §7.2, X14. Data only: the preview is built by Security (P2), never by the LLM |
| `llm/models.py` | `VisionResult` (`description: str`, `role: str|None`, `text: str|None` of at most 200 characters, `confidence: float`; plan §3.5, X11). No other model is added in P1 |

Fields, literals and defaults are copied from plan §7.2. `GestureEvent.session_id`, `VoiceEvent.session_id` and `MultimodalInput.session_id` default to `None` and are server-only. `MultimodalInput.screen_target` and `fused_intent` default to `None`. `TaskStep.status` and `TaskPlan.status` use the literal sets of the plan. No method, validator beyond shape, or I/O is added; the owning specs add logic later by changing the plan first. `security/models.py` and `llm/models.py` hold data models only: no `SafetyGate`, `ConfirmationRegistry`, `EgressGuard`, `GeminiClient` or result type is created in P1, and `mcp_server/params.py` is left to `execution-layer` (P2). The TypeScript mirror adds `ConfirmationPreview`, `PendingConfirmation` and `ConfirmationOutcome`, and a scaffold-owned `PermissionRequestPayload {confirmation_id, step_index, tool, preview, expires_at}` (plan §7.4) used by the dashboard approval modal. `VisionResult` is registered as server-side only and not mirrored. Which `PendingConfirmation` fields reach a client is open (gap G17); the mirror follows plan §7.2 in full until `security-permissions` marks server-only fields.

### `core/event_bus.py`

```
class EventBus:
    bind_loop(loop); close()
    subscribe(topic, handler)      # sync or async handler(payload)
    unsubscribe(topic, handler)
    publish(topic, payload)        # any thread, non-blocking
    stats -> {published, dropped_after_close}

publish(topic, payload):
    if topic not in TOPICS: raise ValueError
    if loop is None: raise BusNotRunning
    if closed: dropped += 1; return
    loop.call_soon_threadsafe(_dispatch, topic, payload)

_dispatch(topic, payload):       # runs on the loop
    for h in list(subs[topic]):
        try: r = h(payload); if awaitable(r): loop.create_task(guard(r))
        except Exception as e: log(topic, type(e).__name__)
```
`call_soon_threadsafe` is FIFO, which gives per-topic order. Payloads are passed by reference and are immutable by contract. The bus has no queue of its own and no persistence. Producers throttle themselves (for example `cursor_state` at 15 Hz, plan §2.2). `TOPICS` is a frozen mapping of the table in "Event bus topics" below; the module exports each `EVT_*` constant.

### `core/ws_hub.py`

```
class WsHub:
    bind_loop(loop); close()                                   # close code 1001
    async accept(ws):                                          # /ws/events only
        res = await security.authenticate_ws(ws, "events")     # security: cookie, Origin, Host, hello within 3 s (X6)
        if isinstance(res, WsReject): await ws.close(res.code); return      # 4401 unauthenticated or hello timeout, 4403 forbidden
        sess = res
        if not admission(sess, open_count(sess.session_id)): await ws.close(1008); return      # socket cap (X6)
        conn = Connection(ws, sess.role, sess.session_id, topics=set(), queue=Queue(WS_SEND_QUEUE_MAX))
        register; await replay(conn)                           # X16, see below; then run reader and writer tasks; unregister on exit
    register_handler(type, handler, roles)                     # handler(conn, envelope)
    set_admission(fn)                                          # default: demo role limited to DEMO_MAX_WS_PER_SESSION
    async broadcast(type, payload, correlation_id=None, *, roles=None, topic=None, session_id=None) -> int
    broadcast_threadsafe(type, payload, correlation_id=None, *, roles=None, topic=None, session_id=None)
    async send(conn, type, payload, correlation_id=None)\n    async send_to_session(session_id, type, payload, correlation_id=None) -> int   # plan X22; local: None = all dashboard sockets; demo: that session only, None dropped and counted; same make_envelope, size check and queue as broadcast
    subscribe(conn, topics)                                    # called by the `control.subscribe` handler; topics "cursor_state", "camera"
    is_subscribed(session_id, topic) -> bool                   # plan §3.10, X12: any open socket of that session subscribed to topic
    purge_session(session_id)                                  # a SessionPurgeHook, registered via security.register_purge_hook at startup
    stats -> {dropped_no_session, dropped_inbound, closed_overflow}

make_envelope(type, payload, correlation_id=None) -> dict:
    require type in WS_TYPES_OUT and isinstance(payload, dict)
    payload = {k: v for k, v in payload.items() if k != "session_id"}       # shallow copy; bus object untouched
    return {"v": 1, "type": type, "id": uuid4().hex, "ts": time.time(),
            "correlation_id": correlation_id, "payload": payload}
```

Reader rules:
- A frame larger than `WS_MAX_MESSAGE_BYTES`, or one that is not a valid envelope, closes the connection with 1007.
- `ping` is answered with `pong`.
- A `demo` connection may send only `hello`, `control`, `ping`, `pong`; other types are dropped and counted before handler lookup. The `control` handler (security) limits it to `cancel_task`.
- Other types go to the registered handler when the connection role is allowed; otherwise the message is counted and dropped.

Writer: one task per connection drains its queue; overflow closes with 1013. `cursor_state` goes only to connections subscribed to `cursor_state`. The hub forwards gesture and cursor data to the UI only and never into Fusion (plan §7.4). Close codes: 4401, 4403, 1007 and 1008 are plan X6; 1013 (overflow) and 1001 (shutdown) are standard codes the plan does not name. The hub sends no camera frames: the binary `/ws/camera` route is `vision/camera_route.py` (`gesture-engine`, plan §3.10, X12), which authenticates through `SecurityPort.authenticate_ws(ws, "camera")` and checks `is_subscribed(session_id, "camera")`.

#### Replay on `hello` (plan §7.4, X16)

```
cache[key]  where key = session_id in demo mode, None in local mode (X17)
    task_update:        latest {plan, correlation_id}                  # active or most recent task of the key
    permission_request: pending {payload, correlation_id, expires_at}  # at most one: one active task per owner (X3)
    system_status:      latest body sent to the key
feed (from the bus, same handlers as live delivery):
    EVT_TASK_UPDATE -> slot task_update ; EVT_CONFIRMATION_REQUESTED -> slot permission_request
    EVT_CONFIRMATION_RESOLVED (same confirmation_id) -> clear permission_request
    system_status re-send -> slot system_status
replay(conn): send system_status (fresh snapshot for conn.session_id, also stored), then task_update, then a permission_request
              whose expires_at > now; nothing else is replayed
purge_session(session_id): del cache[session_id]       # also called on DELETE /api/session, expiry, eviction via the purge hook
```
The cache is bounded by structure (three slots per key; keys are limited by `DEMO_MAX_SESSIONS` in demo mode and are one in local mode) and by deletion on purge. It holds only data the hub already sends to that key, stays in memory, and is never logged.

Routing for per-session types (`task_update`, `permission_request`, `confirmation_resolved`, `activity`, `error`):

```
route(type, payload):
    sid = payload.get("session_id")
    if mode == "demo":
        if sid is None: stats.dropped_no_session += 1; return          # never broadcast
        targets = connections where conn.session_id == sid and conn.role == "demo"
    else:                                                               # local: one owner, session_id is None (X17)
        targets = all connections whose role may receive the type      # routing does not use session_id
    for c in targets: enqueue(make_envelope(type, payload, correlation_id=payload.get("correlation_id")))
```
`correlation_id` is taken from the bus payload (plan §7.10: payload + `correlation_id` + `session_id`). `system_status` and the other server-to-client types go to roles per the table below.

#### Bus to WebSocket mapping

| Bus topic | WS type | Delivered to |
|---|---|---|
| `EVT_GESTURE` | `gesture_event` | `dashboard`, `overlay` (local only) |
| `EVT_CURSOR_STATE` | `cursor_state` | `dashboard` sockets subscribed to `cursor_state` |
| `EVT_TASK_UPDATE` | `task_update` | per-session routing |
| `EVT_ACTIVITY` | `activity` | per-session routing when it carries `session_id` (local: all if none) |
| `EVT_CONFIRMATION_REQUESTED` | `permission_request` | per-session routing |
| `EVT_CONFIRMATION_RESOLVED` | `confirmation_resolved` | per-session routing |
| `EVT_MODULE_STATUS`, `EVT_SETTINGS_CHANGED`, `EVT_CLICK_LOCK_CHANGED`, `EVT_ESTOP`, `EVT_BROWSER_STATUS` | `system_status` (full `GET /api/status` body, rebuilt by `StatusAggregator.snapshot(session_id)`) | local: `dashboard`, `overlay`. Demo: the affected session when the payload carries `session_id` (for example a consent change, X18); otherwise every demo session, each with its own snapshot |
| (`PresenceController` calls `broadcast`) | `whisp_state` | `dashboard`, `overlay` (never `demo`) |
| (any module calls `broadcast`) | `error` | per-session routing |

There are no WebSocket types for module status, settings, consent, click lock, e-stop or browser status; the UI learns about all of them through `system_status` (plan §7.4). A `demo` socket receives `system_status`, `task_update`, `permission_request`, `confirmation_resolved`, `activity`, `error` and `pong` of its own session, and never `gesture_event`, `cursor_state`, `whisp_state` or camera frames. A payload type or topic outside this table is not forwarded.

### `core/security_port.py`

```
class SecurityPort(Protocol):
    def install(self, app: FastAPI) -> None          # Host/Origin/CSRF/CORS middleware, error mapping, security headers (CSP etc.)
    require_session: Callable                         # FastAPI dependency -> Session (401)
    def require_role(self, *roles: str) -> Callable   # FastAPI dependency factory (403)
    async def authenticate_ws(self, ws, channel: Literal["events", "camera"]) -> WsSession | WsReject
                                                      # includes the hello handshake; WsSession{role, session_id}; WsReject{code: 4401|4403} (X6)
    def issue_launch_token(self, role: Literal["dashboard", "overlay"]) -> str     # local mode
    def register_purge_hook(self, fn: SessionPurgeHook) -> None   # plan X1: runs on DELETE /api/session, expiry, eviction
    def status(self) -> ModuleStatus

class FailClosedSecurity:           # P1 default
    install: no-op
    require_session: raises HTTP 401 {"error": {"code": "unauthenticated", "message": "security not installed"}}
    authenticate_ws: returns WsReject(4401)
    issue_launch_token: raises SecurityNotInstalled
    register_purge_hook: accepts the hook and never calls it
    status: ModuleStatus(state="error", detail="not_installed")
```

Hook points that P2 fills: (1) `install(app)`, which is also where security headers and CSP are added (the named middleware hook point, gap G14), (2) `require_session` and `require_role`, (3) `authenticate_ws`, (4) `issue_launch_token`, (4b) `register_purge_hook` (the hub registers `purge_session`; `demo-mode` registers `DemoStore.purge` through the same hook, plan X1), (5) lifespan startup/shutdown through `app.state.lifecycle.add(name, startup, shutdown)`. Demo session issuance (`issue_demo_session`) and the `/api/session` routes are added by security inside `install`; P1 defines no signature for them. The error body shape of plan §7.3 is produced by security's handlers.

### `core/status.py`

```
class StatusResponse(BaseModel):
    version: str; modules: dict[Literal[7 module names], ModuleStatus]       # ModuleStatus from core/types.py
    settings: dict|None; consent: ConsentState|None; estop: dict|None; browser: BrowserStatus|None; speech_mode: str|None
class StatusAggregator:
    register_provider(module, fn: () -> ModuleStatus)
    register_extra(field, fn(session_id))  # settings, consent, estop, browser, speech_mode (owners register later; demo-safe values come from them)
    snapshot(session_id=None) -> StatusResponse     # total: never raises; the body of GET /api/status and of system_status
    notify_changed(module)                # publishes EVT_MODULE_STATUS; the hub re-sends system_status
```
`snapshot()` wraps each provider and extra in try/except. Missing provider: `ModuleStatus("off","not_installed", boot_time)`. Failing provider: `ModuleStatus("error", type(exc).__name__, now)`. Missing or failing extras give `None`. `StatusResponse` is `{version, modules, settings, consent, estop, browser, speech_mode}` (plan §7.3, X5; `settings` is the dict `{camera_enabled, mic_enabled, gesture_control_armed, wake_word_enabled, speech_mode}` owned by security `privacy.py`, typed `dict | None` here). The dashboard store reads settings from `system_status`.

### `main.py`

```
create_app(settings=None, security=None) -> FastAPI:
    settings = settings or get_settings()                    # startup guards run here (exit 4 via entry point)
    if settings.WHISPHAND_MODE == "local":
        from backend.core.dpi import ensure_dpi_aware; ensure_dpi_aware()    # before any mode loader; never imported in demo
    security = security or build_security(settings)
    app = FastAPI(lifespan=lifespan)                         # demo: docs_url=None, redoc_url=None, openapi_url=None (X7)
    if local: app.add_middleware(LoopbackGuard)              # outermost: non-loopback client -> 403, ws -> 1008 (implements the §8.1 bind rule)
    app.add_middleware(BodyLimit, MAX_REQUEST_BODY_BYTES)    # 413
    security.install(app)                                    # P2: Host, Origin, CSRF, CORS, error mapping, security headers
    app.add_api_route("/healthz", healthz, methods=["GET"])  # unauthenticated: {"status","mode","version"}
    api = APIRouter(prefix="/api", dependencies=[Depends(security.require_session)])
    api.add_api_route("/status", status_route, methods=["GET"])
    app.include_router(api)
    app.add_api_websocket_route("/ws/events", hub.accept)    # /ws/camera belongs to gesture-engine (vision/camera_route.py)
    mounts = build_mount_table(settings)                     # the single table, below
    if demo: lazily import backend.demo.mode; if it defines install: install(app, mounts)   # absent in P1
    mount_static(app, mounts)                                # the only place a directory is served; after every route
    app.state: settings, security, bus, hub, status, lifecycle, mode_loaders, mounts\napp = create_app()                                           # module level (plan X23): builds the app object only; no thread, socket, hardware or network at import; startup work is in lifespan. uvicorn runs backend.main:app, tests call create_app(settings, FakeSecurity)
lifespan: install_logging(+ add_secret(GEMINI_API_KEY)) -> mkdir DATA_DIR (local) -> bus.bind_loop -> hub.bind_loop
          -> lifecycle.startup(in order) [-> run mode_loaders only if local]
          ... yield ...
          lifecycle.shutdown(reverse) -> hub.close -> bus.close
```

Static mounts. `create_app` owns one `MountTable` (an ordered mapping `path -> MountEntry(directory, owner, spa_fallback)`), filled by `build_mount_table(settings)` and mounted only by `mount_static`:

| Path | Local mode (owner) | Demo mode (owner) |
|---|---|---|
| `/` | `frontend/dist` (Vite `assetsDir="app"`), SPA fallback to `index.html` (scaffold, content `frontend-experience`) | `demo/` (index fallback) (scaffold entry, content `demo-mode`) |
| `/overlay/` | `overlay/renderer/` (scaffold, content `frontend-experience`) | not in the table (404) |
| `/assets/` | `assets/` | `assets/` |
| `/healthz`, `/api`, `/ws` | routes, never shadowed | same |

Contract for other specs: no spec calls `app.mount` or builds a static-file handler. `MountTable.add(path, directory, owner)` raises `MountConflict` when the path already has an entry or would shadow `/api`, `/ws` or `/healthz`. The demo-mode hook `backend/demo/mode.install(app, mounts)` receives the table and the app only to register files and hooks it is given: it may `add` an entry for a new path and may call `app.state.lifecycle.add`; it never mounts and never replaces the `/` entry. If a directory does not exist (for example `frontend/dist` before a build), its entry is skipped and the path returns 404. The SPA fallback applies to `GET` requests that do not start with `/api`, `/ws`, `/healthz`, `/assets/` or `/overlay/`. Static GETs are covered by the Host allowlist of security (plan X7), not by the scaffold.

`LoopbackGuard` is a pure ASGI middleware, installed in local mode only, and is the startup-time implementation of the bind rule of plan §8.1 ("the server binds `127.0.0.1` only and refuses any other `BIND_HOST`"); it adds no contract. It checks `scope["client"][0]` against `{"127.0.0.1", "::1"}` (`::1` is accepted as a client address only; binding stays `127.0.0.1`). It is a backstop for anyone who starts uvicorn directly with a non-loopback host, and it does not replace security's Host check. `BodyLimit` checks `Content-Length` and counts streamed bytes.

### `launcher.py`

```
main(argv) -> int:
    ensure_dpi_aware()                         # first statement
    flags: --no-overlay --no-dashboard --dev --port N
    if mode == "demo": print "demo mode has no launcher; run uvicorn directly (see deploy/cloudrun.md)"; return 4
    returns exit code per the table in Data Models
find_chrome() -> (path, major) | None:
    registry HKCU/HKLM \Software\Google\Chrome\BLBeacon "version", then App Paths \chrome.exe,
    then known install dirs; version from registry or the exe VersionInfo
find_electron() -> path | None:   overlay/node_modules/.bin/electron(.cmd) or electron/dist/electron.exe
open_chrome(path, url):  subprocess.Popen([chrome, "--new-window", url]) ; argv never logged
start_electron(path, env): subprocess.Popen([electron, "overlay"], env={**os.environ, WHISPHAND_BASE_URL, WHISPHAND_LAUNCH_TOKEN, GHOST_SIZE_PX})
    # GHOST_SIZE_PX (the clamped settings value) is passed through the environment as plan X13 requires; the ghost itself is frontend-experience
shutdown handlers: signal SIGINT, SIGBREAK, console close (SetConsoleCtrlHandler)
```
Chrome opens in the user's default profile; this is the dashboard Chrome and is not the Gmail automation profile (plan §9.3). Process creation errors map to exit code 3 (Chrome) or to a skipped overlay (Electron). A token placed in the Chrome command line is visible to other processes of the same Windows user for its 60 s life; the plan's residual-risk statement (§8.1) covers this.

### `tools/prereqs.py` (standard library only)

```
check_all(settings=None) -> list[Check(name, status: ok|warn|fail, detail, fix)]
checks: python>=3.11 (upper bound from pyproject), uv, pnpm, node, git, chrome (found, major>=139),
        electron binary, long paths (HKLM\SYSTEM\CurrentControlSet\Control\FileSystem LongPathsEnabled), repo under OneDrive
CLI: python backend/tools/prereqs.py  -> prints table, exit 0 (no fail) or 5
```

### `tools/select_gemini_model.py`

```
main(argv): read GEMINI_API_KEY from env or repo .env (never print)
    GET https://generativelanguage.googleapis.com/v1beta/models   (page through pageToken)
        header x-goog-api-key: <key>   (key in header only, never in URL or logs)
    parse(models) -> [ModelInfo(id=name without "models/" prefix, methods)]
    keep entries whose supportedGenerationMethods includes "generateContent"
    recommended = ids containing "flash" (covers Flash and Flash-Lite)
    choose: --model ID | interactive number | (none flash: show all)
    write_env_value(".env", "GEMINI_MODEL", id)   # read lines, replace or append, temp file + os.replace
    print "GEMINI_MODEL set. Model ids and free-tier quotas change; re-run this tool if the preflight reports the model missing."
```
HTTP uses `httpx` (dev group) so the runtime dependency set stays as in plan §6 and `google-genai` stays inside `GeminiClient`. The REST route and field names are verified against current Gemini API docs when the task runs (they are not part of the WhispHand contract).

### pnpm workspace, dashboard shell, overlay, demo and assets

```
package.json (root, private)   devDependencies: vitest, jsdom ; scripts: test = "vitest run"
pnpm-workspace.yaml            packages: [frontend, overlay]       # demo/ and assets/ are plain folders, not packages
vitest.config.ts (root)        projects:
                                 dashboard: jsdom, include frontend/src/**/*.test.{ts,tsx}, setupFiles testing-library
                                 plain:     jsdom, include tests/js/**/*.test.js
frontend/vite.config.ts   build: {assetsDir: "app"}
                          server: {host: "localhost", port: 5173,
                                   proxy: {"/api": {target: "http://127.0.0.1:BACKEND_PORT", changeOrigin: true},
                                           "/ws":  {target: "ws://127.0.0.1:BACKEND_PORT", ws: true, changeOrigin: true}}}
frontend/src/main.tsx     renders <Dashboard/> only (no router, no Overlay route)
frontend/src/types/index.ts   mirrors of core/types.py, fusion/models.py, voice/command_schema.py, orchestrator/state.py models,
                              WsEnvelope<T>, StatusResponse, isWsEnvelope(x)
overlay/package.json      main: "main.js"; devDependencies: electron; scripts: start = "electron ."; pnpm onlyBuiltDependencies: ["electron"]
overlay/main.js           app.whenReady -> new BrowserWindow(default) -> loadURL(BASE_URL + "/overlay/ghost.html"); window-all-closed -> app.quit()
overlay/preload.js        contextBridge.exposeInMainWorld("whisphand", {launchToken, baseUrl}) read from process.env
overlay/renderer/ghost.html, common.js    minimal page and ES module exporting readBridge(win)
demo/index.html, app.js, app.css          title, "simulated, nothing is sent" label, textContent only; app.js exports a pure helper
assets/theme.css          :root custom properties (dark theme tokens)
assets/ghost/ghost.svg, ghost-states.css   base art and state class names (listening ... blocked)
```
With the proxy and `changeOrigin`, the backend sees `Host: 127.0.0.1:<port>` and `Origin: http://localhost:5173` in dev, which matches plan §8.1. Cookies set through the proxy belong to `localhost:5173`, so the dev session is same-origin. The overlay is plain JavaScript with no build step, so there is no `main.ts`, `preload.ts` or `tsconfig.json` in `overlay/`. JS tests live in `tests/js/` because the backend serves `demo/` and `overlay/renderer/` as static content (gap G15).

### Contract-sync checker

```
backend/tests/contracts/registry.py
    CONTRACTS = [Contract(name, "backend.fusion.models:GestureEvent", owner="project-scaffold",
                          ts_name="GestureEvent", server_only=("session_id",)), ...]
    # later specs append: security models, llm models ...
schema_of(contract) -> model.model_json_schema(mode="serialization")   # sorted, canonical JSON
snapshot = backend/tests/contracts/schema_snapshot.json   # {name: schema}
test_snapshot: for each contract whose module imports: compare schema_of with snapshot[name]
    diff -> fail with model name, added/removed/changed property names
    UPDATE_CONTRACT_SNAPSHOT=1 rewrites the file (deliberate, reviewed in the diff)
test_ts_mirror: parse `export interface X { a: T; b?: T }` blocks of frontend/src/types/index.ts with a small
    brace-matching regex; compare property-name sets with schema["properties"] minus server_only; report missing and extra
module missing  -> pending (listed with owner), not a failure; module present, snapshot entry absent -> fail
```
Registered in P1: every model of Requirement 8 criteria 1, 3 and 6 (except `CancellationToken`, `TaskOwners` and `SessionPurgeHook`, which are classes, protocols or types and are recorded as not mirrored; `VisionResult` is registered with `mirrored=False`), `PermissionRequestPayload`, `StatusResponse` (with `settings`) and `WsEnvelope`. `WsEnvelope` is a generic-free model with `payload: dict`; the TS mirror is `WsEnvelope<T = unknown>`, compared by field names.

### Kiro agents and hooks (purpose and scope only)

| Agent | Purpose | Scope |
|---|---|---|
| `vision-engineer` | Build and tune camera, MediaPipe tracking, gesture state machine and cursor control | `backend/vision/`, `gesture-engine` spec, frame fixtures. Not security, not fusion. |
| `agent-systems-engineer` | Build orchestrator, planner, grammar, Gemini client, MCP tools | `backend/orchestrator/`, `backend/llm/`, `backend/mcp_server/`, `ai-orchestrator` and `execution-layer` specs |
| `qa-engineer` | Write and review tests, property tests, fixtures, acceptance matrix coverage | `backend/tests/`, `frontend` tests, `tests/js/`, plan §11.3. Does not change production code except for testability, with a note. |
| `security-engineer` | Build and review security, privacy and egress controls | `backend/security/`, `security-permissions` spec, `steering/security.md`, privacy policy |

Every agent file states: the plan is the authority, never edit `docs/architecture-plan.md`, follow steering, and do not exceed its scope. The file format and fields follow current Kiro agent documentation, confirmed when the task runs.

| Hook (via `createHook`) | Trigger and matcher | Action |
|---|---|---|
| `lint-python-on-save` | `PostFileSave`, `backend[\\/].*\.py$` | command `uv run ruff check backend`, timeout 60 |
| `test-python-on-save` | `PostFileSave`, `backend[\\/](?!tests).*\.py$` and `backend[\\/]tests[\\/].*\.py$` | command `uv run pytest -q -m "not live" -x`, timeout 120 |
| `check-frontend-on-save` | `PostFileSave`, `(frontend[\\/]src[\\/].*\.(ts|tsx)|overlay[\\/]renderer[\\/].*\.js|demo[\\/].*\.js)$` | command `pnpm --dir frontend typecheck` then `pnpm test`, timeout 120 |
| `spec-sync-reminder` | `PostFileSave`, `docs[\\/]architecture-plan\.md$` | `agent` action: remind to update affected specs and steering and list the spec inventory (plan §10) |

### README outline

1. What WhispHand is (3 lines), the hosted demo link (pending until the first deploy) and the phase status table against plan §12. 2. Privacy summary and link to the policy. 3. Prerequisites checklist. 4. Quick start: `python backend/tools/prereqs.py`, `uv sync --extra local` (or the demo/CI variant), `pnpm install`, copy `.env.example` to `.env`, set key, run model selection, run `uv run python -m backend.launcher`. 5. Gmail profile setup (pointer to `execution-layer`). 6. Tests and lint. 7. Project layout. 8. Cloud Run: link to `deploy/cloudrun.md`; demo mode has no launcher, the container runs uvicorn directly; `requirements.txt` export command. 9. Kiro usage (`docs/kiro-usage.md`). 10. Demos (`docs/demo-script.md`, later). 11. Troubleshooting table. 12. License.

## Data Models

### Settings table (`config.py`, one source of constants)

"Source" is the plan section, or **scaffold** when the plan gives no name or value (listed in the gap report). Every default below equals the plan.

| Field | Default | Source |
|---|---|---|
| `WHISPHAND_MODE` | `"local"` (`"local"` or `"demo"`) | §7.11 |
| `TOOL_MODE` | `"simulated"` (`"live"` refused: always in demo, in local until `LIVE_TOOLS_AVAILABLE`) | §7.5, §7.11 |
| `INPUT_PATH` | `"direct"` (`"fusion"` from P7) | §2.4, §7.11 |
| `BIND_HOST` | `"127.0.0.1"` (local: only value; demo: also `"0.0.0.0"`) | §7.11, §8.1 |
| `BACKEND_PORT` | `8000` | §7.11 |
| `PORT` | none (demo: injected by Cloud Run, 8080); effective port = `PORT` in demo, `BACKEND_PORT` in local | §7.11 |
| `ALLOWED_HOSTS` | local: derived `127.0.0.1:<port>`, `localhost:<port>`; demo: explicit comma-separated list, empty aborts startup | §7.11 |
| `ALLOWED_ORIGINS` | local: derived served origin(s), plus `http://localhost:5173` when `APP_ENV=dev`; demo: explicit list, empty aborts startup | §7.11, §8.1 |
| `GEMINI_API_KEY` | none, `SecretStr`; required non-empty in demo | §7.11, §8.7 |
| `TRUSTED_PROXY_HOPS` | `1` (demo only, n/a in local). The scaffold holds the key; the rule that uses it (`client_ip`: entry at position `len − TRUSTED_PROXY_HOPS` of `X-Forwarded-For`, then the socket peer, then `"unknown"`) is plan §7.6 rule 7, owned by `security-permissions`; the deployment spec verifies it on the real service | §7.11, §7.6 rule 7 |
| `MAX_INPUT_CHARS` | `500` (local; typed text after trim; demo uses `DEMO_MAX_INPUT_CHARS`; enforced by `input_router`, X19) | §7.11 |
| `FUSION_GESTURE_TYPES` | `{"activate", "click"}` | §7.11 |
| `GESTURE_BUFFER_MAX` | `8` | §7.11 |
| `PARTITION_IDLE_MS` | `15000` | §7.11 |
| `DEICTIC_PATTERNS` | list of strings; config key only. The default list is defined in the `multimodal-fusion` design and set there in the task that creates it; the P1 test asserts the key exists and is a list | §7.11 |
| `DESKTOP_ACTION_MAX_MS` | `15000` (local only; vision's watchdog for `EVT_DESKTOP_ACTION`) | §7.10, §7.11 |
| `GHOST_SIZE_PX` | `140`, clamped to 120-160 (local only; passed to Electron through the environment, X13) | §7.11 |
| `WAKE_IDLE_MS` | `8000` (local only; wake session idle timeout, inclusive) | §7.11 |
| `APP_ENV` | `"prod"` (`"dev"`, `"test"`) | scaffold (gap G3), dev origin from §8.1 |
| `VITE_DEV_PORT` | `5173` | §8.1 |
| `DATA_DIR` | `%LOCALAPPDATA%\WhispHand` (local only) | §5, §9.3 |
| `DEMO_MAX_INPUT_CHARS` | `500` (demo; max `text` length) | §7.11 |
| `DEMO_SESSIONS_PER_IP_PER_HOUR` | `20` | §7.11 |
| `DEMO_TASKS_PER_SESSION_PER_10MIN` | `6` | §7.11 |
| `DEMO_TASKS_PER_IP_PER_10MIN` | `12` | §7.11 |
| `DEMO_GLOBAL_TASKS_PER_HOUR` | `120` | §7.11 |
| `DEMO_GLOBAL_TASKS_PER_DAY` | `1000` | §7.11 |
| `DEMO_GLOBAL_GEMINI_CALLS_PER_DAY` | `2000` | §7.11 |
| `DEMO_MAX_ACTIVE_TASKS_GLOBAL` | `5` | §7.11 |
| `DEMO_MAX_SESSIONS` | `200` | §7.11 |
| `DEMO_SESSION_IDLE_MIN` | `30` | §7.11 |
| `DEMO_SESSION_MAX_MIN` | `120` | §7.11 |
| `DEMO_TASK_TTL_MIN` | `30` | §7.11 |
| `DEMO_MAX_WS_PER_SESSION` | `2` | §7.11 |
| `DEMO_MAX_DRAFTS_PER_SESSION` | `10` (each draft at most 8 KB) | §7.11 |
| `DEMO_ACCESS_CODE` | unset, `SecretStr` | §7.11 |
| `GEMINI_MODEL` | `""` (set at first run, no id in code) | §6 |
| `GEMINI_TIMEOUT_S` | interpret 20, compose 30, vision 15 (one key with three values; parsed as `interpret=20,compose=30,vision=15`) | §6 (gap G16) |
| `GEMINI_MAX_RPM` | `10` | §6 |
| `GEMINI_MAX_RETRIES` | `2` (backoff 1 s, 2 s plus jitter) | §6 |
| `GEMINI_RETRY_BACKOFF_S` | `(1.0, 2.0)` | scaffold (gap G16), values from §6 |
| `GEMINI_SCHEMA_REPAIR_RETRIES` | `1` | §6 |
| `MAX_LLM_CALLS_PER_TASK` | `3` | §6 |
| `LLM_BREAKER_FAILURES` | `3` | scaffold name (gap G16), value from §6 |
| `LLM_BREAKER_OPEN_S` | `30` | scaffold name (gap G16), value from §6 |
| `SEARCH_URL_TEMPLATE` | `https://www.google.com/search?q={query}` | §6 |
| `CORRELATION_WINDOW_MS` | `2000` | §2.3 |
| `POINT_DWELL_MS` | `600` | §2.2 |
| `POINT_STABILITY_RADIUS_PX` | `40` | §2.2 |
| `POINT_MIN_CONFIDENCE` | `0.7` | §2.2 |
| `POINT_REFRESH_MS` | `500` | §2.2 (name: scaffold, gap G16) |
| `POINT_EPISODE_MAX_MS` | `3000` | §2.2 (name: scaffold, gap G16) |
| `CLICK_MIN_CONFIDENCE` | `0.8` | §2.2 (name: scaffold) |
| `CLICK_DEBOUNCE_MS` | `400` | §2.2 (name: scaffold) |
| `CURSOR_STATE_MAX_HZ` | `15` | §2.2 (name: scaffold) |
| `CAMERA_MAX_FPS` | `15` | §7.4 (name: scaffold) |
| `CONFIRMATION_TIMEOUT_S` | `120` | §7.6 |
| `GRANT_TTL_S` | `120` | §7.6 |
| `MAX_ACTIVE_TASKS` | `1` (only accepted value) | §8.4 |
| `LAUNCH_TOKEN_TTL_S` | `60` | §8.1 |
| `SESSION_ABSOLUTE_TTL_S` | `43200` (12 h) | §8.1 |
| `SESSION_IDLE_TTL_S` | `7200` (2 h) | §8.1 |
| `WS_HELLO_TIMEOUT_S` | `3` | §7.4 |
| `ELEMENT_TEXT_MAX_CHARS` | `200` | §7.2 |
| `EMAIL_MAX_MESSAGES` | `3` | §7.5 |
| `EMAIL_TOTAL_MAX_CHARS` | `8000` | §7.5 |
| `DRAFT_BODY_MAX_CHARS` | `4000` | §8.6 |
| `CROP_MAX_PX` | `400` | §8.5 |
| `AMBIGUITY_MARGIN_PX` | `6` | §9.1 |
| `BROWSER_ACTION_TIMEOUT_S` | `10` | §8.3 |
| `LOGIN_WAIT_MAX_S` | `120` | §9.1 |
| `MIN_CHROME_MAJOR` | `139` | §6 |
| `MAX_REQUEST_BODY_BYTES` | `65536` | scaffold |
| `WS_MAX_MESSAGE_BYTES` | `65536` | scaffold |
| `WS_SEND_QUEUE_MAX` | `64` | scaffold |
| `LAUNCHER_READY_TIMEOUT_S` | `15` | scaffold |
| `OVERLAY_TERMINATE_GRACE_S` | `5` | scaffold |
| `APP_VERSION` | `"0.1.0"` (constant, not an env key) | scaffold |

Not in the table because the plan gives no number: EMA smoothing factor, dead-zone and active-region size (gesture-engine owns and documents them, plan R5). Those specs add their own fields to this class in the same task that needs them. The cookie flags of plan §7.11 are derived (`cookie_secure`), not keys.

### Event bus topics (closed set, plan §7.10 reproduced)

| Constant | Topic string | Producer → consumer | Payload |
|---|---|---|---|
| `EVT_GESTURE` | `gesture.event` | vision → fusion, ws_hub (`gesture_event`) | `GestureEvent` (`activate`, `click` only) |
| `EVT_CURSOR_STATE` | `cursor.state` | vision → ws_hub (`cursor_state`) | cursor state dict, ≤15 Hz |
| `EVT_VOICE` | `voice.event` | input_router (`INPUT_PATH=fusion`) → fusion | `VoiceEvent` (final only) |
| `EVT_VOICE_CONTROL` | `voice.control` | voice_gateway → presence | `{signal: "wake"\|"wake_timeout"\|"dismiss"}`. A typed command publishes `wake` first (implicit wake); only `input_router` publishes it (local mode only), never `voice_gateway`. |
| `EVT_FUSION_HOLD` | `fusion.hold` | fusion → presence | `{state: "started"\|"emitted"}`. `emitted` is published right after `EVT_MULTIMODAL_INPUT`, by `input_router` under `INPUT_PATH=direct` and by Fusion from P7 |
| `EVT_MULTIMODAL_INPUT` | `fusion.input` | fusion → orchestrator | `MultimodalInput` |
| `EVT_FUSION_CLEAR` | `fusion.clear` | security → fusion | none |
| `EVT_TASK_CANCEL` | `task.cancel` | security (control `cancel_task`, e-stop, session purge via the demo store), presence (only for `dismiss` while `confirming`) → orchestrator | `{task_id: str\|None, all: bool, reason: "cancel"\|"estop", session_id: str\|None}`. With `task_id` None it applies to the single active task of `session_id` (local mode: `None` = the one user) |
| `EVT_TASK_UPDATE` | `task.update` | orchestrator → ws_hub (`task_update`), presence | `{plan: TaskPlan}` + `correlation_id` + `session_id` |
| `EVT_ACTIVITY` | `activity` | any → ws_hub (`activity`), presence (`busy`) | `{kind, level, message, data?}` + optional `correlation_id` + `session_id` |
| `EVT_CONFIRMATION_REQUESTED` | `confirmation.requested` | security → ws_hub (`permission_request`), presence | `permission_request` payload `{confirmation_id, step_index, tool, preview, expires_at}` + `correlation_id` + `session_id` (X18) |
| `EVT_CONFIRMATION_RESOLVED` | `confirmation.resolved` | security → ws_hub (`confirmation_resolved`), presence | `{confirmation_id, outcome}` + `correlation_id` + `session_id` (X18) |
| `EVT_ESTOP` | `estop.changed` | security → everyone | `{engaged: bool, source, since}` |
| `EVT_CLICK_LOCK_CHANGED` | `clicklock.changed` | security → vision, ws_hub | `{locked: bool, reasons: list[str]}` |
| `EVT_SETTINGS_CHANGED` | `settings.changed` | security → vision, voice_gateway, ws_hub | `{key, value}`. A consent change publishes `{key: "consent.<flag>", value, session_id}` (X18) |
| `EVT_MODULE_STATUS` | `module.status` | every module → status aggregator → ws_hub (`system_status`) | `{module, ModuleStatus}` |
| `EVT_BROWSER_STATUS` | `browser.status` | execution → orchestrator, ws_hub | `BrowserStatus` |
| `EVT_DESKTOP_ACTION` | `desktop.action` | execution → vision | `{active: bool, task_id: str\|None}`; vision pauses OS mouse control while true. Execution publishes `active=false` in a `finally` block; vision also clears the pause after `DESKTOP_ACTION_MAX_MS` (15000) as a watchdog |

The set is closed: adding a topic means editing plan §7.10 first, then this table and `event_bus.py`. Session convention: payloads of `EVT_TASK_UPDATE`, `EVT_ACTIVITY`, `EVT_CONFIRMATION_REQUESTED` and `EVT_CONFIRMATION_RESOLVED` carry `session_id` (mandatory in demo mode, `None` in local mode per X17) that the hub uses for routing in demo mode and strips before serializing. `session_id` on `EVT_TASK_CANCEL` and `EVT_SETTINGS_CHANGED` is for their consumers; the hub uses the one on `EVT_SETTINGS_CHANGED` only to pick which demo session gets the re-sent `system_status`, and never forwards the payload itself.

### WebSocket types known to the hub

Outbound (S→C) and both-direction types come from plan §7.4: `voice_event` (echo), `gesture_event`, `cursor_state`, `task_update`, `permission_request`, `confirmation_resolved`, `activity`, `whisp_state`, `system_status` (the full `GET /api/status` body), `error`, `pong`, `ping`. Inbound types: `hello` (consumed by security), `voice_event` (final speech only; typed text enters only through `POST /api/task`, plan X19, and is never a WebSocket `voice_event`), `voice_status`, `control`, `ping`, `pong`. Subscription topics for `control.subscribe`: `cursor_state` and `camera` (plan §7.4). Demo role may send only `hello`, `control`, `ping`, `pong`.

### Envelope

```
{ "v": 1, "type": str, "id": uuid4 hex, "ts": float (unix seconds), "correlation_id": str | null, "payload": object }
```
`id` is a 32-character hex uuid4 (plan §7.1).

### Status and health responses

```
GET /healthz    -> {"status": "ok", "mode": "local"|"demo", "version": str}               # no auth, nothing else
GET /api/status -> {version, modules: {gesture, voice, fusion, orchestrator, security, execution, llm: ModuleStatus},
                    settings: {camera_enabled, mic_enabled, gesture_control_armed, wake_word_enabled, speech_mode} | null,
                    consent: ConsentState | null, estop: {engaged, since, source} | null, browser: BrowserStatus | null,
                    speech_mode: str | null}
```
`settings`, `consent`, `estop`, `browser`, `speech_mode` are `null` in P1 and filled by their owners (security, execution-layer, voice-engine) through `register_extra`; in demo mode the owners return the demo-safe values of plan §7.3. `version` comes from `APP_VERSION`. The `system_status` WebSocket payload is this same body.

### Launcher exit codes (scaffold-only)

| Code | Meaning |
|---|---|
| 0 | Normal shutdown |
| 1 | Backend stopped unexpectedly |
| 2 | Port in use |
| 3 | Chrome not found, or Chrome could not be started |
| 4 | Invalid configuration (mode guard, non-loopback host, data dir, constants) or demo mode requested |
| 5 | Required prerequisite missing (Python, uv, or pnpm when needed) |

### Launcher environment names and flags (scaffold-only)

Env for Electron: `WHISPHAND_BASE_URL` (for example `http://127.0.0.1:8000`), `WHISPHAND_LAUNCH_TOKEN`. URL fragment key: `launch` (`#launch=<token>`). Flags: `--no-overlay`, `--no-dashboard`, `--dev`, `--port`.

### `.gitignore` rules

| Rule | Reason |
|---|---|
| `.env`, `.env.*`, `!.env.example` | secrets |
| `.venv/`, `node_modules/`, `dist/`, `*.tsbuildinfo` | build output |
| `__pycache__/`, `*.pyc`, `.pytest_cache/`, `.ruff_cache/`, `.hypothesis/`, `coverage/` | tool caches |
| `*.log`, `logs/`, `security_audit.log` | audit and runtime logs |
| `chrome-profile/`, `/settings.json`, `WhispHand/` (data-dir copies) | runtime data and local profile paths (normally outside the repo) |
| `Thumbs.db`, `desktop.ini` | OS files |
| `# *.npy` (commented) | enable only if large generated arrays appear |
| none for `.kiro/`, `docs/kiro-evidence/`, `requirements.txt`, `uv.lock` | required to be committed |

### Data directory layout (local mode, outside the repo)

```
%LOCALAPPDATA%\WhispHand\
    chrome-profile\             # execution-layer
    settings.json               # security-permissions
    logs\security_audit.log     # security-permissions
```
The scaffold creates only the root directory, and only in local mode. Demo mode writes nothing (plan §8.7 item 8).

### Scaffold-only names (reconcile with the plan)

Settings: `APP_ENV`, `MAX_REQUEST_BODY_BYTES`, `WS_MAX_MESSAGE_BYTES`, `WS_SEND_QUEUE_MAX`, `LAUNCHER_READY_TIMEOUT_S`, `OVERLAY_TERMINATE_GRACE_S`, `GEMINI_RETRY_BACKOFF_S`, `LLM_BREAKER_FAILURES`, `LLM_BREAKER_OPEN_S`, `POINT_REFRESH_MS`, `POINT_EPISODE_MAX_MS`, `CLICK_MIN_CONFIDENCE`, `CLICK_DEBOUNCE_MS`, `CURSOR_STATE_MAX_HZ`, `CAMERA_MAX_FPS`, `APP_VERSION`, `LIVE_TOOLS_AVAILABLE`. Code: `SecurityPort`, `FailClosedSecurity`, `SecurityNotInstalled`, `build_security`, `WsSession`, `WsReject`, `SecurityPort.register_purge_hook`, `BodyLimit`, `BusNotRunning`, `ErrorCode` (in `core/types.py`), `app.state.lifecycle`, `app.state.mode_loaders`, `app.state.mounts`, `MountTable`, `MountEntry`, `MountConflict`, `mount_static`, `build_mount_table`, `WsHub.set_admission`, `WsHub.purge_session`, `StatusAggregator.snapshot(session_id)`, `PermissionRequestPayload`. Files: `core/{security_port,status,dpi,logging_setup}.py`, `backend/tools/{prereqs,select_gemini_model}.py`, `backend/tests/{contracts/,helpers/import_graph.py}`, `tests/js/`, root `vitest.config.ts`. Env: `WHISPHAND_BASE_URL`, `WHISPHAND_LAUNCH_TOKEN`, `UPDATE_CONTRACT_SNAPSHOT`. Other: fragment key `launch`; launcher flags and exit codes; hook ids `lint-python-on-save`, `test-python-on-save`, `check-frontend-on-save`, `spec-sync-reminder`; WS close codes 1013 (queue overflow) and 1001 (shutdown). `LoopbackGuard` is not a new contract: it implements plan §8.1's bind rule.

Open gaps (all others of the first review are settled by plan X1-X23 and are not repeated): G2 (export flags), G3 (`APP_ENV`), G4 (`LIVE_TOOLS_AVAILABLE`), G5 (file of `ErrorCode`), G14 (`SecurityPort.install` as the named middleware hook), G15 (root `vitest.config.ts`, `tests/js/`), G16 (Gemini retry, breaker and point-episode key names), G17 (`TaskOwners.owner_of` for unknown tasks; which `PendingConfirmation` fields reach a client). G18 is adopted by plan X23: `backend.main:app` is the module-level `app = create_app()`, run without `--factory`.

## Correctness Properties

*A property is a behaviour that must hold for all valid inputs. Each property maps to a test (Hypothesis where inputs vary, example tests otherwise).*

### Property 1: Config defaults equal the plan

*For any* default-constructed `Settings` (no env, no `.env`), every field listed in the Settings table equals the expected value written independently in the test from plan §6 and §7.11; `GEMINI_MODEL` is empty and `GEMINI_API_KEY` is `None`.

**Validates: Requirements 3.2, 3.9, 3.7**

### Property 2: Startup guards are exact

*For any* string `h` and mode `local`, `Settings(BIND_HOST=h)` is valid iff `h == "127.0.0.1"`. *For any* demo-mode configuration, startup succeeds iff `TOOL_MODE == "simulated"`, `ALLOWED_HOSTS` and `ALLOWED_ORIGINS` are non-empty, `GEMINI_API_KEY` is non-empty and `BIND_HOST` is `127.0.0.1` or `0.0.0.0`; `TOOL_MODE=live` is refused in demo always and in local while `LIVE_TOOLS_AVAILABLE` is false; `GHOST_SIZE_PX` is clamped into 120 to 160; the error text never contains the key.

**Validates: Requirements 3.4, 3.5, 3.6, 3.7, 3.8, 3.10**

### Property 3: Loopback guard (local mode)

*For any* request whose client address is not `127.0.0.1` or `::1`, in local mode `LoopbackGuard` returns 403 (HTTP) or closes with 1008 (WebSocket) before any route code runs; in demo mode the guard is absent and a non-loopback client reaches `/healthz`.

**Validates: Requirements 12.6**

### Property 4: Secrets never render

*For any* settings object with a generated `GEMINI_API_KEY`, and *for any* log record containing a registered secret, `repr`, `str`, `model_dump_json`, formatted log output, `/healthz`, `/api/status` and every serialized hub envelope contain no occurrence of the secret.

**Validates: Requirements 4.1, 4.2, 4.5, 4.6**

### Property 5: Cross-thread publish delivers on the loop

*For any* sequence of payloads published from a non-event-loop thread, every subscriber receives them all, on the loop thread, in publish order.

**Validates: Requirements 7.2, 7.3, 7.7**

### Property 6: Handler failures are isolated

*For any* set of handlers where some raise, every non-raising handler still receives every event, and the bus keeps accepting events.

**Validates: Requirements 7.4, 7.6**

### Property 7: The topic set equals the plan table

*For any* string `t` that is not one of the 18 plan §7.10 topic strings, `subscribe` and `publish` raise `ValueError`; the constant-to-string map equals the independently written copy of the plan table.

**Validates: Requirements 7.1, 7.5**

### Property 8: Envelope exactness

*For any* allowed `type`, object payload and optional correlation id, `make_envelope` returns a dict with exactly the keys `v, type, id, ts, correlation_id, payload`, `v == 1`, a 32-character hex `id`, a float `ts`, and a payload equal to the input without `session_id`; *for any* type outside the allowed set or non-object payload it raises `ValueError`; the input object is not mutated.

**Validates: Requirements 10.1, 10.2, 10.13, 10.17**

### Property 9: Unauthenticated sockets receive nothing

*For any* sequence of broadcasts, a connection whose authentication returned a `WsReject` is closed with the code it carries (4401 or 4403), is never registered, and receives no message; replay happens only after a successful authentication.

**Validates: Requirements 10.3, 10.17, 10.18, 11.2**

### Property 10: Delivery filters and per-session routing are exact

*For any* set of connections with roles, sessions and topic subscriptions, `broadcast(roles=R, topic=T, session_id=S)` delivers to exactly the matching connections, and `cursor_state` never reaches an unsubscribed connection. *For any* per-session bus payload in demo mode, delivery is to exactly the sockets of `payload.session_id`, a payload without `session_id` is delivered to no socket and counted, and in local mode a payload reaches every allowed socket regardless of `session_id`. A demo socket never receives `gesture_event`, `cursor_state` or `whisp_state`. *For any* `send_to_session(S, type, payload)`, demo delivery is to exactly the sockets of `S` (none for `None`, which is counted); in local mode `None` reaches every `dashboard` socket and no `overlay` socket; `session_id` never appears in the serialized message.

**Validates: Requirements 10.4, 10.12, 10.15, 10.17, 10.20**

### Property 11: A slow client cannot stall others

*For any* connection whose send queue is full, that connection is closed with 1013, and all other connections still receive every later message.

**Validates: Requirements 10.9**

### Property 12: Demo sockets are restricted

*For any* inbound type outside `hello`, `control`, `ping`, `pong` from a `demo` connection, the message is dropped and counted; *for any* number `n` of sockets of one demo session, the `n`-th socket with `n > DEMO_MAX_WS_PER_SESSION` is closed with 1008.

**Validates: Requirements 10.6, 10.14**

### Property 13: Every `/api` route is guarded

*For any* route registered under `/api` in the app, the session dependency from the injected `SecurityPort` is present in its dependency chain; with `FailClosedSecurity`, every such route returns 401 with code `unauthenticated`; `/healthz` has no dependency.

**Validates: Requirements 11.2, 11.3, 11.5, 12.2, 12.9**

### Property 14: Status aggregation is total

*For any* combination of providers and extras (absent, returning a value, raising), `snapshot(session_id)` returns the seven module keys and the keys `settings`, `consent`, `estop`, `browser`, `speech_mode`, never raises, reports `off/not_installed` for absent providers and `error/<ExceptionName>` for raising ones, and `null` for absent or failing extras.

**Validates: Requirements 12.3, 12.4**

### Property 23: `system_status` is the full status body and is re-sent on change

*For any* of the five triggers (`EVT_MODULE_STATUS`, `EVT_SETTINGS_CHANGED`, `EVT_CLICK_LOCK_CHANGED`, `EVT_ESTOP`, `EVT_BROWSER_STATUS`), the hub sends `system_status` whose payload equals `GET /api/status` for the receiving session; in demo mode a trigger carrying `session_id` reaches only that session; no payload contains `session_id`.

**Validates: Requirements 10.15, 12.3**

### Property 24: Replay on `hello` is exact and bounded

*For any* sequence of bus events before a socket authenticates, the socket receives after authentication exactly: the current `system_status`, the latest `task_update` of its key, and a pending unexpired `permission_request` with its original `expires_at` (none after a matching `confirmation_resolved` or after `expires_at`); a purged session has no cache entry; a session never receives another session's cached items; `is_subscribed(session_id, topic)` is true iff an open socket of that session subscribed to `topic`.

**Validates: Requirements 10.18, 10.19**

### Property 15: Mounts follow the mode

*For any* mode, `/` serves `demo/` in demo and the dashboard build in local; `/overlay/` is served only in local; `/assets/` in both; no mount shadows `/api`, `/ws` or `/healthz`. *For any* path added to the mount table by a spec hook, an existing path raises `MountConflict` and a new path is served only through `mount_static`. In demo mode `/docs`, `/redoc` and `/openapi.json` return 404 and are not routes of the app.

**Validates: Requirements 12.5, 12.11**

### Property 16: Launcher token handling

*For any* launcher run with a fake `SecurityPort`, two distinct tokens are requested only after the server is ready, the dashboard token appears only in the URL fragment, the overlay token only in the child environment, and no token appears in logs, argv logs or files; `WHISPHAND_MODE=demo` exits with code 4 without starting anything.

**Validates: Requirements 4.4, 13.2, 13.3, 13.4, 13.10**

### Property 17: Runtime data stays out of the repo

*For any* data dir path, local-mode `Settings` accepts it iff it is outside the repo root and outside a OneDrive folder. The hygiene scan passes iff no forbidden file is tracked, `.env` is ignored and `.kiro/` is not ignored.

**Validates: Requirements 1.2, 1.3, 1.6, 1.7**

### Property 18: Contract drift is detected

*For any* registered model, adding, removing or renaming a field changes its schema and fails the snapshot test; a TS mirror missing or adding a field name (other than a registered server-only field) fails the mirror test; an unmodified model and mirror pass. *For any* P1 model, its field names, optionality and literals equal the independent copy of plan §7.2.

**Validates: Requirements 8.9, 9.3, 9.4, 9.5, 9.7**

### Property 19: `.env` writer preserves other content

*For any* existing `.env` text and model id, `write_env_value` keeps every other line byte-identical, leaves exactly one `GEMINI_MODEL` line with the chosen id, and never writes the key to output.

**Validates: Requirements 15.3, 15.6**

### Property 20: DPI call precedes screen-library imports, demo never loads it

*For any* entry module (`launcher.py`, `main.py`), `ensure_dpi_aware()` runs before any statement that could import a hardware package, and `main.py` references `backend.core.dpi` only inside the local-mode branch; `backend/core/` (except `dpi.py`) and `main.py` contain no hardware import.

**Validates: Requirements 5.1, 5.3, 5.4**

### Property 21: No forbidden import chain

*For any* module in the no-hardware set, `find_forbidden` returns no chain to a hardware package, `backend.core.dpi`, `backend.vision` or `backend.execution.browser`; *for any* fixture module graph the helper reports exactly the chains that exist (including deferred and transitive imports); a demo-mode subprocess loads none of the forbidden roots.

**Validates: Requirements 6.1, 6.2, 6.3, 6.4, 6.5**

### Property 22: Requirements export has no drift

*For any* state of `pyproject.toml` and `uv.lock`, the committed `requirements.txt` equals a fresh `uv export` with the documented flags, contains `google-genai`, and contains no hardware, dev or `google-generativeai` package.

**Validates: Requirements 2.2, 2.5, 2.6**

## Error Handling

| Situation | Behaviour | Requirement |
|---|---|---|
| Invalid env value | Exit 4; message names field and rule; secrets not printed | 3.10 |
| Local mode, `BIND_HOST` not `127.0.0.1` | Exit 4 | 3.4 |
| Demo mode, `TOOL_MODE` not simulated, empty allow-lists, missing key | Exit 4; key never printed | 3.5 |
| `TOOL_MODE=live` before handlers exist, or in demo | Exit 4 | 3.6 |
| Data dir inside repo or OneDrive (local) | Exit 4 | 1.7 |
| Launcher run with `WHISPHAND_MODE=demo` | Exit 4 with message "demo has no launcher" | 13.10 |
| Port in use | Exit 2, message with port and `--port` hint | 14.1 |
| Chrome missing | Exit 3 with install hint (unless `--no-dashboard`) | 14.2 |
| Chrome < 139 | Warn; continue; typed fallback | 14.2 |
| Chrome start blocked (access denied, antivirus) | Exit 3 with AV exclusion hint | 14.8 |
| Electron missing | Notice; continue without overlay | 14.3 |
| Electron start blocked | Notice; continue without overlay | 14.8 |
| uv or pnpm missing | Prereq checker lists fix command; exit 5 standalone | 14.4 |
| Long paths disabled | Warn with steps; no change made | 14.7 |
| Repo in OneDrive | Informational notice | 14.6 |
| `.env` absent or key empty (local) | One notice; continue | 14.9 |
| Server not ready in `LAUNCHER_READY_TIMEOUT_S` | Exit 1 with message; no tokens issued | 13.2 |
| Backend crash while running | Terminate overlay; exit 1 | 13.7 |
| `SecurityNotInstalled` | One notice; shell without tokens | 13.5 |
| Non-loopback client (local) | 403 or WS close 1008 | 12.6 |
| Body too large | 413 | 12.7 |
| Provider raises in status | Module shows `error/<ExceptionName>`; route 200 | 12.4 |
| Publish before bus bound | `BusNotRunning` | 7.5 |
| Publish after bus closed | Dropped, counted | 7.5 |
| Unknown bus topic or WS type | `ValueError` | 7.1, 10.2 |
| Handler raises | Logged by topic and exception name; delivery continues | 7.4 |
| Malformed or oversized WS frame | Close 1007 | 10.5 |
| WS authentication fails (unauthenticated, `hello` timeout) | Close 4401 | 10.3 |
| WS authentication fails (forbidden: wrong CSRF or role, Origin, Host) | Close 4403 | 10.3 |
| `/docs`, `/redoc`, `/openapi.json` in demo mode | 404 | 12.11 |
| Mount path already in the table | `MountConflict` at startup | 12.5 |
| Reconnecting socket | Replay of `system_status`, latest `task_update`, pending `permission_request` | 10.18 |
| Demo socket beyond `DEMO_MAX_WS_PER_SESSION` | Close 1008 | 10.14 |
| Demo inbound type not allowed | Dropped and counted | 10.6 |
| Demo bus payload without `session_id` | Dropped and counted, never broadcast | 10.12 |
| Send queue overflow | Close 1013 for that connection | 10.9 |
| Shutdown | Close all sockets 1001; hooks in reverse order | 10.11, 12.1 |
| Model tool: no key, 401/403, network error, no models | Message and non-zero exit; key never printed | 15.4 |
| Snapshot or mirror drift | Test failure naming model and fields | 9.3, 9.4 |
| Model module not yet created | Reported as pending | 9.5 |
| `requirements.txt` differs from fresh export, or `uv` missing | Failure naming the command; skipped without uv | 2.6 |
| Forbidden import chain | Test failure printing the chain | 6.3, 6.4 |

## Testing Strategy

Backend tests run offline (autouse no-network guard, except tests marked `live`) on the core + `dev` install, with no hardware package. Frontend and plain-JS tests run in jsdom. Hypothesis is used for Properties 1, 2, 4 to 8, 10, 12, 14, 17 to 19, 23 and 24; the rest use example tests with fakes.

Fakes and fixtures in `backend/tests/conftest.py`: `fake_clock`, `FakeSecurity` (configurable session and role, records calls), `FakeWebSocket` (async queue pair, records close codes), `FakeUvicornServer`, `FakeProcessFactory` (records argv and env for Chrome and Electron), `tmp_data_dir`, `log_capture`, `sentinel_secrets`, `settings_factory(mode=...)`.

| Test file | Covers |
|---|---|
| `test_config.py` | Properties 1, 2, 4 (settings part), `.env` precedence, derived values, mode-specific guards |
| `test_pyproject.py` | Requirements 2.1-2.3 (core, `local` extra, `dev` group; forbidden deps absent; requires-python; ruff ban config) |
| `test_requirements_export.py` | Property 22 (skipped without uv) |
| `test_event_bus.py` | Properties 5, 6, 7; pre-bind and post-close behaviour; 10,000 events from a worker thread |
| `test_core_types.py`, `test_models.py` | Requirement 8; Property 18 (plan copy comparison); `CancellationToken` behaviour |
| `test_contract_snapshot.py` | Property 18; checker unit tests with test-only models; pending models |
| `test_ws_hub.py` | Properties 8-12, 23, 24; `send_to_session` (X22: local `None` to all dashboard sockets, demo own session only, demo `None` dropped and counted, `session_id` stripped, size check); ping and pong; 4401, 4403, 1007, 1013, 1008 closes; shutdown 1001; bus-to-WS mapping; `system_status` triggers; replay and purge; `is_subscribed` |
| `test_main_app.py` | Properties 3, 13, 14, 15; `/healthz` shape; body limit; only plan routes exist (no `/ws/camera`); demo docs disabled; mount table and `MountConflict`; lifecycle order; hook calls; `input_router` not imported |
| `test_import_graph.py` | Properties 20, 21; helper unit tests; demo-mode subprocess `sys.modules` check |
| `test_dpi.py` | Property 20 (AST ordering), Windows-only subprocess awareness check |
| `test_logging.py` | Property 4 (log part and canary), no payload logging by bus or hub |
| `test_launcher.py` | Property 16; exit codes 0-5; flags; shutdown sequence; Electron missing; Chrome <139; demo refusal |
| `test_prereqs.py` | Check results for fake environments; no third-party imports (AST) |
| `test_select_gemini_model.py` | Property 19; parser with canned responses; error mapping; no `google.genai` import |
| `test_repo_hygiene.py` | Property 17; AT-15 scan using `git ls-files` and `git check-ignore`; skipped with a reason when not in a git repo |

Frontend (`frontend/src/**/*.test.tsx`) and plain JS (`tests/js/**/*.test.js`): the Dashboard shell renders, the envelope guard accepts valid and rejects invalid shapes, the shell never touches `location.hash`, one function each of `overlay/renderer/common.js` and `demo/app.js` imports under jsdom, no HTML file references an external URL.

Manual smoke (recorded under `docs/kiro-evidence/`): run the launcher from a clean clone with Electron installed; then with Electron removed; with the port occupied; with Chrome path hidden; run `uvicorn backend.main:app` (no `--factory`) in demo mode locally (`WHISPHAND_MODE=demo` with test values) and fetch `/healthz` and `/`. Capture the console output and the dashboard shell screenshot.

Live checks (marker `live`, never in CI): the Gemini model listing against a real key.
