# Requirements Document

## Introduction

The execution layer is delivered in two phases of `docs/architecture-plan.md` §12:

- **P2 (Fri 13 - Sat 14 Nov 2026, after P1, alongside security-permissions): McpServer core only.** `backend/mcp_server/{server,params}.py`: `call_tool` as the single door that calls `SafetyGate.evaluate`, the hardware-free `mcp_server/params.py` (per-tool Pydantic parameter models and the `ToolResult` helper, created in P2 by this spec on Sat 14 Nov, plan X10), the private handler table, the `TOOL_MODE` switch (`simulated` | `live`), the timeout and cancellation wrapper, the `request_confirmation` handler, and the structural tests. `mcp_server/tools.py` (live handlers) is created as a loader stub in P2 and filled in P8; it imports `params.py`. Simulated handlers are owned by the `demo-mode` spec (`mcp_server/simulated.py`), import only `params.py` and `execution/email_content.py`, and are only registered here. `tools.py` is never imported in simulated or demo mode.
- **P8 (Thu 26 - Mon 30 Nov 2026, after P2, P3, P7): live handlers and everything else.** `backend/execution/{browser,gmail,coordinates,screen_context,desktop}.py`, the live handler bodies and live integration. Spike S1 is the first task of P8 (Thu 26 Nov).

`backend/execution/email_content.py` holds pure helpers (`build_email_content`, `suspicious_flags`, `trim_messages`: trimming to at most 3 messages and 8000 characters, suspicious-content flags, identity helpers). It imports no hardware package and is shared by the live and the simulated `read_email`.

The layer provides the in-process FastMCP server with exactly seven tools, the dedicated Playwright Chrome session (`BrowserSession`), the screen-to-page coordinate mapping, the screen-target ladder (DOM, then Vision), and the whitelisted Gmail helper that creates unsent drafts.

Authoritative source: `docs/architecture-plan.md` v2.1 (§2.4, §3.6, §7.1-7.11, §8.5-8.6, §9.1-9.5, §11, §12) and `docs/privacy-and-egress-policy.md`. Models, endpoints, tool names, topics and error codes are not redefined here. Where a model is restated, the plan wins.

Deadline context: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST. Feature freeze: end of Tue 1 Dec.

Scope boundaries:
- Out of scope: `SafetyGate`, `ConfirmationRegistry`, `ClickLock`, `ConsentStore`, `EgressGuard`, `EmergencyStop` (security-permissions); `GeminiClient` including `describe_region`, and the executor (ai-orchestrator); the shared types `ToolInvocation`, `ToolResult`, `ErrorInfo`, `CancellationToken`, `BrowserStatus` (created in `core/types.py` in P1); the role dependency used by the browser routes (Security provides the dependency only; the route handlers are owned by this spec); the `token_provider(task_id)` implementation (the orchestrator supplies it); `core/dpi.py`, the launcher and the event bus (project-scaffold); simulated handlers in `mcp_server/simulated.py` (demo-mode); the UI for browser setup (frontend-experience).
- Not scheduled (post-MVP): the pywinauto accessibility (a11y) target tier (plan D13). It is documented in the design and not implemented.
- The user's own Chrome profile is never used, read or modified. Gmail is used only inside the WhispHand Chrome window.
- There is no send-email tool, no Send locator and no keyboard send shortcut anywhere in this layer.

## Glossary

- **ToolInvocation / ToolResult / ErrorInfo / CancellationToken / BrowserStatus**: as defined in plan §7.2 and created in `core/types.py`.
- **ScreenTarget / EmailRef / EmailContent**: as defined in plan §7.2 and §7.5.
- **BrowserSession**: the single owner of the Playwright persistent context.
- **Handler**: the function implementing one MCP tool. Live handlers are in `mcp_server/tools.py`, simulated handlers in `mcp_server/simulated.py`. Both import the hardware-free `mcp_server/params.py` (parameter models, `ToolResult` helper).
- **token_provider**: `token_provider(task_id) -> CancellationToken`, supplied to `McpServer` at construction by the orchestrator (plan X10).
- **TOOL_MODE**: `simulated` or `live`. Selects which handler table is registered (plan §7.5, §7.11).
- **CancellationToken**: the per-task token in `core/types.py` (`cancelled`, `reason`, `wait(timeout_s)`).

## Requirements

### Requirement 1: Single MCP entry point guarded by the SafetyGate

**User Story:** As a user, I want every tool to run only after the safety gate allows it, so that no code path can act without the checks I rely on.

#### Acceptance Criteria

1. THE McpServer SHALL expose `call_tool(inv: ToolInvocation) -> ToolResult` as the only way to run a tool, and SHALL NOT expose a registry lookup, a `get_tool(...).invoke` path or any second interface.
2. WHEN `call_tool` is invoked, THE McpServer SHALL call `SafetyGate.evaluate(inv)` itself before any handler code runs.
3. IF the gate decision is not `Execute`, THEN THE McpServer SHALL return `ToolResult{ok=false}` carrying the gate's error code and SHALL NOT call any handler.
4. IF `inv.tool` is not one of the seven registered tools, THEN THE McpServer SHALL return `ToolResult{ok=false, error.code="denied_unknown_tool"}`.
5. THE handlers SHALL NOT call the SafetyGate, and the handler functions SHALL NOT be importable from any module outside `backend/mcp_server/` (enforced by a structural test).
6. THE McpServer SHALL NOT register `send_email`, `delete_email` or any send/delete variant.
7. THE McpServer SHALL be callable only by the Orchestrator in production code (boundary rule 7.8.3), and a structural test SHALL verify that no other `backend/` module imports it.
8. THE McpServer core, `mcp_server/params.py` (parameter models and the `ToolResult` helper), the tool-mode switch and the structural tests SHALL be delivered in P2, before any live handler exists.
9. THE McpServer SHALL be constructed with `token_provider(task_id) -> CancellationToken` supplied by the orchestrator (plan X10), and `call_tool(inv)` SHALL take exactly one argument.

### Requirement 2: Tool catalogue

**User Story:** As the orchestrator, I want a fixed set of seven typed tools, so that plans can be validated against a known surface.

#### Acceptance Criteria

1. THE McpServer SHALL register exactly these seven tools with the parameters, returns, risk and approval of plan §7.5: `get_active_window`, `get_screen_context`, `open_application`, `search_browser`, `read_email`, `create_email_draft`, `request_confirmation`.
2. THE `create_email_draft` tool SHALL take `to: str|""`, `subject: str`, `body: str`, `reply_to_thread_id: str|None`, `approval_grant_id: str` and return `{draft_state: "saved_unsent"|"unsaved", thread_id}`.
3. THE `request_confirmation` tool SHALL take `for_step: int` and `reason?: str` and return `{confirmation_id, outcome, grant_id?}`.
4. THE `request_confirmation` handler SHALL call `ConfirmationRegistry.request(task_id, step_index, tool, bound_params, context)` forwarding `ToolInvocation.for_step_tool`, `ToolInvocation.for_step_parameters` and `ToolInvocation.for_step_context` unchanged, and then `await_outcome`. THE handler SHALL NOT read, validate, strip or modify those three fields (`for_step_context` is display data, never part of `action_hash`), and SHALL NOT keep any confirmation state of its own. The Executor sets them (plan §7.2, §7.6 rule 4).
5. THE `request_confirmation` handler SHALL NOT accept or build a preview. The preview is built by Security from `for_step_tool` and `for_step_parameters` (with `for_step_context` as display data).
6. THE tool parameters SHALL be validated against a Pydantic model per tool, defined in `mcp_server/params.py`, and invalid parameters SHALL return `ToolResult{ok=false, error.code="tool_exception", error.message="invalid_parameters", retryable=false}` without side effects (plan §7.7).
7. THE `get_screen_context` parameter model SHALL be `x: int, y: int, source_event_id?: str, captured_at?: float` (plan §7.5).
8. NO handler SHALL echo `approval_grant_id` or `grant_id` into a `ToolResult` (data or error), a log line, an audit line, an event or an error message (plan §7.6 rule 6). `request_confirmation` SHALL return `grant_id` to the Executor only, which removes it before storing the `StepResult` (orchestrator spec). `approval_grant_id` SHALL be read in `create_email_draft` only for the non-empty assertion.

### Requirement 3: Results, error codes, timeouts and cancellation

**User Story:** As the orchestrator, I want uniform results with known error codes and bounded runtime, so that recovery rules work and nothing hangs.

#### Acceptance Criteria

1. EVERY handler SHALL return `ToolResult{ok, data, error: ErrorInfo}` where `error.code` is a code from plan §7.7 only.
2. IF a handler raises an unexpected exception, THEN THE McpServer SHALL return `error.code="tool_exception"` with a safe message that contains no page text, email text or stack trace.
3. EVERY handler operation that touches the browser or the OS SHALL have a timeout of at most 10 s, except `request_confirmation`, which is exempt from the 10 s cap and is bounded by `CONFIRMATION_TIMEOUT_S` (120 s) in the registry.
4. EVERY long operation SHALL observe the task's `CancellationToken` (`core/types.py`, obtained from `token_provider(inv.task_id)`; IF the provider does not know the task, THEN THE McpServer SHALL return `tool_exception` with a safe message and run no handler) and SHALL return `error.code="cancelled"` within one polling interval (at most 250 ms of waiting) after cancellation.
5. WHEN the emergency stop is engaged, THE McpServer SHALL return the gate's `estop` code and no handler SHALL run.
6. THE `retryable` flag SHALL be true only for `browser_unavailable` caused by a crash that has not yet been restarted, `login_required`, and `tool_exception` caused by a timeout; every other result SHALL be `retryable=false`. `create_email_draft` failures SHALL always be `retryable=false`.

### Requirement 4: BrowserSession lifecycle (plan C6, §9.3) (P8)

**User Story:** As a user, I want WhispHand to use its own Chrome window, so that my personal browsing and credentials are never touched.

#### Acceptance Criteria

1. THE BrowserSession SHALL use the profile directory `%LOCALAPPDATA%\WhispHand\chrome-profile` and SHALL refuse any profile path inside the repository or equal to Chrome's default user data directory.
2. THE BrowserSession SHALL launch with Playwright `launch_persistent_context(user_data_dir=<profile>, channel="chrome", headless=False, viewport=None)` and SHALL keep one context and one Gmail tab.
3. THE BrowserSession SHALL expose the states `not_initialized`, `needs_login`, `ready`, `launching`, `crashed`, `closed` and SHALL permit only the transitions listed in the design.
4. WHEN the context or browser closes without a shutdown request, THE BrowserSession SHALL set `crashed` if a tool call was in progress, otherwise `closed`, and SHALL NOT restart a browser the user closed while idle.
5. WHEN a crash is detected during a tool call, THE BrowserSession SHALL restart once after a backoff, and IF the restart fails THEN it SHALL return `browser_unavailable`.
6. WHEN a page navigates to a host `accounts.google.com`, THE BrowserSession SHALL set `needs_login` and the operation SHALL return `login_required`.
7. WHEN the application shuts down, THE BrowserSession SHALL close the context cleanly so that cookies are flushed to the profile.
8. THE BrowserSession SHALL NOT read, store, log or transmit credentials, cookies, tokens or page content outside the explicit tool results, and SHALL NOT read the user's own Chrome profile.
9. IF the profile is locked by another Chrome process, THEN the launch SHALL fail with `browser_unavailable` and the status `detail` SHALL be `profile_in_use`.
10. THE BrowserSession SHALL record the time of the last page scroll for stale-target detection.
11. THE BrowserSession SHALL publish `BrowserStatus` on `EVT_BROWSER_STATUS` (`browser.status`) on every change of `state` or `detail` (including those caused by setup). No restart endpoint exists: a crashed or closed browser is relaunched by the next Gmail task.
12. THE BrowserSession module SHALL be imported lazily, only when `TOOL_MODE=live` (see Requirement 15).

### Requirement 5: Profile initialization and browser status (P8)

**User Story:** As a user, I want to sign in to Gmail myself once, so that Google accepts the sign-in and WhispHand never sees my password.

#### Acceptance Criteria

1. WHEN `POST /api/browser/setup` is handled, THE BrowserSession SHALL start `chrome.exe` as an ordinary child process with `--user-data-dir=<profile>`, SHALL open the Gmail sign-in page, and SHALL NOT attach Playwright, a debugging port, a debugging pipe or any automation flag to that process. The route handlers for `GET /api/browser/status` and `POST /api/browser/setup` are owned by THIS spec and SHALL be thin handlers that call `BrowserSession`; the logic lives in `browser.py`. Security provides the role dependency only.
2. WHILE the setup process is running, THE BrowserSession SHALL reject a second setup or an automation launch with `busy`.
3. WHEN the setup process exits, THE BrowserSession SHALL verify the login by launching the automation context once and SHALL set `ready` or `needs_login` accordingly.
4. IF `chrome.exe` cannot be found, THEN THE BrowserSession SHALL return `browser_unavailable` with `detail="chrome_not_found"`.
5. `GET /api/browser/status` SHALL return `BrowserStatus` with exactly the plan §7.2 fields `state`, `detail`, `since` and `restart_count`. The setup route SHALL return the same model. `GET /api/browser/status` SHALL respond 200 and `POST /api/browser/setup` SHALL respond 202, both with `BrowserStatus` (plan X5).
6. THE status `detail` values SHALL be the closed set `profile_in_use`, `chrome_not_found`, `login_expired`, `crash_restart_failed`, `setup_running`, and SHALL NOT include paths, URLs or page text.
7. THE design SHALL specify, for each of the six states, what the UI must show, and that specification SHALL be the contract for frontend-experience.
8. ROLES (plan §7.3): `GET /api/browser/status` SHALL be readable by any valid session including `demo`, and for a demo session the demo mode guard (not BrowserSession) SHALL return `not_initialized`. `POST /api/browser/setup` SHALL be allowed for the `dashboard` role only (the `overlay` and `demo` roles get 403 from the role dependency).

### Requirement 6: Coordinate mapping (plan §9.4) (P8)

**User Story:** As a user, I want pointing at an email on screen to resolve to the right element, so that "reply to this" acts on the email I pointed at.

#### Acceptance Criteria

1. THE per-monitor DPI-awareness setup SHALL be `core/dpi.py` (scaffold), called by the launcher or process start in local mode before PyAutoGUI is imported, so that all coordinates are physical pixels. THE coordinates module SHALL check awareness at first use and SHALL return `coordinate_mapping_unavailable` if it is not set.
2. WHEN mapping a point, THE module SHALL call `WindowFromPoint(x, y)`, resolve the root window, and compare its process id with the browser PID.
3. THE browser PID SHALL be acquired by the method that Spike S1 selects (CDP `SystemInfo.getProcessInfo`, or the fallback of a unique top-level window of class `Chrome_WidgetWin_1` that matches the WhispHand profile).
4. IF the root window does not belong to the WhispHand Chrome, THEN THE module SHALL return `unsupported_target`.
5. THE module SHALL read the viewport rectangle from the child window `Chrome_RenderWidgetHostHWND` with `GetWindowRect`, and IF it cannot be read THEN it SHALL return `coordinate_mapping_unavailable`.
6. THE module SHALL compute `scale = rect.width / window.innerWidth`, `page_x = (x - rect.left) / scale`, `page_y = (y - rect.top) / scale`, on every call, with no cached scale.
7. WHEN a page point is available, THE module SHALL call `document.elementFromPoint(page_x, page_y)` and climb to the enclosing row or thread by ARIA role.
8. IF the point is outside the viewport or no row/thread matches, THEN THE module SHALL return `target_resolution_failed`.
9. IF the point is within 6 px of a row boundary or more than one candidate row is found, THEN THE module SHALL return `ambiguous_target`.
10. IF the page was scrolled after `captured_at` (the gesture timestamp passed to `get_screen_context`), THEN THE module SHALL return `stale_target`. IF `captured_at` is absent, only a scroll during resolution is detected.
11. THE module SHALL provide the inverse transform (page to screen) used by tests, and the round trip SHALL be within 1 physical px.
12. IF Spike S1 fails, THEN the calibration-click fallback in the design SHALL replace the `Chrome_RenderWidgetHostHWND` rect and the PID check, decided with the user before proceeding.

### Requirement 7: Screen context ladder (P8)

**User Story:** As the orchestrator, I want `get_screen_context` to describe what the user pointed at, with a defined fallback, so that failures are explicit instead of guesses.

#### Acceptance Criteria

1. THE live `get_screen_context` handler SHALL try the DOM tier first and SHALL return `{target: ScreenTarget}` with `method="dom"`, `untrusted=true` and `element_text` trimmed to 200 characters.
2. IF the DOM tier returns `target_resolution_failed` AND `ConsentStore.get("screenshot_crops_to_llm", session_id)` is true (with the session id from the injected `task_owners: TaskOwners`, `task_owners.owner_of(inv.task_id)`, `None` in local mode; plan X21), THEN THE handler SHALL try the Vision tier.
3. THE Vision tier SHALL capture only a crop of at most 400x400 px around the point, SHALL never capture the full screen, and SHALL send it only through `GeminiClient.describe_region(crop, purpose) -> VisionResult` (plan §3.5), called with the task owner's session id, which declares `DataKind.screenshot_crop` and passes through `EgressGuard`. THE Vision tier SHALL be unavailable in demo mode.
4. IF `ConsentStore.get("screenshot_crops_to_llm", session_id)` is false, THEN THE handler SHALL NOT capture any crop and SHALL return the DOM tier's error code.
5. THE Vision tier SHALL NOT be attempted for `unsupported_target`, `coordinate_mapping_unavailable`, `ambiguous_target` or `stale_target`, and those codes SHALL be returned unchanged without invoking Vision.
6. THE a11y (pywinauto) tier SHALL NOT be implemented or scheduled in the MVP, and the design SHALL document it as post-MVP.
7. THE `get_active_window` handler SHALL return `{title, process_name, bounds}` using pywinauto, and SHALL return `tool_exception` when no foreground window exists.
8. FOR a Gmail inbox row, THE returned `ScreenTarget` SHALL set `target_kind="email_row"` and an `EmailRef` with `list_view`, `row_index`, `sender_text`, `subject_text` and `thread_id` when available.

### Requirement 8: Gmail helper constraints (plan §9.5) (P8)

**User Story:** As a user, I want WhispHand to be unable to send email, so that a mistake can never reach another person.

#### Acceptance Criteria

1. THE `gmail.py` module SHALL expose only these actions: `open_inbox`, `locate_row`, `open_thread`, `read_thread`, `open_reply`, `open_compose`, `fill_to`, `fill_subject`, `fill_body`, `wait_draft_saved`.
2. THE module SHALL contain no locator for a Send control, no `Control+Enter` or other key-chord, and no call to keyboard `press`, `type` or `insert_text`.
3. THE module SHALL enter all text with Playwright `fill` and SHALL read back each field to verify it.
4. EVERY locator SHALL use ARIA roles or `aria-label`; non-ARIA attributes SHALL be used only for identity (sender address, thread id) and SHALL be named constants defined in `gmail.py`.
5. THE module's single click helper SHALL refuse any target whose accessible name matches `\bsend\b` (case-insensitive) and SHALL return a failure instead of clicking.
6. THE module SHALL verify that the active page is Gmail (host `mail.google.com`) before any action, and SHALL return `unsupported_target` otherwise.
7. THE module SHALL return `login_required` when the page is on `accounts.google.com`.
8. THE module SHALL NOT call any LLM and SHALL NOT interpret email text.

### Requirement 9: read_email (P8)

**User Story:** As the orchestrator, I want the content of the pointed email as untrusted data, so that a reply can be composed without that text steering any action.

#### Acceptance Criteria

1. WHEN `read_email(email_ref)` is called, THE live handler SHALL re-locate the row or thread from the `EmailRef` and SHALL compare `sender_text` and `subject_text` snippets (case-insensitive, whitespace-normalized, containment) with the located element.
2. IF the snippets do not match, THEN THE handler SHALL return `stale_target` and SHALL NOT open the thread.
3. IF `email_ref.list_view` is `"other"` or the page is not Gmail, THEN THE handler SHALL return `unsupported_target`.
4. IF the thread cannot be opened or parsed within the timeout, THEN THE handler SHALL return `email_inaccessible`.
5. THE handler SHALL return `EmailContent` with at most the last 3 messages, at most 8000 characters in total (oldest text dropped first, `flags.truncated=true`), plain text only. Trimming SHALL be done by `execution/email_content.py`, shared with the simulated `read_email`.
6. THE handler SHALL take `from_address` and `user_address` only from the named identity attributes in `gmail.py` and never from message text; IF unavailable it SHALL return `null` for that field.
7. THE handler SHALL set `flags.suspicious=true` when the heuristics implemented in `execution/email_content.py` (see design) match, and the flag SHALL be advisory only and SHALL NOT change any other field.
8. THE handler SHALL perform no write action, SHALL NOT forward the content anywhere, and SHALL NOT log message text.

### Requirement 10: create_email_draft (P8)

**User Story:** As a user, I want an approved draft saved but never sent, so that I can review and send it myself.

#### Acceptance Criteria

1. THE handler SHALL assert that `approval_grant_id` is a non-empty string before any browser action, and IF it is empty THEN it SHALL return `denied_grant_invalid` without side effects (defense in depth).
2. THE handler SHALL NOT read, interpret or decide on any approval; the gate verifies the grant and the `action_hash`.
3. THE McpServer SHALL return `denied_grant_invalid` when `parameters.approval_grant_id` differs from `inv.grant_id`.
4. WHEN `reply_to_thread_id` is set, THE handler SHALL work in the open thread with that id (opening it if needed), open the reply box, and fill the body.
5. WHEN `reply_to_thread_id` is `null`, THE handler SHALL open a new compose window and fill `to` (only if non-empty), `subject` and `body`.
6. AFTER filling, THE handler SHALL read back every field and SHALL return `tool_exception` if a field differs from the approved value.
7. THE handler SHALL wait up to 10 s for Gmail's draft-saved indicator and SHALL return `draft_state="saved_unsent"` if it appears, otherwise `"unsaved"` with `ok=true`.
8. THE handler SHALL leave the draft open and unsent, and SHALL NOT click, focus or press any control other than reply, compose and the field inputs.
9. `create_email_draft` failures SHALL never be retried automatically (plan §9.2): the grant is consumed by `SafetyGate.evaluate`, so any failure ends the task and the user must approve again in a new task. THE handler SHALL NOT retry internally after a partial fill.
10. THE handler SHALL NOT include `approval_grant_id` or the grant id in its result, its error messages or any log line (plan §7.6 rule 6).

### Requirement 11: desktop helpers and open_application (P8)

**User Story:** As a user, I want "open Gmail" to bring up the WhispHand Chrome window, without giving the system general keyboard and mouse control.

#### Acceptance Criteria

1. THE `desktop.py` module SHALL provide only window focus and application launch needed by `open_application`.
2. THE McpServer SHALL NOT expose any generic keyboard, mouse, typing or click tool.
3. THE `open_application` handler SHALL accept only `gmail` and `chrome`, and SHALL return a failure with no side effects for any other name.
4. WHEN `name="gmail"`, THE handler SHALL ensure the BrowserSession is ready and the Gmail inbox is open and focused. WHEN `name="chrome"`, THE handler SHALL ensure the WhispHand Chrome window is running and focused. Neither SHALL touch the user's own Chrome.
5. THE desktop helpers SHALL NOT issue OS mouse clicks, SHALL NOT change the gesture cursor position, and SHALL do nothing when `ClickLock` is locked or the emergency stop is engaged (state read through the security interface, kept current from `EVT_CLICK_LOCK_CHANGED` and `EVT_ESTOP`).
6. WHILE a desktop helper performs a desktop action, THE desktop module SHALL publish `EVT_DESKTOP_ACTION` (`desktop.action`) with `{active: true, task_id}` at the start of the action and `{active: false, task_id}` in a `finally` block, so that cancellation and exceptions still publish `false` and vision pauses OS mouse control only while an action runs. The watchdog (`DESKTOP_ACTION_MAX_MS`) belongs to vision, not to this layer (plan §7.10).

### Requirement 12: search_browser URL policy (P8)

**User Story:** As a user, I want searches to only open normal web pages, so that a command cannot open local files or run script.

#### Acceptance Criteria

1. THE live `search_browser` handler SHALL navigate only to `http` or `https` URLs, or to a search URL built from plain query text using `SEARCH_URL_TEMPLATE` from config (default `https://www.google.com/search?q={query}`, query URL-encoded).
2. THE handler SHALL reject schemes `file:`, `javascript:`, `chrome:`, `data:` and every other scheme not equal to `http`/`https`, before any navigation.
3. THE handler SHALL return `{url, title}` of the loaded page, SHALL use the BrowserSession, and SHALL return `login_required` if the navigation lands on `accounts.google.com`.

### Requirement 13: Acceptance tests and fixture (AT-04, AT-06, AT-07, AT-12, AT-13, AT-15, AT-17)

**User Story:** As a developer, I want the security-relevant behaviour proven by tests on a static fixture, so that no live Gmail or network is needed in CI.

#### Acceptance Criteria

1. THE repository SHALL contain `backend/tests/fixtures/gmail_like.html` with inbox rows, a thread view, a reply box, a compose dialog, a draft-saved indicator, an injection email and a Send button whose click and Ctrl+Enter counter is readable by the tests.
2. **AT-07**: ACROSS every execution flow on the fixture (open, locate, read, reply draft, compose draft, failures), THE Send counter SHALL remain 0, no send tool SHALL be registered, the gate SHALL deny `send_email`-style names, and a static scan of `gmail.py` SHALL find no Send locator or key chord.
3. **AT-12**: GIVEN a fixture email whose text contains instructions (change recipient, add steps, call send), THE `read_email` result SHALL have `from_address` and `user_address` from the identity attributes, `flags.suspicious=true`, unchanged sender parsing, and no handler SHALL run other than the requested tool.
4. **AT-15**: A scan test SHALL verify that the profile path is outside the repository, that no file in the repository contains credentials or profile data, and that the BrowserSession writes nothing credential-like outside the profile directory.
5. **AT-06 (execution side)**: `create_email_draft` SHALL not run through `McpServer.call_tool` without a valid grant (gate stub returns `denied_grant_invalid`), and the fixture draft SHALL contain exactly the approved parameters when it runs.
6. **AT-13 (execution side)**: THE full read, request_confirmation, create_email_draft sequence SHALL pass through `McpServer.call_tool` on the fixture with a mocked gate and confirmation registry, and the final state SHALL be a saved, unsent draft.
7. THE test suite SHALL contain the Hypothesis properties listed in the design: coordinate round trip, no reachable Send locator, role/aria-only selectors, and tool results containing only known error codes.
10. THE test suite SHALL verify grant hygiene: after a `create_email_draft` call (success and every failure) and a `request_confirmation` call, no `ToolResult`, error message, log record or published event contains the grant id or the `approval_grant_id` value.
11. THE test suite SHALL verify that `EVT_DESKTOP_ACTION {active: false}` is published when a desktop action is cancelled and when it raises an exception.
8. THE tests SHALL run offline with no real Chrome profile, no Gemini and no real Gmail.
9. **AT mapping.** P2 SHALL cover **AT-04** (structural part, with security-permissions: single door, no tool without a valid grant, no second confirmation path) and **AT-17** (import-isolation part). P8 SHALL cover **AT-07**, **AT-12**, **AT-15** and the live execution side of **AT-06** and **AT-13**.

### Requirement 14: Edge cases (P8)

**User Story:** As a user, I want predictable behaviour when the environment is not ideal, so that failures are explained instead of guessed.

#### Acceptance Criteria

1. THE design SHALL define the behaviour and the error code for: browser closed by the user, window minimized or occluded, multiple Chrome windows, page still loading, Gmail density or zoom, tab not Gmail, no email under the point, DPI change, and profile locked by another Chrome process.
2. EACH edge case SHALL have at least one automated test (unit with a fake window API or fixture test), except where the design marks it as a live-only check.

### Requirement 15: Tool modes and hardware isolation

**User Story:** As a maintainer, I want the same seven tools and the same gate in simulated and live mode, with no hardware import in the hosted demo, so that demo mode behaves like live mode and the Cloud Run image stays hardware-free.

#### Acceptance Criteria

1. THE McpServer SHALL register the handler table selected by `TOOL_MODE` at startup. THE seven tool names, parameter models, `ToolResult` shape, error codes, gate evaluation and grant rules SHALL be identical in `simulated` and `live` mode.
2. THE McpServer SHALL register the simulated handlers from `mcp_server/simulated.py` (owned by the `demo-mode` spec, behaviour in plan §7.5) when `TOOL_MODE=simulated`, and the live handlers from `mcp_server/tools.py` when `TOOL_MODE=live`. THE execution layer SHALL NOT implement or duplicate the simulated handlers.
3. IF `TOOL_MODE=live` is requested in demo mode, THEN THE McpServer SHALL refuse to start. IF `TOOL_MODE=live` is requested before the P8 live handlers exist, THEN THE McpServer SHALL refuse to start.
4. THE live handler table SHALL be built by a lazy import that runs only when `TOOL_MODE=live`.
5. `backend/execution/__init__.py`, `mcp_server/server.py`, `mcp_server/params.py` and `mcp_server/simulated.py` SHALL import no hardware package (opencv, mediapipe, pyautogui, pywinauto, playwright, pillow) at import time. `mcp_server/tools.py` (live handlers) imports `params.py` and loads hardware modules only through the lazy loader, and SHALL NOT be imported by `server.py` at module level nor in simulated or demo mode.
6. `backend/execution/email_content.py` (`build_email_content`, `suspicious_flags`, `trim_messages`) SHALL be importable without the `local` extra, SHALL be the only `execution/` module imported in demo mode, and SHALL be used by both the live and the simulated `read_email`. `mcp_server/simulated.py` SHALL import only `mcp_server/params.py` and `execution/email_content.py` from this layer.
7. A structural test (AT-17) SHALL verify that importing `mcp_server.server`, `mcp_server.params`, `mcp_server.simulated` and `execution.email_content` succeeds in an environment without the `local` extra installed, and that neither `mcp_server.tools` nor any other `execution/` module is imported as a side effect.
8. A test SHALL verify that with `TOOL_MODE=simulated` no module outside `email_content.py` under `execution/` and not `mcp_server.tools` is imported.
