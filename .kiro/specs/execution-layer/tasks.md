# Implementation Plan

## Overview

The execution layer is built in two phases of `docs/architecture-plan.md` v2.1 §12. Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST. Feature freeze: end of Tue 1 Dec.

| Phase | Dates | Prerequisites | Scope |
|---|---|---|---|
| **P2** | Fri 13 - Sat 14 Nov 2026 | P1 (config, event bus, `core/types.py` models, test tooling). Runs alongside security-permissions. | McpServer core only: `call_tool` as the single door, hardware-free `mcp_server/params.py` (parameter models, `ToolResult` helper), private handler table, `TOOL_MODE` switch, timeout and cancellation wrapper with `token_provider`, `email_content.py`, `request_confirmation` handler (after security-permissions' `ConfirmationRegistry`), structural tests. |
| **P8** | Thu 26 - Mon 30 Nov 2026 | P2, P3 (simulated handlers, orchestrator), P7 (fusion). | Live handlers and everything else: BrowserSession, coordinates, DOM tier, Vision tier, Gmail helper, `read_email`, `create_email_draft`, desktop helpers, live integration. Spike S1 first. |

Acceptance tests: **P2** covers AT-04 (structural part, with security-permissions) and AT-17 (import-isolation part). **P8** covers AT-07, AT-12, AT-15 and the live execution side of AT-06 and AT-13 (the orchestrator spec completes AT-06/AT-13 end to end).

Ownership notes: simulated handlers (`mcp_server/simulated.py`) belong to the `demo-mode` spec and are only registered here (P3 delivers them). `core/dpi.py`, the launcher, the event bus and `core/types.py` belong to scaffold. The UI for browser status and setup belongs to frontend-experience. Hardware modules are imported lazily, only when `TOOL_MODE=live`.

Plan day split:
- Fri 13 Nov (P2 day 2): tasks 1.1 to 1.3 (package skeleton, `email_content.py`, `params.py`, `call_tool`).
- Sat 14 Nov (P2 day 3): tasks 1.4 to 1.8 (tool mode, timeout and cancellation, structural tests, P2 checkpoint). Task 1.6 (`request_confirmation` handler) depends on security-permissions' `ConfirmationRegistry`, which is built the same Saturday: sequence 1.6 AFTER the security-permissions registry task, and use a fake registry in the P2 unit tests so 1.7 does not wait on it.
- Thu 26 Nov (P8 day 15): task 2 (Spike S1 first), task 3 (fixture, BrowserSession, profile setup).
- Fri 27 Nov (P8 day 16): task 4 (coordinates, DOM tier, Vision tier, `get_active_window`, desktop helpers).
- Sat 28 Nov (P8 day 17): task 5 (`gmail.py`, `read_email`, `create_email_draft` on the fixture; AT-07, AT-12, AT-15).
- Sun 29 Nov (P8 day 18): task 6 (`TOOL_MODE=live` through McpServer, orchestrator live run, recovery, crash and login handling).
- Mon 30 Nov (P8 day 19): task 7 (live Demo C and Demo B on the demo machine, dashboard and ghost live integration, checkpoint).

Cut line (plan §12.2): the Vision tier (4.3) is cut first. Live-Gmail Demo C may fall back to demo mode and the fixture run, and the submission says so. Never cut: no-send guarantees, gate wiring, `read_email`, `create_email_draft`, the P2 core.

Open dependencies recorded in design "Open Plan Gaps": G1 (PID method, decided by S1), G10, G16.

## Task Dependency Graph

```mermaid
flowchart TD
    subgraph P2[P2 McpServer core, Fri 13 - Sat 14 Nov]
      T1_1[1.1 Package skeleton and email_content.py] --> T1_2[1.2 Parameter models]
      T1_2 --> T1_3[1.3 call_tool single door]
      T1_3 --> T1_4[1.4 TOOL_MODE switch and handler tables]
      T1_3 --> T1_5[1.5 Timeout and cancellation wrapper]
      SEC[security-permissions ConfirmationRegistry task, Sat 14 Nov] --> T1_6[1.6 request_confirmation handler]
      T1_4 --> T1_6
      T1_5 --> T1_6
      T1_6 --> T1_7[1.7 Structural tests AT-04 and AT-17]
      T1_7 --> T1_8[1.8 P2 checkpoint]
    end
    subgraph P8[P8 Live execution, Thu 26 - Mon 30 Nov]
      T2_1[2.1 Spike S1 on demo machine] --> T2_2[2.2 Record result and fallback]
      T3_1[3.1 Fixture gmail_like.html]
      T2_2 --> T3_2[3.2 BrowserSession states and profile]
      T3_2 --> T3_3[3.3 Profile setup and thin routes]
      T3_2 --> T3_4[3.4 Persistent context launch]
      T3_4 --> T3_5[3.5 Crash, login, shutdown]
      T3_5 --> T3_6[3.6 BrowserSession tests]
      T3_1 --> T3_6
      T3_4 --> T4_1[4.1 coordinates.py]
      T2_2 --> T4_1
      T4_1 --> T4_2[4.2 DOM tier]
      T4_2 --> T4_3[4.3 Vision tier]
      T3_4 --> T4_4[4.4 get_active_window]
      T3_5 --> T4_5[4.5 desktop.py and EVT_DESKTOP_ACTION]
      T4_2 --> T4_6[4.6 Coordinate and screen tests]
      T3_4 --> T5_1[5.1 GmailPage whitelist and constants]
      T3_1 --> T5_1
      T5_1 --> T5_2[5.2 Read side]
      T5_1 --> T5_3[5.3 Draft side]
      T5_2 --> T5_4[5.4 Live read_email and create_email_draft]
      T5_3 --> T5_4
      T5_4 --> T5_5[5.5 Static scans, AT-07, AT-12, AT-15]
      T4_2 --> T6_1[6.1 Remaining live handlers and loader]
      T4_4 --> T6_1
      T4_5 --> T6_1
      T5_4 --> T6_1
      T6_1 --> T6_2[6.2 TOOL_MODE=live through McpServer]
      T6_2 --> T6_3[6.3 AT-06 and AT-13 live execution side]
      T6_2 --> T6_4[6.4 Orchestrator live run, recovery, crash and login]
      T5_5 --> T6_5[6.5 Hypothesis properties]
      T6_3 --> T7_1[7.1 Live Demo C and Demo B]
      T6_4 --> T7_1
      T7_1 --> T7_2[7.2 Dashboard and ghost live integration]
      T7_2 --> T7_3[7.3 Checkpoint]
      T6_5 --> T7_3
    end
    T1_8 --> T2_1
    T1_8 --> T3_1
```

```json
{"waves":[
  ["1.1"],
  ["1.2"],
  ["1.3"],
  ["1.4","1.5"],
  ["1.6"],
  ["1.7"],
  ["1.8"],
  ["2.1","3.1"],
  ["2.2"],
  ["3.2"],
  ["3.3","3.4"],
  ["3.5","4.1","4.4","5.1"],
  ["3.6","4.2","4.5","5.2","5.3"],
  ["4.3","4.6","5.4"],
  ["5.5","6.1"],
  ["6.2","6.5"],
  ["6.3","6.4"],
  ["7.1"],
  ["7.2"],
  ["7.3"]
]}
```

## Tasks

### P2: McpServer core (Fri 13 - Sat 14 Nov)

- [ ] 1. McpServer core (P2)
  - [ ] 1.1 Create the packages `backend/mcp_server/` and `backend/execution/`. `execution/__init__.py` and every `mcp_server/` module import no hardware package at import time. Add `execution/email_content.py` with pure helpers `build_email_content`, `suspicious_flags` (advisory heuristics, interim rule G10) and `trim_messages` (last ≤3 messages, ≤8000 characters, oldest first, `truncated` flag), plus snippet and address normalization helpers. _Requirements: 9.5, 9.7, 15.5, 15.6_
  - [ ] 1.2 Create the hardware-free `mcp_server/params.py` (plan X10): the Pydantic parameter models for the seven tools exactly as plan §7.5 (including `captured_at` on `GetScreenContextParams`), importing `EmailRef` and the shared types from their owning files, plus the `ToolResult` helper. `tools.py` (live handlers, P8) and `simulated.py` (demo-mode) import it; create `tools.py` only as the live-table loader stub. Invalid parameters map to `tool_exception` with message `invalid_parameters`, `retryable=false`. _Requirements: 1.8, 2.1-2.3, 2.6, 2.7_
  - [ ] 1.3 In `mcp_server/server.py`, build `McpServer(token_provider, ...)` with `token_provider(task_id) -> CancellationToken` supplied by the orchestrator (plan X10), and implement `call_tool(inv) -> ToolResult` (one argument) as the only public method: `SafetyGate.evaluate` first, non-`Execute` returns the gate code with no handler call, unknown tool `denied_unknown_tool`, parameter validation, `approval_grant_id` equality check against `inv.grant_id` (`denied_grant_invalid`), exception mapping to `tool_exception` with safe messages. No registry access, no send/delete names. Use a fake gate until security-permissions lands. _Requirements: 1.1-1.6, 2.6, 3.1, 3.2, 3.5, 10.3_
  - [ ] 1.4 Implement the `TOOL_MODE` switch: the handler table is built once at startup from `mcp_server/simulated.py` (demo-mode, registered only; use stub handlers in P2 tests until P3 delivers it) or from the live loader (lazy import inside the loader function). `live` is refused in demo mode and while the live handlers do not exist. Same seven tools, return shapes, error codes and gate in both modes. _Requirements: 15.1-15.4_
  - [ ] 1.5 Implement the timeout and cancellation wrapper: per-operation timeout ≤10 s (except `request_confirmation`), 250 ms wait slices, `CancellationToken` from `token_provider(inv.task_id)`, `cancelled` result, retryable only for `tool_exception` caused by a timeout; a `task_id` unknown to the provider returns `tool_exception` with a safe message and runs no handler (no never-cancelled fallback). _Requirements: 1.9, 3.3, 3.4, 3.6_
  - [ ] 1.6 Implement the `request_confirmation` handler (shared by both tool modes). **Depends on** security-permissions' `ConfirmationRegistry` task, built the same Saturday (Sat 14 Nov): do this task AFTER that task. Forward `inv.for_step_tool`, `inv.for_step_parameters` and `inv.for_step_context` unchanged to `ConfirmationRegistry.request(task_id, step_index, tool, bound_params, context)`, then `await_outcome`; the handler never reads or strips them (no removal of a `context` key), keeps no state, builds no preview, is exempt from the 10 s cap, and returns `grant_id` to the Executor only (never logged or echoed elsewhere). P2 unit tests use a fake registry. _Requirements: 2.3-2.5, 2.8, 3.3_
  - [ ] 1.7 Structural and unit tests (AT-04 structural part, AT-17 import-isolation part): single door, handlers unimportable outside `mcp_server/`, only the orchestrator imports the server, no send/delete names, no generic input tool, gate precedes handlers, unknown tool, grant mismatch, invalid parameters, tool-mode equivalence, `live` refused in demo mode and before P8, AT-17: importing `mcp_server.server`, `mcp_server.params`, `mcp_server.simulated` and `execution.email_content` succeeds without the `local` extra and imports neither `mcp_server.tools` nor any other `execution/` module, `request_confirmation` forwarding of all three `for_step_*` fields (fake registry), grant hygiene (no grant id in results, logs or errors), unknown `task_id` from the token provider, timeout and cancel with a fake clock. Hypothesis: known error codes only, bounded and cancellable. _Requirements: 1.1-1.9, 2.4-2.6, 2.8, 3.1-3.6, 11.2, 13.9, 13.10, 15.1-15.8_
  - [ ] 1.8 P2 checkpoint: run `ruff` and the test suite offline, confirm no hardware import in `mcp_server/` and `execution/__init__.py`, record AT-04 and AT-17 evidence in `docs/kiro-evidence/`. _Requirements: 13.8, 13.9_

### P8: Live handlers and live integration (Thu 26 - Mon 30 Nov)

- [ ] 2. Spike S1: viewport, PID and mapping verification (Thu 26 Nov, FIRST task of P8)
  - [ ] 2.1 On the demo machine, run a throwaway script (not committed to `backend/`) that launches the persistent Chrome context and checks: (a) per-monitor DPI awareness through `core/dpi.py`, (b) `WindowFromPoint` to root window PID, (c) PID from CDP `SystemInfo.getProcessInfo` and, if unavailable, the `Chrome_WidgetWin_1` title and profile match, (d) `Chrome_RenderWidgetHostHWND` rect, (e) `scale = rect.width / innerWidth` at 100 %, 125 %, 150 % display scaling and browser zoom 90/110 %, (f) `elementFromPoint` on 5 inbox rows. Timebox: 90 minutes. _Requirements: 6.1-6.7_
  - [ ] 2.2 Record the result in `docs/kiro-evidence/` and state the decision: which PID method works (closes G1) and whether mapping is reliable. **Fallback if S1 fails:** the calibration-click flow in the design (user clicks two known corners of the WhispHand Chrome window to derive rect and scale), decided with the user before proceeding; `coordinates.py` then takes the rect from calibration instead of `Chrome_RenderWidgetHostHWND`. Vision stays consent-gated. _Requirements: 6.3, 6.5, 6.12_

- [ ] 3. Fixture and BrowserSession (Thu 26 Nov; precedes all DOM-tier work)
  - [ ] 3.1 Create `backend/tests/fixtures/gmail_like.html` per the design (rows with sender address attribute, thread view, Reply, reply box, Compose, compose dialog, delayed draft-saved indicator, Send button with `window.__sendClicks` counting click and Ctrl+Enter, injection email, deceptive display-name row, scroll and zoom). _Requirements: 13.1_
  - [ ] 3.2 In `execution/browser.py`: profile path resolution under `%LOCALAPPDATA%\WhispHand\chrome-profile`, refusal of repo-internal and default-Chrome paths, `BrowserStatus` (plan fields), state machine with the transition table, publication on `EVT_BROWSER_STATUS` on every state or detail change. _Requirements: 4.1, 4.3, 4.11, 5.5_
  - [ ] 3.3 Implement profile setup: locate `chrome.exe`, start it with `--user-data-dir` and no automation flags, `busy` while running, post-exit verification launch, closed `detail` set, status published on `EVT_BROWSER_STATUS` on every change. Implement the route handlers owned by this spec for `GET /api/browser/status` (any session; demo gets `not_initialized` from the demo mode guard, not BrowserSession) and `POST /api/browser/setup` (dashboard role only), as thin handlers that only call `BrowserSession`; Security supplies the role dependency only. No restart endpoint. _Requirements: 4.11, 5.1-5.6, 5.8_
  - [ ] 3.4 Implement `launch_persistent_context(channel="chrome", headless=False, viewport=None)`, single page, PID capture per the S1 decision, scroll-time tracker, `ensure_ready(token)`. _Requirements: 4.2, 4.10, 6.3_
  - [ ] 3.5 Implement crash detection, one restart with 1 s backoff, idle-close handling (lazy relaunch on the next tool, interim rule G16), `accounts.google.com` detection to `needs_login` and `login_required`, profile-lock failure to `profile_in_use`, clean shutdown. _Requirements: 4.4-4.9_
  - [ ] 3.6 Unit tests with fake Playwright and fixture integration: every transition, restart limit, login detection, status published on every change, shutdown flush call, no credential access, profile refusal. Write the state-to-UI table check (status contract). _Requirements: 4.1-4.12, 5.5-5.7, 14.2_

- [ ] 4. Coordinates, screen context and desktop (Fri 27 Nov)
  - [ ] 4.1 Implement `coordinates.py`: DPI awareness check (set by `core/dpi.py`), `WindowFromPoint`, root window, PID check, `Chrome_RenderWidgetHostHWND` rect, scale, forward and inverse transforms, error codes, no cached rect or scale, calibration fallback if S1 required it. _Requirements: 6.1-6.6, 6.11, 6.12_
  - [ ] 4.2 Implement the DOM tier in `screen_context.py`: `elementFromPoint`, climb by ARIA role, 6 px boundary and multiple-candidate ambiguity, stale detection against `captured_at`, `ScreenTarget` and `EmailRef` construction, 200-character trim, `untrusted=true`. _Requirements: 6.7-6.10, 7.1, 7.5, 7.8_
  - [ ] 4.3 Implement the Vision tier: `ConsentStore.get("screenshot_crops_to_llm", session_id)` (`session_id = task_owners.owner_of(inv.task_id)` from the injected `task_owners: TaskOwners`, `None` in local mode; plan X21) checked before any capture, crop ≤400x400 clamped to the viewport, no full-screen capture, `GeminiClient.describe_region(crop, purpose)` called with the owner session id -> `VisionResult` (test double until the real client is available), unavailable in demo mode, `EgressDenied` mapped to `consent_required`. Cut-line item. _Requirements: 7.2-7.4_
  - [ ] 4.4 Implement `get_active_window` with pywinauto. Document the post-MVP a11y tier in the module docstring only, with no code. _Requirements: 7.6, 7.7_
  - [ ] 4.5 Implement `desktop.py` with focus and launch only (restore and focus the WhispHand window by PID), no mouse or keyboard synthesis. No-op while `ClickLock` or e-stop is active (state read through the security interface). Publish `EVT_DESKTOP_ACTION {active: true, task_id}` at the start of each action and `{active: false, task_id}` in a `finally` block (the watchdog is vision's). _Requirements: 11.1, 11.2, 11.5, 11.6_
  - [ ] 4.6 Tests: fake Win32 layer for PID mismatch, minimized, multiple windows, DPI change; fixture tests for ambiguous, stale, loading and no-row cases; no-capture-without-consent test; desktop lock and announce tests, including that cancellation and exceptions still publish `active=false`. _Requirements: 6.1-6.12, 7.1-7.8, 11.5, 11.6, 13.11, 14.2_

- [ ] 5. Gmail helper and email tools (Sat 28 Nov)
  - [ ] 5.1 Create `GmailPage` in `gmail.py` with only the whitelisted actions, named identity constants, the single locator builder (role/aria only), the click helper that refuses `\bsend\b` names, host and login checks. _Requirements: 8.1-8.8_
  - [ ] 5.2 Implement `locate_row`, `open_thread`, `read_thread`: snippet re-location with `stale_target`, `email_inaccessible`, identity from constants only, trimming and suspicious flag through `execution/email_content.py`. _Requirements: 9.1-9.8_
  - [ ] 5.3 Implement `open_reply`, `open_compose`, `fill_to/subject/body` (with `fill` and read-back) and `wait_draft_saved` (≤10 s). _Requirements: 8.3, 10.4-10.8_
  - [ ] 5.4 Implement the live `read_email` and `create_email_draft` handlers in `mcp_server/tools.py` (non-empty grant assertion, reply and compose paths, read-back, no automatic retry of any draft failure, no echo of `approval_grant_id` into results, logs or errors, with tests for success and every failure path). _Requirements: 2.8, 9.1-9.8, 10.1-10.10, 13.10_
  - [ ] 5.5 Static-scan tests for `gmail.py` (no `\bsend\b`, no `press`, `type`, `Control+Enter`, no class or positional selectors), fixture tests for each action, then AT-07 (Send counter stays 0 across all flows including failures, no send tool, gate stub denies send-style names), AT-12 (injection email and deceptive display name; identity fields, `suspicious=true`, no extra tool executed), AT-15 (profile path outside the repo, no credential-like files in the repo, nothing credential-like written outside the profile). _Requirements: 8.2, 8.4, 8.5, 13.2-13.4_

- [ ] 6. Live wiring and recovery (Sun 29 Nov)
  - [ ] 6.1 Implement the remaining live handlers in `mcp_server/tools.py`: `get_active_window`, `get_screen_context` (ladder with `captured_at`), `open_application` (allowlist `gmail`, `chrome`), `search_browser` (URL policy, `SEARCH_URL_TEMPLATE`), and the lazy live-table loader. Hardware modules are imported only inside the loader. _Requirements: 7.1-7.8, 11.3, 11.4, 12.1-12.3, 15.4_
  - [ ] 6.2 Wire `TOOL_MODE=live` through `McpServer` and the real gate: the same seven tools, shapes and codes as simulated mode; `live` refused in demo mode. Re-run the P2 structural tests against the live table. _Requirements: 15.1-15.5, 1.1-1.7_
  - [ ] 6.3 AT-06 and AT-13 execution side: `call_tool` sequence read, request_confirmation, create_email_draft on the fixture with fakes; denied-grant path; draft equals approved parameters. _Requirements: 13.5, 13.6_
  - [ ] 6.4 Orchestrator live run against the fixture and then Gmail: verify the recovery table of plan §9.2 (`browser_unavailable` restart and one retry, `login_required` pause until `EVT_BROWSER_STATUS` reports `ready`, no retry of `create_email_draft`), crash handling and login handling. _Requirements: 3.6, 4.4-4.6, 4.11, 10.9_
  - [ ] 6.5 Hypothesis properties: coordinate round trip, no Send locator reachable, role/aria selectors, known error codes only, URL policy, EmailContent bounds, bounded and cancellable, browser state machine, desktop lock and announce. _Requirements: 13.7_

- [ ] 7. Live demos and checkpoint (Mon 30 Nov)
  - [ ] 7.1 Live Demo C (point at a Gmail email, "reply to this") and Demo B ("open Gmail and draft an email to my professor") on the demo machine, covering Gmail selectors, draft-saved indicator, profile lock, and 100/125/150 % scaling. If live Demo C is unreliable, apply the cut line (demo mode plus fixture run) and say so. _Requirements: 14.1, 14.2_
  - [ ] 7.2 Dashboard and ghost live integration: confirm that `EVT_BROWSER_STATUS` and the `GET /api/browser/status` states drive the `BrowserSetupBanner` contract in the design. The UI itself is owned by frontend-experience. _Requirements: 5.5-5.7_
  - [ ] 7.3 Checkpoint: run `ruff` and the full test suite offline, update `docs/kiro-evidence/`, report unresolved gaps (G1 if S1 is open, G10, G16) to the user. _Requirements: 13.8, 14.1, 14.2_
