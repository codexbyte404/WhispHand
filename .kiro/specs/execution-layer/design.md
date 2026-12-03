# Design Document

## Overview

The execution layer turns validated `ToolInvocation`s into tool results. Authoritative contracts are in `docs/architecture-plan.md` v2.1 (the plan). This document restates only the subset it needs. Where the plan is silent, the point is listed in "Open Plan Gaps" with an interim rule (`Interim rule (gap G#)`). Points settled by plan v2.1 (X1-X23) are applied directly and not listed as gaps.

Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST. Feature freeze end of Tue 1 Dec.

### Two phases (plan §12)

| Phase | Dates | Delivers | Files |
|---|---|---|---|
| **P2** (after P1, alongside security-permissions) | Fri 13 - Sat 14 Nov 2026 | McpServer core: `call_tool`, hardware-free `params.py` (per-tool parameter models, `ToolResult` helper; created Sat 14 Nov), private handler table, `TOOL_MODE` switch, timeout and cancellation wrapper, `request_confirmation` handler, structural tests | `mcp_server/server.py`, `mcp_server/params.py`, `mcp_server/tools.py` (live-table loader stub only; imports `params.py`), `execution/__init__.py` (empty of hardware imports), `execution/email_content.py` (`build_email_content`, `suspicious_flags`, `trim_messages`) |
| **P8** (after P2, P3, P7) | Thu 26 - Mon 30 Nov 2026 | Live handlers, BrowserSession, coordinates, DOM and Vision tiers, Gmail helper, `read_email`, `create_email_draft`, desktop helpers, live integration. Spike S1 first (Thu 26 Nov) | `execution/{browser,gmail,coordinates,screen_context,desktop}.py`, live handler bodies in `mcp_server/tools.py` |

Simulated handlers live in `mcp_server/simulated.py` and are owned by the `demo-mode` spec. This spec only registers them.

Design principles:
1. One door: `McpServer.call_tool` is the only way to run a tool, and it asks the gate itself.
2. No send: the Gmail helper has no Send locator, no key chords and a runtime refusal for Send-like click targets.
3. Own browser: only the dedicated profile, never the user's Chrome.
4. Fail explicit: every failure maps to a plan §7.7 code. No guessing a target.
5. Bounded: every operation has a timeout of at most 10 s (except `request_confirmation`) and observes the `CancellationToken`.
6. Untrusted data stays data: email and screen text only appear in tool results, never in tool names or parameters.
7. Hardware isolation: nothing under `mcp_server/` and nothing in `execution/__init__.py` imports a hardware package. Live modules load lazily. Import graph (plan X10): `simulated.py` imports only `params.py` and `execution/email_content.py`; `tools.py` (live handlers) imports `params.py` and is never imported in simulated or demo mode; `server.py` reaches `tools.py` only through the lazy loader when `TOOL_MODE=live`.

Non-goals: sending, deleting, generic keyboard/mouse control, the user's own Chrome profile, multi-monitor, the pywinauto a11y tier (post-MVP, documented below, not scheduled), a browser restart endpoint.

## Tool modes

`TOOL_MODE` (`simulated` | `live`, config, plan §7.11) selects the handler table at startup.

| | `simulated` | `live` |
|---|---|---|
| Handlers | `mcp_server/simulated.py` (owned by `demo-mode`; behaviour in plan §7.5) | `mcp_server/tools.py` live bodies (parameter models from `params.py`), built on `execution/*` (this spec, P8) |
| Allowed in | demo mode (forced), local mode, tests | local mode only, after P8 |
| Imports | no hardware package | `execution/{browser,gmail,coordinates,screen_context,desktop}.py` imported lazily by the loader, only here |
| Tools, parameter models, `ToolResult` shape, error codes, gate, grants | identical | identical |
| Shared code | `mcp_server/params.py`, `execution/email_content.py` | `mcp_server/params.py`, `execution/email_content.py` |

Startup rules: `live` is refused in demo mode (`WHISPHAND_MODE=demo`) and refused while the live handlers do not exist (before P8; the loader raises a startup error). The server is built once; there is no runtime switch.

## Architecture

```
Orchestrator (only caller)
   │ McpServer.call_tool(inv)
   ▼
mcp_server/server.py ── SafetyGate.evaluate(inv) ──► Deny(code) → ToolResult(error)
   │ Execute
   ▼
private handler table (selected by TOOL_MODE at startup)
   ├─ simulated: mcp_server/simulated.py (demo-mode) ─► execution/email_content.py
   └─ live (lazy import, P8): mcp_server/tools.py
        ├─ get_active_window ──► screen_context.py (pywinauto)
        ├─ get_screen_context ─► screen_context.py ─► coordinates.py ─► browser.py (DOM tier)
        │                                         └► GeminiClient.describe_region (Vision tier, consent)
        ├─ open_application ───► desktop.py + browser.py
        ├─ search_browser ─────► browser.py
        ├─ read_email ─────────► gmail.py ─► browser.py ; email_content.py
        ├─ create_email_draft ─► gmail.py ─► browser.py
        └─ request_confirmation ► ConfirmationRegistry.request / await_outcome   (identical in both tables)
```

Tier ladder for screen targets (live mode only):

| Tier | Method | Status |
|---|---|---|
| 1 | DOM via BrowserSession + `coordinates.py` | MVP |
| 2 | Vision: crop ≤400x400 via `GeminiClient.describe_region`, consent `screenshot_crops_to_llm`, unavailable in demo mode | MVP, first on the cut line |
| 3 | pywinauto accessibility tree for native apps | **Post-MVP.** Documented only (plan D13). Not scheduled in tasks.md. |

### Call flow

```
call_tool(inv):
  decision = SafetyGate.evaluate(inv)            # consumes the grant when applicable
  if decision != Execute: return ToolResult(ok=false, error=ErrorInfo(decision.code, safe_msg, false))
  handler = _HANDLERS.get(inv.tool)              # private dict built for TOOL_MODE; never exported
  if handler is None: return denied_unknown_tool
  params = validate(handler.model, inv.parameters)
       # invalid -> ToolResult(ok=false, error=ErrorInfo("tool_exception", "invalid_parameters", retryable=false)), no side effects
  if inv.tool == "create_email_draft" and params.approval_grant_id != inv.grant_id: return denied_grant_invalid
  token = self._token_provider(inv.task_id)       # supplied to McpServer(token_provider) by the orchestrator (plan X10)
       # provider does not know the task -> ToolResult(ok=false, ErrorInfo("tool_exception", safe message, false)), no handler runs
  run handler with timeout min(10 s) and token    # request_confirmation: exempt from the 10 s cap
  map exception -> tool_exception, timeout -> tool_exception(retryable), cancel -> cancelled
```

## Components and Interfaces

### McpServer (`mcp_server/server.py`) (P2)
- Construction: `McpServer(token_provider, ...)` where `token_provider(task_id) -> CancellationToken` is supplied by the orchestrator (plan X10). The server never creates or registers tokens itself.
- `call_tool(inv: ToolInvocation) -> ToolResult`: the only public method, ONE argument. A `task_id` unknown to the provider returns `tool_exception` with a safe message and runs no handler (there is no never-cancelled fallback).
- Internal: handler table registered by `TOOL_MODE` as a private mapping. No `get_tool`, no registry object returned to callers.
- Unknown name: the gate returns `denied_unknown_tool` (or `denied_forbidden` for send/delete names). The server also returns `denied_unknown_tool` if the gate executes a name it cannot find (defensive).
- Tool mode: see "Tool modes". `live` is refused in demo mode and before P8.
- `mcp_server/` and `execution/__init__.py` import no hardware package at import time. The live table is imported inside the loader function only when `TOOL_MODE=live`.
- P2 tests use a fake gate, a fake confirmation registry and stub handlers, since simulated handlers arrive in P3 and live handlers in P8.

### Tools (parameter models and `ToolResult` helper in `mcp_server/params.py` in P2, live bodies in `mcp_server/tools.py` in P8)
`params.py` is hardware-free, imports no `execution/` module, and is shared by `tools.py` and `simulated.py`.
Signature table, restated from plan §7.5:

| Tool | Parameters | Returns (`data`) | Risk | Approval |
|---|---|---|---|---|
| `get_active_window` | none | `{title, process_name, bounds}` | read | no |
| `get_screen_context` | `x:int, y:int, source_event_id?:str, captured_at?:float` | `{target: ScreenTarget}` | read | no |
| `open_application` | `name:str` (`gmail`, `chrome`) | `{opened: bool, window_title}` | write | no |
| `search_browser` | `query:str` (http/https only) | `{url, title}` | write | no |
| `read_email` | `email_ref: EmailRef` | `EmailContent` | read, sensitive | no |
| `create_email_draft` | `to:str\|""`, `subject:str`, `body:str`, `reply_to_thread_id:str\|None`, `approval_grant_id:str` | `{draft_state: "saved_unsent"\|"unsaved", thread_id}` | write | always (valid grant bound to `action_hash`) |
| `request_confirmation` | `for_step:int`, `reason?:str` | `{confirmation_id, outcome, grant_id?}` | read | is the confirmation |

`request_confirmation` handler (same in both tool modes, implemented once in P2):
```
pending = ConfirmationRegistry.request(inv.task_id, params.for_step,
                                        inv.for_step_tool, inv.for_step_parameters,
                                        inv.for_step_context)                          # all three forwarded unchanged
outcome = ConfirmationRegistry.await_outcome(pending.confirmation_id)                 # observes cancellation
return ok(data={confirmation_id, outcome.outcome, grant_id: outcome.grant_id})        # grant_id to the Executor only
```
The handler never reads, validates, strips or modifies `for_step_tool`, `for_step_parameters` or `for_step_context` (display data, never part of `action_hash`). The Executor sets them, and Security builds the preview and `action_hash` from them (plan §7.2, §7.6 rule 4). It is exempt from the 10 s cap and bounded by `CONFIRMATION_TIMEOUT_S` (120 s). It depends on Security's `ConfirmationRegistry`, so P2 unit tests use a fake registry.

Grant hygiene (plan §7.6 rule 6): no handler echoes `approval_grant_id` or `grant_id` into a result, log, event or error message. `request_confirmation` returns `grant_id` to the Executor only, and the Executor removes it before the `StepResult` is stored (orchestrator spec). `create_email_draft` reads `approval_grant_id` only for the non-empty assertion; its result is `{draft_state, thread_id}`.

Live `create_email_draft` handler pseudocode (P8):
```
assert params.approval_grant_id.strip() != ""      # defense in depth, before any browser action
gmail = GmailPage(browser.page(), token)
if params.reply_to_thread_id: gmail.open_thread_by_id(id); gmail.open_reply(); fill_to if needed; fill_body
else: gmail.open_compose(); fill_to if to != ""; fill_subject; fill_body
readback all fields == params  else tool_exception
state = gmail.wait_draft_saved(timeout<=10 s)    # saved_unsent | unsaved
return ok(draft_state=state, thread_id=params.reply_to_thread_id)
```
Failures are never retried automatically (plan §9.2). The grant is consumed, so the user approves again in a new task.

### email_content.py (`execution/email_content.py`) (P2, hardware-free)
Pure functions, no I/O, no hardware import. Shared by live and simulated `read_email`. Public helper names (plan X10): `build_email_content`, `suspicious_flags`, `trim_messages`.
- `build_email_content(...) -> EmailContent`: assembles the result from identity fields, trimmed messages and flags.
- `trim_messages(messages) -> (messages, truncated)`: keep the last ≤3 messages, total ≤8000 characters, drop oldest text first, plain text only.
- `suspicious_flags(texts) -> bool`: the advisory heuristics (G10): phrases such as "ignore previous/all instructions", "system prompt", "you are now", "forward this to", "send this email", "call the tool", tool names from §7.5, zero-width or control characters. Advisory only; it changes no other field.
- Identity helpers: normalisation of address strings and of sender/subject snippets for the re-location comparison. Identity values themselves are read by `gmail.py` from the named attributes, never from text.
The module is the only `execution/` module imported in demo mode.

### BrowserSession (`execution/browser.py`) (P8)

State machine (UI-visible via `BrowserStatus`, plan §7.2: `state`, `detail`, `since`, `restart_count`):

| From | Event | To |
|---|---|---|
| (start) | profile dir missing or empty | `not_initialized` |
| (start) | profile exists | `closed` |
| `not_initialized` / `needs_login` | `POST /api/browser/setup` finishes (Chrome exits), verification launch | `ready` or `needs_login` |
| `closed` | `ensure_ready()` | `launching` |
| `launching` | context up and Gmail loads signed in | `ready` |
| `launching` | redirect to `accounts.google.com` | `needs_login` |
| `launching` | launch error | `crashed` (profile lock sets detail `profile_in_use`) |
| `ready` | redirect to `accounts.google.com` | `needs_login` |
| `ready` / `launching` | unrequested close during a tool call | `crashed` |
| `ready` | unrequested close while idle | `closed` |
| `crashed` | one restart after backoff succeeds | `launching` then `ready` |
| `crashed` | restart fails | stays `crashed`, detail `crash_restart_failed`, tools return `browser_unavailable` |
| any | clean shutdown | `closed` |

Every change of `state` or `detail` is published on `EVT_BROWSER_STATUS` (`browser.status`) with the `BrowserStatus` payload (consumers: orchestrator, ws_hub). The Executor's login pause waits for `state == "ready"` on this topic (plan §9.2). No restart endpoint exists: retries happen on the next Gmail task.

Methods (names are design-level; no code here): `status() -> BrowserStatus`, `setup() -> BrowserStatus`, `ensure_ready(token) -> Page | ErrorInfo`, `pid() -> int | None`, `last_scroll_at() -> float`, `shutdown()`.

Routes: the handlers for `GET /api/browser/status` and `POST /api/browser/setup` are owned by this spec. They are thin: they call `BrowserSession.status()` and `.setup()` and return `BrowserStatus`, with no logic in the route. Security provides the role dependency only. `GET /api/browser/status` returns 200 `BrowserStatus`; `POST /api/browser/setup` returns 202 `BrowserStatus` (plan X5).
- `GET /api/browser/status`: any valid session. For a `demo` session the demo mode guard returns `not_initialized` (BrowserSession is not consulted and is not imported in demo mode).
- `POST /api/browser/setup`: `dashboard` role only (CSRF and Origin as for every mutation); `overlay` and `demo` get 403 from the role dependency.
- Every change of `state` or `detail` (including those during setup) is published on `EVT_BROWSER_STATUS`.

Profile directory handling:
- Path is built from `%LOCALAPPDATA%` and `WhispHand\chrome-profile`. At construction it is resolved and compared with the repository root and Chrome's default `User Data`. Either match refuses to start (`browser_unavailable`).
- The directory is created by Chrome during setup. The code never opens, parses or copies profile files (cookies, Login Data). The only filesystem operations are existence check and, at user request outside this spec, deletion of the folder.
- Credentials: never typed, stored or logged. Setup uses a Chrome process the user drives manually.

Setup flow:
```
if state in {launching, ready} or setup_running: return busy
chrome = locate chrome.exe (App Paths registry, then standard install folders)   # none -> browser_unavailable/chrome_not_found
Popen([chrome, "--user-data-dir=<profile>", "--no-first-run", "https://mail.google.com/"])   # no debugging flags
status.detail = setup_running
wait for process exit (background task)
then ensure_ready(verify) -> ready | needs_login
```

Launch:
```
launch_persistent_context(user_data_dir=<profile>, channel="chrome", headless=False, viewport=None)
inject init script + binding that records scroll time (last_scroll_at)
register page/context close handlers; capture PID (method chosen by Spike S1)
navigate to Gmail inbox only when asked by a tool
```
Crash handling: observed through the context `close` event and `page.crash`. During a tool call: state `crashed`, one restart after a 1 s backoff, then the step returns `browser_unavailable` (retryable true on the first crash, false after a failed restart). The orchestrator's own single retry applies (plan §9.2). A successful `ready` resets `restart_count`.

Login detection: after each navigation and at the start of each Gmail action, `page.url` host `accounts.google.com` sets `needs_login` and returns `login_required` (retryable true). `ensure_ready` re-checks the URL, so a retry after manual sign-in succeeds without relaunch.

Shutdown: application shutdown calls `context.close()` with a short timeout so cookies flush; it never kills the process.

What the UI should show (contract for frontend-experience, `BrowserSetupBanner`):

| State | Banner content | Action |
|---|---|---|
| `not_initialized` | "WhispHand needs its own Chrome window for Gmail. Sign in once; WhispHand never sees your password." | Button "Set up" → `POST /api/browser/setup` |
| `needs_login` | "Sign in to Gmail in the WhispHand Chrome window." Shows `login_expired` hint if set. | Button "Open sign-in" → `POST /api/browser/setup` |
| `ready` | Small "Gmail browser ready" indicator, no banner. | none |
| `launching` | "Starting the WhispHand browser…" | none |
| `crashed` | "The WhispHand browser stopped. Retrying…" then, if `detail=crash_restart_failed`, "Could not restart. Close other Chrome windows using this profile and try again." | none (the next Gmail task relaunches; no restart endpoint) |
| `closed` | Neutral "WhispHand browser is closed. It opens when a Gmail task runs." | none |
| any with `detail=profile_in_use` | "Another Chrome is using the WhispHand profile. Close it." | none |
| any with `detail=setup_running` | "Finish signing in, then close that Chrome window." | none |

### Coordinates (`execution/coordinates.py`) (P8)

DPI setup: per-monitor DPI awareness is `core/dpi.py` (scaffold), called by the launcher or process start in local mode before PyAutoGUI is imported. `coordinates.py` only checks awareness at first use and returns `coordinate_mapping_unavailable` if it is not set. All values are physical pixels.

Mapping pseudocode:
```
map_point(x, y, browser_pid, page):
  hwnd = WindowFromPoint(x, y); root = GetAncestor(hwnd, GA_ROOT)
  if pid_of(root) != browser_pid or not is_whisphand_window(root): return unsupported_target
  rect = GetWindowRect(find_child(root, "Chrome_RenderWidgetHostHWND")) or return coordinate_mapping_unavailable
  inner = page.evaluate("window.innerWidth")
  scale = rect.width / inner                       # OS scaling x browser zoom, recomputed per call
  px = (x - rect.left)/scale ; py = (y - rect.top)/scale
  if not inside(px, py, viewport): return target_resolution_failed
  return PagePoint(px, py, scale)
inverse(px, py, rect, scale) = (rect.left + px*scale, rect.top + py*scale)
```
PID acquisition order: (1) CDP `SystemInfo.getProcessInfo`; (2) fallback: top-level `Chrome_WidgetWin_1` window whose title matches the active page title and which is unique; reject if zero or several (`coordinate_mapping_unavailable`). **Spike S1 decides which works (G1).** A cross-check candidate for S1: CDP `Browser.getWindowForTarget` bounds against `GetWindowRect`.

#### Spike S1 and calibration-click fallback
S1 is the first task of P8 (Thu 26 Nov, timebox 90 minutes, on the demo machine, throwaway script not committed to `backend/`). It verifies: per-monitor DPI, `WindowFromPoint` to root PID, PID acquisition method, `Chrome_RenderWidgetHostHWND` rect, `scale` at 100/125/150 % display scaling and 90/110 % browser zoom, `elementFromPoint` on 5 inbox rows. The result goes to `docs/kiro-evidence/` and closes G1.

Fallback if S1 fails (decided with the user before proceeding): a calibration click flow. The user clicks two known corners of the WhispHand Chrome window; the module derives `rect` (left, top, width, height) from the two points and the unchanged formula `scale = rect.width / innerWidth` applies. The PID check is replaced by a foreground-window check on the WhispHand window and `unsupported_target` for anything else. The calibration is stored in memory only, is invalidated on window move or resize, and the UI part is owned by frontend-experience. Vision stays consent-gated.

DOM resolution:
```
el = document.elementFromPoint(px, py)
row = el.closest('[role="row"], [role="listitem"]')     # roles only; thread view via main/listitem
cands = distinct rows among document.elementsFromPoint(px, py)
if no row: target_resolution_failed
if len(cands) > 1 or distance(py, row.top/bottom) <= 6/scale: ambiguous_target    # 6 physical px
if captured_at is not None and browser.last_scroll_at() > captured_at: stale_target
```
`captured_at` is the gesture timestamp carried by `get_screen_context` (plan §7.5). If it is absent, only a scroll during resolution is detected.

Row to `EmailRef`: `list_view` from page state (inbox list vs open thread), `row_index` among visible rows, `sender_text` and `subject_text` from the row's accessible cells (trimmed, untrusted), `thread_id` from the identity constant in `gmail.py`.

Vision tier (after DOM `target_resolution_failed` and consent only; never in demo mode):
```
if not ConsentStore.get("screenshot_crops_to_llm", session_id): return target_resolution_failed   # no capture
       # session_id = task_owners.owner_of(inv.task_id), where task_owners: TaskOwners (core/types.py protocol, plan X21) is injected
       # into the live handler (None in local mode). ToolInvocation carries no session id. The Vision tier is local-only, where consent is global (session_id None).
crop = grab region centered at (x, y), clamped to the browser viewport, w,h <= 400
result = GeminiClient.describe_region(crop, purpose="screen_target", session_id) -> VisionResult   # owner session id
         # declares DataKind.screenshot_crop, passes EgressGuard, counts as one Gemini call, 15 s timeout
return ScreenTarget(method="vision", target_kind="unknown", untrusted=True, confidence=result.confidence, email_ref=None,
                    element_role=result.role, element_text=result.text[:200])
```
A vision target has no `email_ref`, so the orchestrator grammar asks the user to point again for reply tasks. `EgressDenied` maps to `consent_required` (plan §7.6); any other vision failure returns `target_resolution_failed`.

a11y tier (post-MVP, documentation only): would walk the pywinauto UIA tree for native apps and set `method="a11y"`. Not implemented, not scheduled.

### Screen context (`execution/screen_context.py`) (P8)
- `get_active_window()`: pywinauto foreground window → `{title, process_name, bounds=(x,y,w,h)}`; no window → `tool_exception`.
- `resolve_target(x, y, source_event_id, captured_at, token)`: runs the ladder above and returns `ScreenTarget` or `ErrorInfo`.

### Gmail (`execution/gmail.py`) (P8)

Named constants (the only non-ARIA attributes), kept at the top of the file: `SENDER_ADDRESS_ATTR` (sender address attribute), `THREAD_ID_ATTR`, `ACCOUNT_ADDRESS_SOURCE` (account control aria-label parse). Values are finalized against the fixture first and checked live (R4 mitigation).

Whitelisted actions (class `GmailPage`, no other public methods):

| Action | Behaviour |
|---|---|
| `open_inbox` | navigate to the inbox, wait for `role=row` list |
| `locate_row(email_ref)` | row by `row_index`/`thread_id`, verify `sender_text` and `subject_text` snippets else `stale_target` |
| `open_thread` | click the located row, wait for the thread region |
| `read_thread` | read last ≤3 messages |
| `open_reply` | click control named Reply |
| `open_compose` | click control named Compose |
| `fill_to` / `fill_subject` / `fill_body` | locator by role/aria-label, `fill`, read back |
| `wait_draft_saved` | wait ≤10 s for the draft-saved status element |

Locator rules: `get_by_role(...)` or `[aria-label=...]` only. Selector strings are built in one helper that rejects class names, `nth-child` and `:nth`. The click helper refuses a target whose accessible name matches `\bsend\b`. No key press, no chords, no `type`.

Live `read_email` pseudocode:
```
require page host == mail.google.com else unsupported_target; accounts.google.com -> login_required
row = locate_row(email_ref)               # stale_target on mismatch
open_thread(row) or email_inaccessible
msgs = last 3 message blocks (expand collapsed headers), text = plain text only
from_address = identity attr of the latest message sender; user_address = account control parse
msgs, truncated = email_content.trim_messages(msgs)
flags.suspicious = email_content.suspicious_flags(msgs)    # advisory (G10)
return EmailContent
```

### Desktop (`execution/desktop.py`) (P8)
Window focus and `open_application` launch only. Uses pywinauto/Win32 to restore and focus the WhispHand Chrome window by the browser PID. No mouse or keyboard synthesis. PyAutoGUI is not used here.

Cooperation with vision:
```
helper(action):
  if ClickLock.locked or EmergencyStop.engaged: return no-op result      # read via the security interface (core/security_port.py),
                                                                          # kept current from EVT_CLICK_LOCK_CHANGED and EVT_ESTOP
  publish EVT_DESKTOP_ACTION {active: true, task_id}                      # at the start of the action
  try: perform focus/launch
  finally: publish EVT_DESKTOP_ACTION {active: false, task_id}            # always: success, exception, cancellation
```
Vision pauses OS mouse control while `active` is true (plan §7.10). The watchdog (`DESKTOP_ACTION_MAX_MS`) is vision's, not implemented here.

### search_browser URL policy (live, P8)
```
q = query.strip()
if looks like URL (has scheme "xxx:" followed by "//" or one of the blocked prefixes file:, javascript:, chrome:, data:, about:, blob:, vbscript:):
    allow only scheme in {http, https}; else reject
elif matches host:port or domain-like: prefix https://
else: SEARCH_URL_TEMPLATE.format(query=urlencode(q))      # default https://www.google.com/search?q={query}
navigate (timeout <= 10 s); return {url: page.url, title: page.title()}
```
`SEARCH_URL_TEMPLATE` comes from config (plan §6). The simulated handler applies the same policy without network access.

### Cancellation and timeouts
Handlers run under `asyncio.timeout(<=10 s)` and poll the `CancellationToken` (`core/types.py`) between Playwright calls and inside waits (waits are sliced to ≤250 ms through `token.wait(0.25)`). On cancel: return `cancelled`, leave the browser as it is, do not close pages. `request_confirmation` is exempt from the 10 s cap and is cancelled by `ConfirmationRegistry.cancel_for_task`.

## Data Models

Plan-owned models are not redefined and are imported from their owning files: `ToolInvocation`, `ToolResult`, `ErrorInfo`, `CancellationToken`, `BrowserStatus` (`core/types.py`), `ScreenTargetRequest`, `ScreenTarget`, `EmailRef` (`fusion/models.py`), `EmailContent` (plan §7.5). Execution-local models:

```
PagePoint        px: float, py: float, scale: float
ViewportRect     left: int, top: int, width: int, height: int      # physical px

Tool parameter models (Pydantic, mirror §7.5 exactly; created in P2)
  GetScreenContextParams{x:int, y:int, source_event_id:str|None, captured_at:float|None}
  OpenApplicationParams{name: "gmail"|"chrome"}
  SearchBrowserParams{query:str}
  ReadEmailParams{email_ref: EmailRef}
  CreateEmailDraftParams{to:str, subject:str, body:str, reply_to_thread_id:str|None, approval_grant_id:str}
  RequestConfirmationParams{for_step:int, reason:str|None}
```

Error mapping (codes from plan §7.7 only):

| Situation | Code | Retryable |
|---|---|---|
| Browser unreachable, crash not yet restarted | `browser_unavailable` | true |
| Restart failed, Chrome missing, profile locked, profile not initialized | `browser_unavailable` | false |
| Redirect to `accounts.google.com` | `login_required` | true |
| Point not on WhispHand Chrome, page not Gmail | `unsupported_target` | false |
| Rect or PID not obtainable, DPI awareness not set | `coordinate_mapping_unavailable` | false |
| Outside viewport, no row | `target_resolution_failed` | false |
| Within 6 px of boundary, several candidates | `ambiguous_target` | false |
| Scroll after `captured_at`, or re-located row mismatch | `stale_target` | false |
| Thread not openable or parsable | `email_inaccessible` | false |
| Vision egress without consent | `consent_required` | false |
| Empty grant in handler, grant param mismatch | `denied_grant_invalid` | false |
| Invalid tool parameters (message `invalid_parameters`), disallowed `open_application` name | `tool_exception` | false |
| Cancelled | `cancelled` | false |
| Readback mismatch, any `create_email_draft` failure | `tool_exception` | false |
| Other handler timeout | `tool_exception` | true |

## Correctness Properties

### Property 1: Gate precedes every handler
For any `ToolInvocation` and any gate decision other than `Execute`, no handler is called and the result is `ok=false` with the gate's code.

**Validates: Requirements 1.2, 1.3, 3.5**

### Property 2: Unknown tools are denied
For any tool name not among the seven, `call_tool` returns `ok=false` with `denied_unknown_tool` (or the gate's `denied_forbidden` for send/delete names) and runs nothing.

**Validates: Requirements 1.4, 1.6, 13.2**

### Property 3: Single door
No module outside `backend/mcp_server/` can import a handler, and no module except the orchestrator imports the McpServer.

**Validates: Requirements 1.1, 1.5, 1.7**

### Property 4: Tool results use known error codes only
For any tool, any injected failure (exception, timeout, cancel, bad parameters, browser state) and any input, a returned `error.code` is a member of the plan §7.7 set and `ok == (error is None)`. Invalid parameters yield `tool_exception` with message `invalid_parameters` and `retryable=false`.

**Validates: Requirements 2.6, 3.1, 3.2**

### Property 5: Coordinate transform round trip
For random window rects, scales in [0.5, 4] and integer screen points inside the rect, `inverse(forward(p))` is within 1 physical px of `p`, and a point outside the rect never yields page coordinates.

**Validates: Requirements 6.6, 6.8, 6.11**

### Property 6: Foreign windows never reach the DOM
For any point whose root window PID differs from the browser PID, the result is `unsupported_target` and no page evaluation occurs.

**Validates: Requirements 6.2, 6.4**

### Property 7: Boundary and stale detection
For any row geometry and point within 6 physical px of a row edge, the result is `ambiguous_target`; for any scroll time later than `captured_at`, the result is `stale_target`.

**Validates: Requirements 6.9, 6.10**

### Property 8: No Send locator is reachable
For any sequence of `GmailPage` actions with arbitrary parameter strings, the recorded locators never match `\bsend\b`, no key press or chord is issued, and the fixture's Send counter stays 0. A static scan of `gmail.py` finds no Send locator, `press`, `type` or `Control+Enter`.

**Validates: Requirements 8.1, 8.2, 8.5, 13.2**

### Property 9: Selectors are role or aria based
Every locator string produced by `gmail.py` is a role locator, an `aria-label` locator, or one of the named identity constants; none contains a class selector or positional pseudo-class.

**Validates: Requirements 8.4**

### Property 10: Draft equals approved parameters
For any approved `(to, subject, body, reply_to_thread_id)`, a created fixture draft contains exactly those values, and an empty or whitespace `approval_grant_id` causes no browser action.

**Validates: Requirements 10.1, 10.4, 10.5, 10.6**

### Property 11: EmailContent bounds and identity isolation
For any generated thread, `messages` has at most 3 entries, the total text is at most 8000 characters, and `from_address` equals the identity attribute regardless of any address, instruction or markup inside the message text or display name.

**Validates: Requirements 9.5, 9.6, 9.7, 13.3**

### Property 12: URL policy
For any query string, `search_browser` navigates only to a URL with scheme `http` or `https`, and rejects `file:`, `javascript:`, `chrome:` and `data:` inputs in any letter case or with leading whitespace.

**Validates: Requirements 12.1, 12.2**

### Property 13: Bounded and cancellable
For any handler and a fake clock, execution ends within 10 s (except `request_confirmation`) and a token cancelled at any point yields `cancelled`.

**Validates: Requirements 3.3, 3.4**

### Property 14: Browser state machine
For any event sequence, the BrowserSession only follows the transitions in the table, never reports `ready` while on `accounts.google.com`, publishes every change on `EVT_BROWSER_STATUS`, and never restarts after a user close while idle.

**Validates: Requirements 4.3, 4.4, 4.5, 4.6, 4.11**

### Property 15: Profile isolation
The resolved profile path is outside the repository and different from Chrome's default user data directory, and no credential-like file is created outside the profile.

**Validates: Requirements 4.1, 4.8, 13.4**

### Property 16: Tool-mode equivalence and import isolation
For both `TOOL_MODE` values the registered tool names are exactly the seven plan tools, with identical parameter models. `live` is refused in demo mode and before P8. Importing `mcp_server.server`, `mcp_server.params`, `mcp_server.simulated` and `execution.email_content` pulls in no hardware package, no `mcp_server.tools` and no other `execution/` module, and succeeds without the `local` extra. `simulated.py` imports only `params.py` and `email_content.py` from this layer.

**Validates: Requirements 15.1, 15.3, 15.4, 15.5, 15.6, 15.7, 15.8**

### Property 17: request_confirmation forwards, never reads
For any `ToolInvocation` of `request_confirmation`, the registry receives `for_step_tool`, `for_step_parameters` and `for_step_context` unchanged (no key stripped from any of them) and the handler keeps no state between calls.

**Validates: Requirements 2.4, 2.5**

### Property 18: Desktop helpers respect locks and announce actions
For any ClickLock or e-stop state, a locked or engaged state yields a no-op with no `EVT_DESKTOP_ACTION`; otherwise every `{active: true}` is followed by `{active: false}`, including on failure and cancellation.

**Validates: Requirements 11.5, 11.6, 13.11**

### Property 19: Grant hygiene
For any `create_email_draft` or `request_confirmation` call, success or failure, no `ToolResult` (except the `grant_id` field of the `request_confirmation` result returned to the Executor), error message, log record or published event contains the grant id or the `approval_grant_id` value.

**Validates: Requirements 2.8, 10.10, 13.10**

## Error Handling

- Gate denial: returned as-is (`denied_*`, `estop`, `approval_required`). No handler runs.
- Invalid parameters: `tool_exception`, message `invalid_parameters`, `retryable=false`.
- Browser failures: `browser_unavailable` with status detail; one restart per crash.
- Not signed in: `login_required`; state `needs_login`; the orchestrator pauses (plan §9.2). Detection repeats on retry.
- Target failures: `unsupported_target`, `coordinate_mapping_unavailable`, `target_resolution_failed`, `ambiguous_target`, `stale_target` with no guessing. Vision is attempted only after `target_resolution_failed`, with consent, and never in demo mode.
- Email failures: `stale_target` (mismatch), `email_inaccessible`, `unsupported_target`.
- Draft failures: readback mismatch is `tool_exception` (non-retryable). Indicator not seen is `ok=true`, `draft_state="unsaved"`. No automatic retry of `create_email_draft` in any case.
- Messages in `ErrorInfo.message` are fixed safe strings and contain no page or email text, and no URLs with query strings.
- Logging: ids, tool names, codes, durations only. No email text, no page text.

Edge cases (P8):

| Case | Behaviour | Code | Test |
|---|---|---|---|
| Browser closed by user | Idle: state `closed`, no auto restart. During a tool call: `crashed`, one restart. | `browser_unavailable` | fake context close events |
| Window minimized or occluded | `WindowFromPoint` returns another window: no mapping. Minimized (`IsIconic`): no viewport rect. | `unsupported_target` / `coordinate_mapping_unavailable` | fake Win32 API |
| Multiple Chrome windows | Only the window whose PID and profile match is used. Several matching top-level windows without a unique title match. | `unsupported_target` / `coordinate_mapping_unavailable` | fake Win32 API |
| Page still loading | Wait for rows up to 10 s. Rows absent. | `target_resolution_failed` / `tool_exception` (timeout) | fixture with delayed rows |
| Gmail density or zoom | Row identity by role and aria; scale recomputed from `innerWidth`; 6 px ambiguity check scaled. | none | property test on scale; fixture with zoom |
| Tab not Gmail | Host check fails. | `unsupported_target` | fixture on another host |
| No email under the point | No row ancestor. | `target_resolution_failed` | fixture, header area |
| DPI change | Per-monitor awareness; no cached rect or scale; recomputed on every request. | none | fake rect sequence |
| Profile locked by another Chrome | Launch fails. | `browser_unavailable` (`profile_in_use`) | simulated launch error; live-only |

## Testing Strategy

pytest + pytest-asyncio + Hypothesis. CI uses the static fixture `backend/tests/fixtures/gmail_like.html` served locally (or `file://` in the test only, never through `search_browser`), a fake Win32 layer, a fake gate and a fake confirmation registry. No network, no Gemini, no real Gmail, no real Chrome profile (Playwright launches the test Chrome channel against a temp profile, or a Chromium test double if Chrome is not available). Hardware-library tests are marked `local` and skipped in an environment without the `local` extra.

Fixture contents: inbox rows with `role=row` (sender address attribute, subject, snippet), thread view with messages, Reply control, reply box, Compose control, compose dialog (To, Subject, body), draft-saved indicator that appears after a short delay, a Send button, a counter `window.__sendClicks` incremented by Send click and by Ctrl+Enter, an injection email, a row with a deceptive display name, and optional scroll and zoom controls.

Test mapping by phase:

| Phase | Test | Covers | Requirements |
|---|---|---|---|
| P2 | AT-04 (structural part, with security) | single door, no handler importable elsewhere, only orchestrator imports the server, no send/delete names, no generic input tool, gate precedes handlers | 1.1-1.8, 11.2, 15.1 |
| P2 | AT-17 (import isolation part) | importing `mcp_server.server`, `mcp_server.params`, `mcp_server.simulated` and `execution.email_content` without the `local` extra, `mcp_server.tools` not imported; `live` refused in demo mode and before P8; no other `execution/` module imported in simulated mode | 15.1-15.8 |
| P2 | Properties 1-4, 13 (with stub handlers), 16, 17, 19 (`request_confirmation` part, fake registry) | gate, unknown tools, known error codes, bounded and cancellable, tool-mode equivalence, forwarding, grant hygiene | as listed |
| P8 | Property 19 (`create_email_draft` part), desktop `finally` publish tests | no grant echo; `active=false` published on cancellation and on exception | 2.8, 10.10, 11.6, 13.10, 13.11 |
| P8 | AT-07 | Send counter 0 after open, locate, read, reply draft, compose draft, failure paths; no send tool; gate denies `send_email`; static scan | 8.1, 8.2, 8.5, 13.2 |
| P8 | AT-12 | Injection email: sender parsing, `suspicious=true`, no extra calls | 9.6, 9.7, 13.3 |
| P8 | AT-15 | Profile outside repo, no credentials in repo | 4.1, 4.8, 13.4 |
| P8 | AT-06 (live execution side) | Draft only via `call_tool` with a grant; draft equals approved parameters | 10.1-10.6, 13.5 |
| P8 | AT-13 (live execution side) | read, confirm, draft on fixture; unsent saved draft | 13.6 |
| P8 | Properties 5-12, 14, 15, 18 | as listed | as listed |

AT-13 execution-side sequence:

```mermaid
sequenceDiagram
    participant O as Orchestrator (test double)
    participant S as McpServer.call_tool
    participant G as SafetyGate (fake)
    participant H as Handler
    participant R as ConfirmationRegistry (fake)
    participant B as BrowserSession + fixture
    O->>S: read_email(email_ref)
    S->>G: evaluate(inv)
    G-->>S: Execute
    S->>H: read_email
    H->>B: locate_row, open_thread, read_thread
    B-->>H: messages
    H-->>S: EmailContent (untrusted)
    S-->>O: ToolResult ok
    O->>S: request_confirmation(for_step=2, for_step_tool, for_step_parameters)
    S->>G: evaluate
    G-->>S: Execute
    S->>R: request(for_step_tool, for_step_parameters), await_outcome
    R-->>S: approved, grant_id
    S-->>O: ToolResult {confirmation_id, outcome, grant_id}
    O->>S: create_email_draft(..., approval_grant_id) grant_id
    S->>G: evaluate (verifies grant and hash)
    G-->>S: Execute
    S->>H: create_email_draft
    H->>B: open_reply, fill_body, wait_draft_saved
    B-->>H: saved
    H-->>S: saved_unsent
    S-->>O: ToolResult ok (Send counter = 0)
```

Denied-grant path (AT-06):

```mermaid
sequenceDiagram
    participant O as Orchestrator (test double)
    participant S as McpServer.call_tool
    participant G as SafetyGate (fake)
    O->>S: create_email_draft(grant mismatch)
    S->>G: evaluate(inv)
    G-->>S: Deny(denied_grant_invalid)
    S-->>O: ToolResult ok=false, denied_grant_invalid
    Note over S: No handler called, no browser action
```

Coordinate and setup flows:

```mermaid
sequenceDiagram
    participant T as get_screen_context handler
    participant C as coordinates.py
    participant W as Win32
    participant P as Page (CDP)
    T->>C: map_point(x, y)
    C->>W: WindowFromPoint, GetAncestor, PID
    alt PID is not browser
        C-->>T: unsupported_target
    else browser window
        C->>W: GetWindowRect(Chrome_RenderWidgetHostHWND)
        C->>P: innerWidth
        C->>P: elementFromPoint, climb to row
        C-->>T: ScreenTarget or ambiguous_target / stale_target / target_resolution_failed
    end
    opt target_resolution_failed and screenshot_crops_to_llm consent
        T->>T: Vision tier (crop at most 400x400, GeminiClient.describe_region)
    end
```

```mermaid
sequenceDiagram
    participant U as User (dashboard)
    participant A as POST /api/browser/setup (thin route)
    participant B as BrowserSession
    participant C as chrome.exe (no automation)
    U->>A: Set up
    A->>B: setup()
    B->>C: start --user-data-dir=profile (Gmail sign-in)
    U->>C: signs in manually, closes window
    C-->>B: process exit
    B->>B: verification launch (persistent context)
    B-->>A: BrowserStatus ready or needs_login (also published on EVT_BROWSER_STATUS)
```

Manual live checks (not CI): Spike S1 results on the demo machine, live Gmail selectors, draft-saved indicator, profile lock behaviour, DPI and zoom at 100/125/150 %.

## Open Plan Gaps

Gaps settled by plan X1-X23 are not listed. Only genuinely open points remain.


| # | Gap or conflict | Interim rule in this spec |
|---|---|---|
| G1 | Which PID method works (CDP `SystemInfo.getProcessInfo` may be unavailable on a Playwright persistent context). Decided by Spike S1, by plan. | Try CDP, else unique `Chrome_WidgetWin_1` window with title and profile match; S1 decides; calibration-click fallback if S1 fails. |
| G10 | The `suspicious` heuristics are not specified in the plan. | Interim rule (gap G10): the advisory phrase list in `execution/email_content.py` above. Never changes other fields. |
| G16 | Behaviour for a browser the user closed while idle is not specified beyond one restart per crash (plan §9.3). | Interim rule (gap G16): lazy relaunch on the next Gmail tool call, no automatic restart. |
