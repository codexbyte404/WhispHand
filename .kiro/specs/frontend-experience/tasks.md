# Implementation Plan

**Phase:** P5 (Fri 20 - Sun 22 Nov 2026, together with `voice-engine`) and the live integration part of P8/P9 (Mon 30 Nov and Tue 1 Dec 2026). **Deadline:** Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST; internal submission target Fri 4 Dec by 12:00 IST; feature freeze at the end of Tue 1 Dec (plan §12.2).

**Prerequisite phases:** P1 scaffold (pnpm workspace with Vitest + jsdom, Vite app, WS hub, launcher, event bus, shared types), P2 security (sessions, roles, confirmation, e-stop, ClickLock, consent), P3 orchestrator (task events: `task_update`, `activity`, input router, so presence has signals). Voice hooks come from `voice-engine` on the same days (Fri-Sun); until they are merged, `VoiceCard` uses a stub with the same store contract. Live integration (Mon 30 Nov) additionally needs P6 gestures (ClickLock check), P7 fusion (`INPUT_PATH=fusion`) and the P8 live tools from `execution-layer` (live Gmail, `BrowserStatus`).

**Acceptance tests covered (plan §11.3):** AT-11 (full), AT-23 (full), plus the UI sides of AT-05 (overlay role limits in the client), AT-06 (full preview, approve only through an explicit trusted click), AT-08 (cloud-speech dialog lock), AT-09 (e-stop control and hotkey), AT-14 (consent dialog `ui_lock`). Demos B and C are exercised through the manual checklist (task 15.2).

## Overview

Implements `frontend/` (Dashboard, React + TypeScript), `overlay/` (Electron shell `main.js`/`preload.js` and the plain HTML/CSS/JS ghost and card window in `overlay/renderer/`), `assets/` (ghost art and `theme.css` tokens, shared with `demo-mode`) and `backend/core/presence.py` per `requirements.md` and `design.md`. Voice hooks belong to `voice-engine` and are mounted, not written, here. Server-side sessions and confirmation belong to `security-permissions`. The judge demo page belongs to `demo-mode`. No placeholder implementations; no TypeScript or build step in `overlay/`.

**Cut line (plan §12.2):** cut from the bottom: **ghost polish and animation first**, then dashboard polish, then the camera preview panel, then local dashboard breadth. A static, text-labelled ghost must still satisfy every state and the click-through rules. Never cut: consent dialogs, PermissionModal and card window with full preview, Emergency Stop (button and `Ctrl+Alt+X`), the presence table, the Electron window flags, the typed-command fallback.

Planned days (one working day each):

- **Fri 20 Nov (P5 day 1)**: dashboard shell on the WebSocket. Tasks 1, 2, 4, 5.1, 5.5: types, tokens, store, API client, test setup, mock server, session bootstrap, socket hook, status cards, activity log, controls, typed-command box.
- **Sat 21 Nov (P5 day 2)**: tasks 3, 5.2-5.4, 5.6, 6, 11: consent dialogs with ClickLock, BrowserSetupBanner, the dashboard PermissionModal (plan §12.2 puts it on Sat 21 Nov), Emergency Stop, PresenceController (backend) and its bus wiring. The ghost and the card window are not started before Sun 22 Nov.
- **Sun 22 Nov (P5 day 3)**: tasks 7, 8, 9, then 10, 13, 14, 15.1: ghost and card window (plain HTML/CSS/JS, plan §12.2 Sun 22 Nov), Electron shell, `Ctrl+Alt+X`, error states, accessibility, privacy and role tests, properties; AT-11 and AT-23 green. Overflow rule (plan §12.2): the static ghost and card window come first and animation is dropped.
- **Mon 30 Nov (P8 day 19)**: task 12.1-12.3, dashboard/ghost/card live integration with `execution-layer` (live tools) and gestures.
- **Tue 1 Dec (P9 day 20)**: task 12.4, 15.2, 15.3: end-to-end Demos A, B, C with the ghost and card, bug fixing; feature freeze at the end of the day. Task 16 only if time remains (it is the first thing cut).

## Task Dependency Graph

```mermaid
flowchart TD
    T1[1 Types, tokens, store, api, test setup] --> T2[2 Mock server + session and socket hooks]
    T1 --> T3[3 PresenceController + table tests]
    T2 --> T4[4 Dashboard shell + status cards + log]
    T2 --> T5[5 Controls, Privacy, Consent, Browser banner, typed box]
    T2 --> T6[6 PermissionModal + EmergencyStop]
    T3 --> T11[11 Presence wiring on bus and hub]
    T1 --> T7[7 Plain-JS common.js + ghost + shared assets]
    T6 --> T8[8 Card window]
    T7 --> T8
    T7 --> T9[9 Electron shell + preload + tests]
    T8 --> T9
    T4 --> T10[10 Error states]
    T5 --> T10
    T6 --> T10
    T9 --> T12[12 Live integration]
    T10 --> T12
    T11 --> T12
    T9 --> T13[13 Accessibility, no-persistence, role tests]
    T10 --> T13
    T3 --> T14[14 Property tests]
    T9 --> T14
    T13 --> T15[15 Verification, manual checklist, evidence]
    T14 --> T15
    T12 --> T15
    T15 --> T16[16 Polish, cut-line first]
```

```json
{
  "waves": [
    {"wave": 1, "description": "Foundations (Fri 20 Nov)", "tasks": ["1.1", "1.2", "1.3", "1.4", "1.5", "1.6"], "depends_on": []},
    {"wave": 2, "description": "Dashboard shell on the WebSocket (Fri 20 Nov)", "tasks": ["2.1", "2.2", "2.3", "2.4", "4.1", "4.2", "4.3", "4.4", "5.1", "5.5"], "depends_on": ["1.1", "1.2", "1.3", "1.4", "1.5", "1.6"]},
    {"wave": 3, "description": "Consent, ClickLock, PermissionModal, e-stop, presence (Sat 21 Nov)", "tasks": ["3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "5.2", "5.3", "5.4", "5.6", "6.1", "6.2", "6.3", "11.1", "11.2"], "depends_on": ["2.1", "2.2", "2.3", "2.4"]},
    {"wave": 4, "description": "Ghost, card window, Electron shell (Sun 22 Nov)", "tasks": ["7.1", "7.2", "7.3", "8.1", "8.2", "8.3", "9.1", "9.2", "9.3", "9.4"], "depends_on": ["3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "6.1", "6.2", "6.3"]},
    {"wave": 5, "description": "Error states, accessibility, privacy, role tests, properties (Sun 22 Nov)", "tasks": ["10.1", "10.2", "10.3", "13.1", "13.2", "13.3", "13.4", "14.1", "14.2", "14.3", "15.1"], "depends_on": ["4.1", "4.2", "4.3", "4.4", "5.1", "5.2", "5.3", "5.4", "5.5", "5.6", "7.1", "7.2", "7.3", "8.1", "8.2", "8.3", "9.1", "9.2", "9.3", "9.4", "11.1", "11.2"]},
    {"wave": 6, "description": "Live integration (Mon 30 Nov, needs P6, P7 and P8 live tools)", "tasks": ["12.1", "12.2", "12.3"], "depends_on": ["10.1", "10.2", "10.3", "13.1", "13.2", "13.3", "13.4", "14.1", "14.2", "14.3", "15.1"]},
    {"wave": 7, "description": "End to end and verification (Tue 1 Dec, feature freeze at end of day)", "tasks": ["12.4", "15.2", "15.3"], "depends_on": ["12.1", "12.2", "12.3"]},
    {"wave": 8, "description": "Polish (cut first, only if time remains)", "tasks": ["16.1", "16.2", "16.3"], "depends_on": ["15.2", "15.3"]}
  ]
}
```

## Tasks

- [ ] 1. Foundations (Fri 20 Nov)
  - [ ] 1.1 Add TypeScript mirrors in `frontend/src/types/index.ts` for the plan §7.2 models used by this spec (including `BrowserStatus` and `ConsentState`, now plan-defined) and the view types of the design (`WhispState`, `WhispStateMsg`, `PendingView`, `WindowModes`, `Notice`). Mirror plan field names exactly. _Requirements: 3.1, 6.1, 14.2, 20.10_
  - [ ] 1.2 Write the design tokens once in `assets/theme.css` and mirror the identical values in `frontend/src/styles/globals.css` and `tailwind.config.js`; add the test that the three files carry equal values and the contrast-pair test that computes ratios for the pairs in the design and adjusts token values until AA passes. _Requirements: 2.1, 2.2, 2.4_
  - [ ] 1.3 Create `stores/appStore.ts` with the slices of the design (no `persist` except the `ui` allowlist) and selectors. _Requirements: 3.7, 16.1, 16.2_
  - [ ] 1.4 Create `services/api.ts` with only the plan §7.3 calls (including `POST /api/task`), CSRF header on mutations, `credentials:"include"`, error body parsing, status-to-error mapping, timeout, and no body logging. _Requirements: 11.1, 11.2, 11.4, 11.5, 22.1_
  - [ ] 1.5 Configure Vitest, Testing Library, `vitest-axe`, jsdom `matchMedia` mock for `prefers-reduced-motion`, and a Storage spy helper for the dashboard (plan §11.2). _Requirements: 20.9, 20.11_
  - [ ] 1.6 Use the scaffold's pnpm workspace to run Vitest + jsdom for the plain-JS modules: `overlay/package.json` test script, `overlay/test/` directory, fake Electron helpers (`BrowserWindow`, `screen`, `ipcMain`, `globalShortcut`, `session`), fake `WebSocket`, `fetch` and `BroadcastChannel`. No runtime dependency is added to the plain-JS pages (electron stays a dev dependency of `overlay/`). _Requirements: 20.5, 2.10_

- [ ] 2. Session, socket and mock server (Fri 20 Nov)
  - [ ] 2.1 Build `frontend/src/dev/mockServer.ts` (dev and test only) that serves plan §7.3 REST responses and replays plan §7.4 messages (`system_status`, `task_update`, `permission_request`, `confirmation_resolved`, `activity`, `whisp_state`, `cursor_state`, `error`) with scripted scenarios for Demo B and Demo C, e-stop, disconnect, unknown `v`. Export the scenario fixtures as JSON so the ghost and card tests reuse them. Built from the plan contracts only; no invented fields. _Requirements: 20.13_
  - [ ] 2.2 Implement `useSession.ts`: the dashboard reads and strips the URL fragment and exchanges it once with `POST /api/session {launch_token}`, in-memory session, failure and expiry screens, no storage. _Requirements: 9.1, 9.3, 9.4, 9.5, 9.6, 9.7_
  - [ ] 2.3 Implement `useEventsSocket.ts`: connect, `hello` within 3 s, envelope validation, version and unknown-type handling, routing into the store (`system_status` fills `modules`, `settings`, `consent`, `estop`, `browser`, `speech_mode`; no other type does), role-limited sends, `ping`/`pong`, exponential backoff with jitter, resubscribe, resync from the `hello` replay (plan §7.4, X16) with a REST refetch only as fallback. _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.7, 10.10, 10.11_
  - [ ] 2.4 Write Vitest tests with the mock server: hello timing, reconnect backoff with fake timers (1, 2, 4, 8, 10 s cap), state restored from the replayed `system_status`, `task_update` and `permission_request` without REST calls, role-limited message set, unknown `v`/type leaves the store unchanged, bounded buffers. _Requirements: 10.2, 10.3, 10.6, 10.7, 10.8, 20.9_

- [ ] 3. PresenceController (Sat 21 Nov)
  - [ ] 3.1 Create `backend/core/presence.py`: `PresenceContext`, the transition table as a single data structure, pure `transition(ctx, signal)`, effects (`emit`, `schedule`, `cancel`, `publish EVT_TASK_CANCEL`), injectable clock/scheduler, single-consumer serialisation. _Requirements: 12.1, 12.4, 12.5, 12.23, 12.24_
  - [ ] 3.2 Implement the pure derivation of signals from the plan §7.10 topics (`EVT_VOICE_CONTROL`, `EVT_FUSION_HOLD`, `EVT_TASK_UPDATE` status mapping with `plan.error.code`, `EVT_ACTIVITY` `data.code == "busy"`, `EVT_CONFIRMATION_*`, `EVT_ESTOP`), with no other topic and no invented signal. Local mode uses owner key `session_id = None` (plan X17). _Requirements: 12.1, 12.2, 12.25_
  - [ ] 3.3 Implement wake and `wake_timeout` (8000 ms), `fusion_hold_started`/`fusion_emitted`, plan started/executing, permission_request, confirmation_resolved (id match), task completed/failed/cancelled with the success 2000 ms and error 4000 ms timers and the excluded error codes, `busy`, e-stop and reset, and all dismiss semantics including `hidden_task` and `EVT_TASK_CANCEL` publication in `confirming` (`{task_id: None, all: false, reason: "cancel", session_id: None}`, plan §7.10). The dismissal sources are the dashboard button, Esc and the local phrases, all as `control.dismiss` (plan §7.4). _Requirements: 12.6, 12.7, 12.8, 12.9, 12.10, 12.11, 12.12, 12.13, 12.14, 12.15, 12.16, 12.17, 12.18, 12.19, 12.20, 12.21_
  - [ ] 3.4 Implement the fixed caption and hint tables, `since`, re-emit on hello, rejected-signal counter log. _Requirements: 12.6, 12.22, 13.1, 13.3, 13.5_
  - [ ] 3.5 Write `backend/tests/test_presence.py`: table-driven test over every (state, signal) cell including all explicit rejections and the nine invalid-transition groups of the design, fake-clock timer boundaries (7999/8000, 1999/2000, 3999/4000), stale-timer test, `hidden_task` flows, dismiss in every state, caption purity with hostile strings. Add a Hypothesis `RuleBasedStateMachine` for closure, rejection no-op, sticky `blocked`. (AT-11) _Requirements: 20.1, 20.2, 20.3_
  - [ ] 3.6 Write the signal-derivation tests: each §7.10 payload maps to exactly one signal; `fusion_emitted` is the only trigger for `thinking` from `listening`; under `INPUT_PATH=direct` the router's `EVT_FUSION_HOLD emitted` and implicit `wake` (plan §7.10, published by `input_router`) give the same `whisp_state` sequence as the fusion path for Demo B (typed and voice) and Demo C. _Requirements: 12.3, 20.4_

- [ ] 4. Dashboard shell and status panels (Fri 20 Nov, against the mock server)
  - [ ] 4.1 `routes/Dashboard.tsx` layout, header badges (armed, connection, session, static Whisp badge), skip links, landmarks, `aria-live` regions, fog layer with reduced-motion handling, not-found view for unknown paths. _Requirements: 1.1, 1.4, 2.3, 2.5, 2.7_
  - [ ] 4.2 `StatusCard`, `GestureCard`, `OrchestratorCard`, `SecurityCard` rendering from the store with text labels for non-ready states; `VoiceCard` UI frame mounting the `voice-engine` hooks (or a stub with the same store contract until they are merged). _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7_
  - [ ] 4.3 `ActivityLog` (single event shape, bounded ring, filters, Clear, `role="log"`, plain-text rendering, no persistence). _Requirements: 19.1, 19.2, 19.3, 19.4, 19.5, 19.6, 16.4_
  - [ ] 4.4 Component tests for the cards and the log against mock scenarios, including `degraded`, `error`, `locked` text labels. _Requirements: 3.6, 19.1, 20.9_

- [ ] 5. Controls, privacy, consent and typed commands (Fri 20 Nov and Sat 21 Nov)
  - [ ] 5.1 (Fri) `ControlsPanel`: camera, mic, wake word, arming toggles via `POST /api/settings`; disabled arming while e-stop; persistent armed indicator; "Dismiss Whisp" button and Escape (only when no dialog is open) sending `control.dismiss`; `control.subscribe` topics `"cursor_state"` and `"camera"`. _Requirements: 4.1, 4.2, 4.3, 4.4, 4.7, 4.8_
  - [ ] 5.2 (Sat) `ConsentDialog` frame: focus trap, `ui_lock` sent before buttons render, `ui_unlock` on close/unmount/`pagehide`, resend on reconnect, refuse to open while disconnected, free-tier warning text. _Requirements: 5.2, 5.3, 5.4, 5.5, 5.6, 2.8_
  - [ ] 5.3 (Sat) `PrivacySettings`: four flags with descriptions, dialog before enabling, `POST /api/settings/consent`, trusted activation only. _Requirements: 5.1, 5.2, 5.7_
  - [ ] 5.4 (Sat) `BrowserSetupBanner` for all `BrowserStatus` states and the five `detail` messages, fed by the `browser` field of `system_status`; it calls only `GET /api/browser/status` (check again) and `POST /api/browser/setup` (handlers owned by `execution-layer`); setup button, check-again, ARIA busy. _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7_
  - [ ] 5.5 (Fri) Typed-command box in `VoiceCard`: `POST /api/task {text}` with 1-500 characters after trim, counter, 202/409/422/423/503 handling, no auto retry, no persistence, no `selected_email_id`, typed "yes" has no effect on a confirmation. _Requirements: 22.1, 22.2, 22.3, 22.4, 22.5, 22.6_
  - [ ] 5.6 (Sat) Tests: lock/unlock balance with fake socket (open, close, unmount, unload, reconnect), banner per state and detail, toggles disabled during e-stop, consent never auto-enabled, typed box limits (0, 1, 500, 501 chars) and status handling, Escape dismisses only without a dialog. (AT-14 UI side) _Requirements: 5.4, 5.5, 5.6, 18.4, 20.9, 22.2_

- [ ] 6. PermissionModal and Emergency Stop (Sat 21 Nov)
  - [ ] 6.1 `PermissionModal`: full preview (all fields, warnings, identified email, complete body, countdown), focus trap with initial focus on Reject, `alertdialog`, plain-text rendering, no `dangerouslySetInnerHTML`. _Requirements: 8.1, 8.2, 8.3, 8.4, 2.8_
  - [ ] 6.2 Approve and Reject handlers: `isTrusted` guard, single submit, three-id body, 409/404/423 handling, closes on `confirmation_resolved`, disabled when disconnected or expired. _Requirements: 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 8.12, 17.1, 17.2, 17.3_
  - [ ] 6.3 `EmergencyStopButton` (fixed, always enabled, REST then `control.estop`, one retry), e-stop banner with Reset, z-order above the modal backdrop. Tests: always visible and enabled in every state, `approved:true` source scan, synthetic click ignored, voice/typed "yes" has no effect. (AT-06 and AT-09 UI side) _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.8, 8.6, 20.9_

- [ ] 7. Shared assets, `common.js` and the ghost (Sun 22 Nov)
  - [ ] 7.1 Create `assets/ghost/*.svg` (one per state) and `assets/ghost/ghost-states.css`, and `overlay/renderer/common.js` (plain JS, JSDoc typedefs mirroring plan §7.2): session bootstrap for the ghost, session adoption for the card over `BroadcastChannel` `whisphand-overlay` (plan X13), REST client with only the allowed calls, WebSocket client (envelope check, `hello`, backoff, role-limited sends), pure `modeForState`, `renderPreview` using `textContent` only. _Requirements: 1.2, 1.7, 2.9, 9.2, 9.3, 9.4, 9.5, 9.6, 10.1, 10.2, 10.6, 10.7, 11.3, 14.2_
  - [ ] 7.2 `ghost.html/js/css`: transparent body, no interactive elements, render from `whisp_state` only, caption and hint, `setGhostVisible` on visibility change only, `blocked` 3000 ms hide timer, `whisphand:estop` listener, dev frame when the preload is missing, reduced-motion handling (animation deferred to task 16). _Requirements: 1.3, 1.5, 14.1, 14.3, 14.4, 14.5, 14.6, 14.7, 14.8, 14.9, 14.10, 14.11, 13.4, 15.8_
  - [ ] 7.3 Tests (Vitest + jsdom): `modeForState` exhaustive over states × connected × sessionOk × hasPending; one ghost test per state (listening, thinking, executing, confirming, success, error, blocked, idle hidden) asserting label, hint, caption and `setGhostVisible` calls; `common.js` scans (no `/api/settings`, `/api/estop/reset`, `/api/browser/setup`, `dismiss`, `ui_lock`); JSDoc typedef drift test against `frontend/src/types/index.ts` and the committed snapshot. (AT-11) _Requirements: 20.6, 20.7, 20.9, 20.10_

- [ ] 8. Card window (Sun 22 Nov)
  - [ ] 8.1 `card.html/js/css`: preview from `permission_request` (title, every field, FULL body in a scrollable region, identified email, warnings, tool, countdown) rendered with `textContent` only; renders before `setCardVisible(true)`; hidden otherwise; `role="alertdialog"`, focus trap, initial focus on Reject, Escape = Reject. _Requirements: 21.1, 21.2, 21.3, 21.4, 21.5, 21.9, 1.5_
  - [ ] 8.2 Approve, Reject and Cancel task handlers: `isTrusted` guard, single submit, three-id body, 409/404/423 handling shown inside the card, Expired state, closes on `confirmation_resolved`, disabled when disconnected; no persistence. _Requirements: 21.6, 21.7, 21.8, 21.10, 21.11, 17.1, 17.2, 17.3, 17.4_
  - [ ] 8.3 Tests (Vitest + jsdom): full preview with a long body and hostile HTML strings rendered as text, synthetic click ignored, double click submits once, 409/404/423, expired state, both-surfaces-close on `confirmation_resolved`, session adoption retry, storage spy, `approved: true` only in `card.js` and the dashboard modal. (AT-06 UI side) _Requirements: 20.9, 21.3, 21.4, 21.6, 21.7_

- [ ] 9. Electron shell (Sun 22 Nov)
  - [ ] 9.1 `overlay/main.js`: ghost window (clamped `GHOST_SIZE_PX`, exact options, `setIgnoreMouseEvents(true,{forward:true})` at creation and before every `showInactive()`), card window (520×560), pure `centerOnActiveDisplay`, per-show placement, card stacked above the ghost (interim gap G4), crash handling, one-time token handoff via env. _Requirements: 15.1, 15.2, 15.3, 15.4, 15.5, 15.11, 15.12, 15.13_
  - [ ] 9.2 `overlay/preload.js`: `contextBridge` with only `setGhostVisible`, `setCardVisible`, `getLaunchToken` (one-time); main-process IPC validation (boolean arguments, sender window, sender frame origin and page). _Requirements: 15.6, 15.7_
  - [ ] 9.3 Hardening for both windows: navigation and redirect block, `setWindowOpenHandler` deny, permission request/check handlers deny, loopback origin check, no remote content, `Ctrl+Alt+X` registration with constant `executeJavaScript` dispatching `whisphand:estop` in both renderers. _Requirements: 15.8, 15.9, 15.10, 7.6_
  - [ ] 9.4 Vitest tests with fakes (AT-11 and AT-23): window options; ghost never receives `setIgnoreMouseEvents(false)`/`setFocusable(true)`/`show()`/`focus()` in any state; card interactive only through an accepted `setCardVisible(true)` while `confirming`; two distinct windows; size clamp table (100, 119, 120, 140, 160, 161, 1000, NaN, "abc", unset); centring on the display containing the cursor with multi-monitor fakes (negative origin, taskbar-reduced work area), recomputed per show; appears only after wake and hidden at idle; bridge keys exactly three; wrong sender, wrong origin and non-boolean arguments ignored; token once; shortcut registered; navigation, `window.open` and permissions denied. _Requirements: 20.8_

- [ ] 10. Error states (Sun 22 Nov)
  - [ ] 10.1 Implement the Error Handling table E1-E18 and E23 on the Dashboard: banners, toasts, `aria-live`, no auto-retry for mutations, 423 closes modals. _Requirements: 10.8, 18.1, 18.2, 18.3, 22.3_
  - [ ] 10.2 Ghost and card behaviours: hide on disconnect/session loss, error captions from presence only, dev frame, card shows the 409/404 reason inside itself, E22 session retry. _Requirements: 10.9, 14.11, 21.1, 21.7, 9.2_
  - [ ] 10.3 `consent_required` routes to the matching consent prompt without auto-enable; tests for each row of the table that is UI-visible. _Requirements: 18.1, 18.4_

- [ ] 11. Presence wiring (Sat 21 Nov)
  - [ ] 11.1 Wire `PresenceController` to the plan §7.10 topics and to `ws_hub`: subscribe only to `EVT_VOICE_CONTROL`, `EVT_FUSION_HOLD`, `EVT_TASK_UPDATE`, `EVT_ACTIVITY`, `EVT_CONFIRMATION_REQUESTED`, `EVT_CONFIRMATION_RESOLVED`, `EVT_ESTOP`; publish `whisp_state` through `ws_hub` and `EVT_TASK_CANCEL` on dismiss in `confirming`. Confirm that `security-permissions` no longer broadcasts `whisp_state`, and that under `INPUT_PATH=direct` the `input_router` (owned by `ai-orchestrator`) publishes the implicit `wake` and `EVT_FUSION_HOLD emitted`, so presence needs no change at P7. _Requirements: 12.1, 12.2, 12.3, 12.20, 12.22, 12.25_
  - [ ] 11.2 Integration test with fakes: Demo B and Demo C sequences produce the exact `whisp_state` sequences; busy, dismiss-in-confirming (publishes `EVT_TASK_CANCEL`), e-stop and reset. _Requirements: 12.17, 12.20, 12.18, 20.1_

- [ ] 12. Live integration (Mon 30 Nov and Tue 1 Dec)
  - [ ] 12.1 (Mon 30 Nov) Replace the mock server with the real backend in `local` mode: dashboard session via the launcher fragment, ghost session via preload and card session via the channel, `system_status` and `hello` replay, reconnect, role checks (overlay cannot change settings/consent or send dismiss: expect 403 from the server and no UI path to try). _Requirements: 9.1, 9.2, 10.7, 11.3, 17.5_
  - [ ] 12.2 (Mon 30 Nov) Live confirmation round trip with live tools: card and dashboard modal; verify 409 on the second resolver; verify ClickLock suppresses a gesture pinch over Approve; verify voice "yes" does nothing; verify the ghost stays click-through while the card is open. _Requirements: 8.6, 8.8, 17.2, 17.3, 21.10_
  - [ ] 12.3 (Mon 30 Nov) Live e-stop from button, `Ctrl+Alt+X` and voice; reset from the dashboard; gesture arming stays off; ghost badge and dashboard banner. _Requirements: 7.2, 7.4, 7.5, 7.6, 7.7_
  - [ ] 12.4 (Tue 1 Dec) End-to-end Demos A, B and C with live ghost, card and dashboard (and the demo-mode fallback if live Gmail is cut, saying so); fix bugs found; no new features after the end of the day. _Requirements: 20.12, 20.13_

- [ ] 13. Accessibility, privacy and role tests (Sun 22 Nov)
  - [ ] 13.1 axe checks on Dashboard, PermissionModal, ConsentDialog and the card page; keyboard-only walkthrough tests; reduced-motion tests for dashboard, ghost and card; contrast test. _Requirements: 2.4, 2.5, 2.7, 2.8, 20.11_
  - [ ] 13.2 Storage spy test across dashboard, ghost and card: transcripts, previews, plans, tokens never written to Web Storage, IndexedDB or cookies; `persist` allowlist test; production log scrub test. _Requirements: 16.1, 16.2, 16.3, 20.9_
  - [ ] 13.3 Role-limited client test: ghost and card produce only the allowed REST calls and WS messages. (AT-05 UI side) _Requirements: 10.6, 11.3, 17.5, 20.14_
  - [ ] 13.4 Source-scan tests: `approved: true` only in the two Approve handlers; no `dangerouslySetInnerHTML`, `innerHTML` or `insertAdjacentHTML` in the dashboard preview components, `card.js`, `ghost.js` or `common.js`; no `localStorage` in the code paths of sensitive slices. _Requirements: 8.2, 8.6, 16.1, 21.4_

- [ ] 14. Property tests (Sun 22 Nov)
  - [ ] 14.1 Presence properties 1, 2, 5, 6, 7, 9, 20 (Hypothesis). **Validates: Requirements 12.2, 12.4, 12.6, 12.14, 12.18, 12.19, 13.1** _Requirements: 20.2, 20.4_
  - [ ] 14.2 Frontend properties 3, 4, 8, 10, 12, 13, 14 (fast-check or table tests over the finite domains: state × connected × sessionOk × hasPending; event orders). **Validates: Requirements 14.2, 8.6, 5.5, 17.2, 10.6, 10.2** _Requirements: 20.7, 20.9_
  - [ ] 14.3 Electron properties 15, 16, 17, 18, 19 as table tests over fake `screen`, sizes and state sequences. **Validates: Requirements 2.5, 15.1, 15.2, 15.3, 15.4, 15.6** _Requirements: 20.8, 20.11_

- [ ] 15. Verification and handoff
  - [ ] 15.1 (Sun 22 Nov) Run `pytest backend/tests/test_presence.py` and all Vitest suites (dashboard and `overlay/`); fix failures; confirm AT-11 and AT-23 evidence (table test, window flag test, ghost click-through in every state, card interactive only in `confirming`, size, centring on the cursor's display, appears only after wake, hidden at idle, separate card window). _Requirements: 20.1, 20.6, 20.7, 20.8_
  - [ ] 15.2 (Tue 1 Dec) Execute the Manual Demo Checklist in `design.md` on the demo machine (including two monitors) and record results (pass/fail per item, screenshots) in `docs/kiro-evidence/`. _Requirements: 20.12_
  - [ ] 15.3 (Tue 1 Dec) List outcomes of the open gaps (G4, G7 to G10, G12, G13) in the final report for the plan owner (no silent contract changes); hand over to the P9 hardening days. _Requirements: 20.12_

- [ ] 16. Polish (first on the cut line; only if time remains)
  - [ ] 16.1 Ghost animations (float, listening pulse, thinking shimmer, success sparkle) under `prefers-reduced-motion: no-preference`; no loops above 3 Hz. _Requirements: 2.5, 2.6, 14.10_
  - [ ] 16.2 Optional `CameraPanel` with `/ws/camera` canvas, subscribe/unsubscribe on visibility, "Camera off" state. _Requirements: 4.5, 4.6, 4.7_
  - [ ] 16.3 Visual refinement of tokens, fog and glow on the dashboard and card. _Requirements: 2.2, 2.3_
