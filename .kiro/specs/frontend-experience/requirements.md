# Requirements Document

## Introduction

This spec covers the LOCAL-mode user interfaces of `docs/architecture-plan.md` (v2.1, authoritative; §2.4, §3.8, §4, §5, §6, §7.2-7.4, §7.10, §7.11, §7.12 X1-X23, §8.1-8.3, §9.3, §11.3, §12). Phases: P5 (Fri 20 - Sun 22 Nov 2026, together with `voice-engine`) and the live integration part of P8/P9 (Mon 30 Nov and Tue 1 Dec 2026). The deadline is Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST; feature freeze is the end of Tue 1 Dec. The judge demo page belongs to the `demo-mode` spec and is not covered here (plan §2.4: two runtime modes; this spec is `local` only).

Three local user interfaces (plan §4):

- **Dashboard** (React 18 + TypeScript, `frontend/`, route `/`, runs in a Chrome tab). It owns the microphone and mounts the voice hooks that `voice-engine` defines. It shows module status, the activity log, a typed-command box, privacy and consent controls, the always-visible Emergency Stop, and the PermissionModal.
- **Ghost** (plain HTML/CSS/JS in `overlay/renderer/ghost.html|ghost.js|ghost.css`). A 140×140 px frameless, transparent, always-on-top character window hosted by a minimal Electron shell (`overlay/main.js`, `overlay/preload.js`, plain JavaScript, no build step). It is click-through and non-focusable in every state, centred on the active monitor, and hidden when the state is `idle`.
- **Card window** (plain HTML/CSS/JS in `overlay/renderer/card.html|card.js|card.css`). A second, separate 520×560 px Electron window, shown only in `confirming`, interactive and focusable only then. It holds the full reply preview with Approve, Reject and Cancel task.

The backend `PresenceController` (`backend/core/presence.py`) is the single owner of Whisp state and the only emitter of `whisp_state`. The ghost renders it; `security-permissions` does not broadcast it. This spec defines the controller's complete state machine because plan §3.8 assigns it here.

### Scope boundaries

| Concern | Owner |
|---|---|
| Wake word, stop phrases, `useVoice`, `useWakeWord`, `useSpeechAvailability`, `VoiceHarness`, `voice_event`/`voice_status` sending, cloud-speech consent flow logic, sending `control.wake`/`control.dismiss` for the local phrases | `voice-engine`. This spec mounts those hooks and renders their state. |
| Sessions, roles, CSRF, `ConfirmationRegistry`, `ClickLock`, e-stop, consent store, `/api/*` behaviour | `security-permissions`. This spec is a client. |
| Task lifecycle, `TaskPlan`, `POST /api/task`, `input_router` | `ai-orchestrator`. |
| `BrowserStatus` production and the `GET /api/browser/status` and `POST /api/browser/setup` handlers | `execution-layer`. This spec is a client of both routes. |
| Judge demo page (`demo/`) | `demo-mode`. It reuses `assets/ghost/*` and `assets/theme.css` from this spec. |
| Launcher (launch tokens, env handoff, `GHOST_SIZE_PX` handoff), WS hub (including replay on `hello`, X16), event bus, static serving (X7) | `project-scaffold`. |

## Glossary

- **Dashboard**: route `/`. **Ghost**: the floating character window. **Card window**: the confirmation window. **Whisp**: the character shown by the ghost.
- **Presence state**: one of `idle`, `listening`, `thinking`, `executing`, `confirming`, `success`, `error`, `blocked` (plan §4).
- **Wire state**: the `state` field of `whisp_state` `{state, hint?, caption?, since}` (plan §7.4).
- **Ghost mode**: `hidden` (not shown) or `passive` (visible, click-through, non-focusable). The ghost has no interactive mode.
- **Card mode**: `hidden` or `interactive` (visible, accepts mouse and keyboard focus).
- **Active monitor**: the display containing the mouse cursor at the moment a window is shown (`screen.getDisplayNearestPoint(screen.getCursorScreenPoint())`); placement uses the centre of that display's work area.
- **Trusted activation**: a real mouse click or keyboard Enter/Space on a focused control, with `event.isTrusted === true`.
- **Plain-JS modules**: `ghost.js`, `card.js`, `common.js` and the Electron `main.js`/`preload.js`.

### Plan gaps and conflicts affecting this spec

Listed in `design.md` under "Plan Gaps". Only the items the plan still leaves open remain (G4, G7, G8, G9, G10, G12, G13; the other former gaps are settled by plan §7.4, §7.10 and §7.12 X5, X7, X13, X16, X17). Where this document makes a choice because the plan is silent, the requirement says "(Interim rule, gap G#)".

## Requirements

### Requirement 1: Three local interfaces and the plain-JS split

**User Story:** As the user, I want a dashboard, a small ghost and a confirmation card that each do one job, so that the ghost never blocks my desktop and approvals are never ambiguous.

#### Acceptance Criteria

1. THE Dashboard SHALL be the React + TypeScript app in `frontend/`, served at `/`, with no other route except a "not found" view (with a link to `/`) for unknown paths.
2. THE Ghost and the Card window SHALL be plain HTML/CSS/JS pages in `overlay/renderer/` (no framework, no bundler, no runtime npm dependency, no TypeScript), served by the backend at `/overlay/` in local mode only, and hosted by the Electron shell in `overlay/`.
3. THE Ghost and Card window SHALL NOT mount the voice hooks, SHALL NOT request the microphone or camera, and SHALL NOT render settings, consent or privacy controls.
4. THE Dashboard SHALL NOT render the ghost window; it MAY render a static Whisp badge for the current wire state.
5. THE Ghost and Card pages SHALL set `<html>` and `<body>` backgrounds to fully transparent so each Electron window shows only the character or the card surface.
6. THE Electron shell SHALL create two windows (ghost and card). The ghost SHALL never become interactive; the card SHALL be interactive only while shown in `confirming` (requirements 14, 15, 21).
7. THE only shared code between the three interfaces SHALL be `assets/ghost/*.svg`, `assets/ghost/ghost-states.css`, `assets/theme.css` (design tokens) and the JSON contracts of plan §7.2-7.4. The dashboard SHALL mirror the token values in `tailwind.config.js` and `styles/globals.css`.

### Requirement 2: Design tokens, identity and accessibility

**User Story:** As the user, I want a dark, futuristic, subtly spooky interface that is readable and calm, so that I can trust it while it controls my computer.

#### Acceptance Criteria

1. THE design tokens SHALL be defined once as CSS custom properties in `assets/theme.css` (used by the ghost, the card window and the demo page) and mirrored with identical values in `frontend/src/styles/globals.css` and `tailwind.config.js` for the dashboard: palette, typography, glow, fog, spacing, radius, motion durations and easings (values in `design.md` "Design Tokens"). A test SHALL assert the three files carry the same token values.
2. THE palette SHALL be dark (near-black violet backgrounds), with a cold spectral cyan accent, a pale violet secondary accent, a warm amber for warnings and a red reserved for Emergency Stop, `blocked` and destructive states.
3. THE "spooky" identity SHALL be limited to: soft fog gradients, a faint glow around active elements, and the ghost-like Whisp character. No gore, jump motion, flashing, or text that obscures information.
4. THE app SHALL meet WCAG 2.1 AA: text contrast ≥ 4.5:1 (≥ 3:1 for large text and UI component boundaries), visible focus rings with ≥ 3:1 contrast, and state conveyed by text or icon in addition to colour.
5. WHEN `prefers-reduced-motion: reduce` is set, THE app SHALL disable looping animations, parallax, fog drift and glow pulsing, SHALL replace transitions with instant or opacity-only changes, and SHALL still convey every state by text and static icon.
6. THE app SHALL NOT flash content more than 3 times per second.
7. THE app SHALL be fully operable by keyboard on the Dashboard, with a logical tab order, landmarks, and `aria-live` regions for status changes (polite for activity, assertive for e-stop and permission requests).
8. THE PermissionModal and ConsentDialog SHALL trap focus, return focus on close, and expose `role="dialog"` (or `alertdialog` for the PermissionModal), `aria-modal="true"`, and an accessible name.
9. THE ghost art SHALL come from `assets/ghost/*.svg` and `assets/ghost/ghost-states.css`, shared with the demo page. These assets SHALL load no external resource, font or script (the CSP of plan §8.7 item 9 applies to the shared files).
10. THE plain-JS pages SHALL use no third-party code and no runtime npm dependency (plan §4, §6).

### Requirement 3: Dashboard status panels

**User Story:** As the user, I want a status card for each engine, so that I can see what WhispHand is doing at a glance.

#### Acceptance Criteria

1. THE Dashboard SHALL render a `GestureCard`, `VoiceCard`, `OrchestratorCard` and `SecurityCard`, each built on `StatusCard`, and each showing the module's `ModuleStatus` (`state`, `detail`, `since`) from `system_status` / `GET /api/status` (plan §7.2, §7.3).
2. THE `GestureCard` SHALL show the gesture module state, `armed`, `locked`, `fps` and the cursor `state` from `cursor_state` while subscribed.
3. THE `VoiceCard` SHALL show the `voice_status` `state` (`off | wake_listening | command_listening | unavailable`), the `speech_mode` (`local | cloud | unavailable`), the live partial transcript (in memory only), the typed-command box of requirement 22, and the push-to-talk control when `speech_mode` is `cloud`. The voice hooks belong to `voice-engine`.
4. THE `OrchestratorCard` SHALL show the current `TaskPlan` from `task_update`: `goal`, `status`, `revision`, `current_step`, and each step's `action`, `tool` and `status`, plus `error` (code and safe message) when present. WHEN no plan exists it SHALL show "No active task".
5. THE `SecurityCard` SHALL show: session role and expiry, e-stop `{engaged, since, source}`, the four consent flags (`transcripts_to_llm`, `email_content_to_llm`, `screenshot_crops_to_llm`, `cloud_speech`), `ClickLock` status derived from the security `ModuleStatus` (`locked`), and any pending confirmation (title, tool, time remaining from `expires_at`).
6. WHEN a `ModuleStatus.state` is `error`, `degraded` or `locked`, THE card SHALL show a text label and icon in addition to colour.
7. THE Dashboard SHALL render each card from the store only; cards SHALL NOT open their own network connections.

### Requirement 4: Controls, arming and camera preview

**User Story:** As the user, I want to switch the camera, microphone and gesture control on and off, so that I decide what is active.

#### Acceptance Criteria

1. THE Dashboard SHALL provide toggles for `camera_enabled`, `mic_enabled`, `wake_word_enabled` and `gesture_control_armed`, applied through `POST /api/settings` with CSRF (plan §7.3, §7.9). THE toggle values SHALL be read from the `settings` object of `system_status` and `GET /api/status` (plan §7.4, X5).
2. WHILE e-stop is engaged, THE arming toggle SHALL be disabled with the reason "Emergency stop engaged" and re-arming SHALL remain a separate explicit user action after e-stop reset (plan §8.3).
3. WHEN `gesture_control_armed` is switched on, THE Dashboard SHALL show a persistent "Gesture control armed" indicator in the header. The default state SHALL be disarmed (plan §7.9).
4. THE `mic_enabled` toggle SHALL be the only control the Dashboard uses to start or stop microphone use; the voice hooks SHALL observe it as defined by `voice-engine` requirement 11.
5. THE `CameraPanel` (cut-line item, plan §12.2) SHALL be optional. WHEN present, it SHALL send `control` `{action:"subscribe", topics:[...]}` with topic `"camera"` and render binary JPEG frames from `/ws/camera` onto a canvas. WHEN the panel is hidden or the tab is hidden, it SHALL unsubscribe.
6. THE `CameraPanel` SHALL show "Camera off" when `camera_enabled` is false and SHALL NOT retain or persist any frame beyond the current canvas draw. Frames SHALL NOT be sent anywhere.
7. THE Dashboard SHALL subscribe to topic `"cursor_state"` (`control.subscribe`) only while the `GestureCard` is visible.
8. THE Dashboard SHALL provide a "Dismiss Whisp" button, enabled while the wire state is not `idle` or `blocked`, that sends `control` `{action:"dismiss"}`, and SHALL send the same message on Escape when no dialog is open (inside the PermissionModal, Escape is Reject, requirement 8.4). Dismissal never cancels a running task except during `confirming` (requirement 12.20).

### Requirement 5: Privacy settings, consent dialogs and ClickLock

**User Story:** As the user, I want to grant or withdraw each data permission knowingly, so that nothing leaves my machine without my consent.

#### Acceptance Criteria

1. THE `PrivacySettings` panel SHALL show the four consent flags of plan §7.9, each with a plain-language description of what is sent, where, and the egress policy (`docs/privacy-and-egress-policy.md`), and a switch that opens a `ConsentDialog` before enabling.
2. WHEN a consent flag is turned on, THE Dashboard SHALL first show the `ConsentDialog` and SHALL call `POST /api/settings/consent` `{flag, value}` only after the user activates "Allow" by trusted activation. Turning a flag off SHALL need no dialog.
3. THE `ConsentDialog` for `transcripts_to_llm`, `email_content_to_llm` and `screenshot_crops_to_llm` SHALL state that free-tier Gemini content may be used by Google to improve products and may be read by reviewers, and that a paid tier and a test mailbox should be used for recordings (plan §8.5).
4. WHEN any `ConsentDialog` opens, THE Dashboard SHALL send `control` `{action:"ui_lock", reason:"consent_dialog"}` before rendering the dialog's actionable buttons, and SHALL send `control` `{action:"ui_unlock", reason:"consent_dialog"}` when the dialog closes (any path), when the component unmounts, and on `pagehide`/`beforeunload` (plan §8.2; `voice-engine` 6.3 uses the same mechanism for the cloud-speech dialog).
5. THE ui_lock/ui_unlock calls SHALL be balanced: N locks SHALL be followed by N unlocks, including after a WebSocket reconnect (a reconnect while a dialog is open SHALL resend `ui_lock`).
6. IF the WebSocket is not connected when a consent dialog should open, THEN THE dialog SHALL NOT open and the UI SHALL show "Reconnecting, try again" (the lock cannot be guaranteed).
7. THE consent switches, `/api/settings` and `/api/settings/consent` calls SHALL exist only in the Dashboard role. THE ghost and card window SHALL NOT contain them.
8. WHEN `speech_mode` is `cloud_allowed` and the user enables cloud speech, THE flow SHALL follow `voice-engine` requirement 6; this spec only provides the dialog frame and lock.

### Requirement 6: BrowserSetupBanner

**User Story:** As the user, I want to be told when the WhispHand Chrome profile is not ready, so that I know how to fix it.

#### Acceptance Criteria

1. THE `BrowserSetupBanner` SHALL read `BrowserStatus` from the `browser` field of `system_status` and `GET /api/status` (plan §7.4, X5), SHALL call only `GET /api/browser/status` (Check again, fallback refetch) and `POST /api/browser/setup` (the handlers are owned by `execution-layer`), and SHALL render the `BrowserStatus` of plan §7.2 (`state`, `detail`, `since`, `restart_count`) and the states of plan §9.3: `not_initialized`, `needs_login`, `ready`, `launching`, `crashed`, `closed`.
2. WHEN state is `not_initialized`, THE banner SHALL show a "Set up Gmail window" button that calls `POST /api/browser/setup` (dashboard role) and then shows instructions: sign in manually in the WhispHand Chrome window and close it. THE UI SHALL state that WhispHand never sees credentials.
3. WHEN state is `needs_login`, THE banner SHALL show "Sign in to Gmail in the WhispHand Chrome window" and a Check-again control that refetches `GET /api/browser/status`.
4. WHEN state is `crashed` or `closed`, THE banner SHALL show an error banner naming the state and offer Retry (refetch status). It SHALL NOT offer to restart the browser through any endpoint other than `POST /api/browser/setup` (the plan defines no restart endpoint). WHEN `detail` is one of `profile_in_use`, `chrome_not_found`, `login_expired`, `crash_restart_failed`, `setup_running`, the banner SHALL show a fixed, per-value message and instruction (design "BrowserStatus detail messages").
5. WHEN state is `ready`, THE banner SHALL be hidden or collapsed to a "Gmail window ready" chip.
6. WHEN state is `launching`, THE banner SHALL show a busy indicator with `aria-busy="true"`.
7. THE banner SHALL display only fields that exist in `BrowserStatus` (plan §7.2); unknown extra fields SHALL be ignored.

### Requirement 7: Emergency Stop

**User Story:** As the user, I want a stop button that is always visible and a hotkey that works anywhere, so that I can halt WhispHand immediately.

#### Acceptance Criteria

1. THE Dashboard SHALL render `EmergencyStopButton` in a fixed position visible at every scroll position, in every dialog state, and in every breakpoint. It SHALL be red, labelled "Emergency Stop" in text, and reachable first or last in tab order via a skip link.
2. WHEN activated by trusted activation, THE button SHALL call `POST /api/estop` with CSRF and SHALL also send `control` `{action:"estop"}` when the socket is open. A second activation while engaged SHALL be a no-op with feedback.
3. THE EmergencyStopButton SHALL NOT be disabled by any loading state, by `ClickLock`, or by an open modal. A modal SHALL leave the button reachable (the PermissionModal SHALL NOT cover it).
4. WHILE e-stop is engaged (from `estop.engaged` in `system_status` or `GET /api/status`), THE Dashboard SHALL show a persistent red banner "Emergency stop engaged since <time> (source)" and a "Reset" control that calls `POST /api/estop/reset` (dashboard role only).
5. THE Dashboard SHALL be usable to reset e-stop only through a trusted activation of "Reset". Reset SHALL NOT re-arm gestures.
6. THE Electron shell SHALL register the global shortcut `Ctrl+Alt+X`. WHEN pressed, the ghost and card renderers SHALL trigger `POST /api/estop` through the overlay session (requirement 15.8).
7. THE ghost and dashboard SHALL both display the e-stop outcome: the ghost shows `blocked` (requirement 13.4) and the Dashboard shows the red banner.
8. IF `POST /api/estop` fails (network or 5xx), THEN THE UI SHALL retry once immediately, show "Emergency stop request failed. Close WhispHand if needed." and keep the button enabled.

### Requirement 8: PermissionModal and explicit approval

**User Story:** As the user, I want to see exactly what will be created and approve it with my own click, so that nothing happens without my say-so.

#### Acceptance Criteria

1. WHEN `permission_request` arrives, THE Dashboard SHALL open the `PermissionModal` showing the FULL preview from `ConfirmationPreview`: `title`, every entry in `fields` (for `email_draft`: `to`, `subject`, the complete `body`, `in_reply_to{sender,subject}`), `identified_email{sender,subject}`, every string in `warnings`, the tool name, and a countdown to `expires_at`.
2. THE modal SHALL render the complete `body` without truncation, in a scrollable region with a visible scroll affordance, as plain text (no HTML interpretation). Email text and preview fields SHALL be rendered as text nodes and never via `dangerouslySetInnerHTML` or Markdown/HTML rendering.
3. WHEN `warnings` contains an entry (for example "No recipient" or `suspicious_content`), THE modal SHALL show it above the body with an icon and text.
4. THE modal SHALL offer exactly two actions, Approve and Reject, plus Escape/close which SHALL behave as Reject. THE Approve control SHALL be enabled only after the preview has rendered and SHALL be disabled when `now >= expires_at`.
5. THE Approve handler SHALL run only on a trusted activation (`event.isTrusted === true`; pointer click, or Enter/Space on the focused button). Synthetic `dispatchEvent` clicks SHALL be ignored.
6. NO code path SHALL call `POST /api/task/confirm` with `approved: true` other than the Approve handlers of `PermissionModal` (dashboard) and the card window (`card.js`). The typed-command box (a typed "yes" is just task text), voice transcript handling, `useVoice` hooks, WebSocket message handlers and keyboard shortcuts other than the focused Approve button SHALL NOT be able to approve. A voice or typed "yes", "approve" or "confirm" SHALL have no effect on a pending confirmation.
7. THE call SHALL be `POST /api/task/confirm` with body `{confirmation_id, correlation_id, step_index, approved}`, all three ids taken from the pending request (plan §7.3). The button SHALL be disabled while the request is in flight (no double submit).
8. WHEN the response is `409`, THE UI SHALL close the modal and show a notice with the `reason` (`already_resolved | expired | cancelled | not_pending`). WHEN `404`, it SHALL close the modal and show "This request no longer exists".
9. WHEN `423` is returned, THE UI SHALL close the modal and show the e-stop banner state.
10. THE Reject action SHALL call the same endpoint with `approved:false`.
11. WHILE the PermissionModal is open, THE Dashboard SHALL ignore pointer events that are not trusted for the modal's buttons, and SHALL rely on `ClickLock` (backend) to suppress gesture-made OS clicks. THE frontend SHALL NOT claim to suppress gesture clicks itself.
12. WHEN `confirmation_resolved` arrives for the same `confirmation_id` (from either surface), THE modal SHALL close, move focus back to the previously focused element, and show the outcome in the activity region.
13. THE PermissionModal SHALL NOT persist preview content to `localStorage`, `sessionStorage`, `IndexedDB`, cookies or the URL.

### Requirement 9: Session bootstrap

**User Story:** As the user, I want each surface to obtain its own authenticated session without typing anything, so that other local processes cannot use the API.

#### Acceptance Criteria

1. THE Dashboard SHALL read the launch token from the URL fragment on load, remove the fragment immediately with `history.replaceState`, and exchange it once via `POST /api/session` with body `{launch_token}` (plan §7.3, §8.1). THE token SHALL NOT be stored in any storage, logged, or sent anywhere except that call.
2. THE Ghost SHALL obtain the overlay launch token by calling `window.whisphand.getLaunchToken()` (one-time, ghost window only) and exchange it once via `POST /api/session` `{launch_token}`. THE Card window SHALL NOT receive the launch token: because the plan issues one overlay token for two renderers, the card SHALL obtain `{csrf_token, role, expires_at}` (never the token) from the ghost over a same-origin `BroadcastChannel` named `whisphand-overlay`, held in memory only, and SHALL open its own `/ws/events` socket with its own `hello` (both windows use one Electron session partition, so the HttpOnly cookie is shared; plan X13). WHEN `getLaunchToken()` is unavailable or returns nothing, THE Ghost SHALL stay hidden (`setGhostVisible(false)`) and the Card SHALL stay hidden; the card SHALL ask the channel again every 1000 ms until the session expires.
3. WHEN the exchange succeeds, THE app SHALL keep `{csrf_token, role, expires_at}` in memory only (Zustand `session` slice, not persisted) and rely on the HttpOnly cookie for the browser session (`credentials: "include"`).
4. THE app SHALL send the CSRF token in `X-WhispHand-CSRF` on every mutating REST call and in the WebSocket `hello`.
5. WHEN the exchange fails with 401 or 403, THE app SHALL show "Session could not start. Close and reopen WhispHand." and SHALL NOT retry with the same token (single use).
6. WHEN the session expires (REST 401 or WebSocket close `4401` after a previously successful session), THE Dashboard SHALL show a blocking "Session expired" screen and the ghost and card SHALL hide. None SHALL loop: the plan defines no refresh endpoint (local sessions last 12 h; the user relaunches WhispHand).
7. THE app SHALL NOT use `localStorage` or `sessionStorage` for the token, CSRF token, transcripts, email text, previews, or plan content (requirement 16).

### Requirement 10: WebSocket client and message handling

**User Story:** As the user, I want the UI to stay in sync with the backend and recover from drops, so that what I see is current.

#### Acceptance Criteria

1. THE `useEventsSocket` hook SHALL connect to `/ws/events` after the session exists, and SHALL send `hello` `{csrf_token, role}` as the first message within 3 s of opening (plan §7.4).
2. THE hook SHALL parse every JSON message against the envelope `{v, type, id, ts, correlation_id, payload}`. WHEN `v` is not `1`, THE hook SHALL drop the message, show a non-blocking "Incompatible message version" notice once per type, and log only the type and `v` (gap G8).
3. WHEN `type` is unknown for `v:1`, THE hook SHALL ignore it and log only the type.
4. THE hook SHALL route messages into the store: `system_status` (the full `GET /api/status` body, plan §7.4, X5, X16) to `modules`, `settings` (including `speech_mode`), `consent`, `estop` and `browser`, with no other WebSocket type for settings, consent, click lock, e-stop or browser changes; `task_update` to `task`; `permission_request` to `confirmation`; `confirmation_resolved` to `confirmation` and notices; `activity` to the activity log; `whisp_state` to `whisp`; `cursor_state` to `cursor`; `gesture_event` to `gesture`; `voice_event` echo to `voice` (in memory); `error` to the error handler; `ping` to a `pong` reply.
5. THE Dashboard hook SHALL send only message types the dashboard role may send: `hello`, `voice_event`, `voice_status` (both through `voice-engine` hooks), `control` with `wake`, `dismiss`, `cancel_task`, `estop`, `ui_lock`, `ui_unlock`, `subscribe`, and `ping`/`pong`.
6. THE ghost and card socket code (`common.js`) SHALL send only `hello`, `ping`/`pong`, and `control` with `cancel_task` or `estop` (plan §7.4, §8.1). It SHALL NOT send `voice_event`, `voice_status`, `wake`, `dismiss`, `ui_lock`, `ui_unlock` or `subscribe`.
7. WHEN the socket closes unexpectedly (not 4401), THE hook SHALL reconnect with exponential backoff (1 s, 2 s, 4 s, 8 s, capped at 10 s) with jitter, SHALL resend `hello` and subscriptions on reconnect, and SHALL rely on the replay the hub performs after a successful `hello` (plan §7.4, X16: `system_status`, the latest `task_update` and any pending `permission_request` with its original `expires_at`) to resynchronise. As a fallback only (replay missing or a REST error banner), THE hook MAY refetch `GET /api/status` and `GET /api/task/{id}` for the current task.
8. WHILE disconnected, THE Dashboard SHALL show a "Disconnected, reconnecting" banner, SHALL mark all cards "stale", and SHALL disable Approve (a pending confirmation SHALL NOT be approvable without a live socket). THE Emergency Stop button SHALL remain enabled and SHALL use REST.
9. WHILE disconnected, THE ghost SHALL call `setGhostVisible(false)` and THE card SHALL call `setCardVisible(false)` within one render (a response to an already sent POST is still handled).
10. THE hook SHALL treat server `ping` with a `pong` and SHALL NOT send `ping` more often than once per 15 s.
11. THE hook SHALL keep an unbounded-growth guard: the activity log and partial transcript buffers SHALL be bounded (gap G9).

### Requirement 11: REST client, roles and error mapping

**User Story:** As a developer, I want one API client that applies CSRF and maps errors uniformly, so that every call behaves the same.

#### Acceptance Criteria

1. THE `services/api.ts` module SHALL expose only calls to the routes in plan §7.3 and no others. It SHALL send `credentials:"include"` and, for mutating methods, `X-WhispHand-CSRF`. `GET /api/settings`, `GET /api/status` and `GET /api/browser/status` are readable by any session role; `POST /api/settings` is dashboard only (plan §7.3).
2. THE client SHALL parse error bodies `{"error": {"code","message","details"?}}` and map status codes to the error states of requirement 18.
3. THE ghost and card (`common.js`) SHALL contain no function for `POST /api/settings`, `POST /api/settings/consent`, `POST /api/estop/reset`, `POST /api/browser/setup` or `POST /api/task` (enforced by a source-scan test), and the dashboard module `services/api.ts` is the only client for those routes. `common.js` SHALL call only `POST /api/session`, `GET /api/status`, `GET /api/task/{id}`, `POST /api/task/confirm`, `POST /api/task/{id}/cancel` and `POST /api/estop`.
4. THE client SHALL never log request or response bodies for `/api/task/confirm` or `/api/task/*` beyond the status code and the error code.
5. THE client SHALL apply a request timeout and SHALL surface a timeout as `503`-class "service unavailable" UI.

### Requirement 12: PresenceController state machine (backend)

**User Story:** As the user, I want one authority for what Whisp shows, so that the dashboard, ghost and card never disagree.

#### Acceptance Criteria

1. `backend/core/presence.py` SHALL define `PresenceController` as the only component that computes Whisp state and the only emitter of `whisp_state` messages (plan §7.8 rule 7, §7.10). `security-permissions` SHALL NOT broadcast `whisp_state`; it publishes `EVT_ESTOP`, which this controller consumes.
2. THE controller SHALL derive its signals only from the plan §7.10 topics, with exactly this mapping:

   | Signal | Topic and payload |
   |---|---|
   | `wake`, `wake_timeout`, `dismiss` | `EVT_VOICE_CONTROL` `{signal}` (a typed command publishes `wake` first: implicit wake, published only by `input_router`, local mode only, never by `voice_gateway`) |
   | `fusion_hold_started`, `fusion_emitted` | `EVT_FUSION_HOLD` `{state: "started"\|"emitted"}`; `fusion_emitted` is the only trigger for "command accepted → thinking" |
   | `plan_started`, `plan_executing`, `task_completed`, `task_failed(code)`, `task_cancelled` | `EVT_TASK_UPDATE` `{plan}` derived from `plan.status`: `planning`, `executing`, `completed`, `failed` (code = `plan.error.code`), `cancelled`; status `confirming` yields no signal |
   | `busy` | `EVT_ACTIVITY` with `data.code == "busy"` |
   | `permission_request`, `confirmation_resolved` | `EVT_CONFIRMATION_REQUESTED`, `EVT_CONFIRMATION_RESOLVED` |
   | `estop`, `estop_reset` | `EVT_ESTOP` `{engaged}` true / false |

   No other topic and no invented signal name SHALL be used.
3. WHILE `INPUT_PATH=direct` (until P7), the input router (plan §2.4, §7.10; owned by `ai-orchestrator`) publishes the implicit `wake` for typed input and publishes `EVT_FUSION_HOLD {state:"emitted"}` itself right after `EVT_MULTIMODAL_INPUT`; from P7 Fusion publishes `started`/`emitted`. THE controller SHALL consume these signals identically on both paths, so the `whisp_state` sequence is the same before and after P7. This spec adds no producer duty for the router.
4. THE state set SHALL be exactly `idle`, `listening`, `thinking`, `executing`, `confirming`, `success`, `error`, `blocked`. No other state value SHALL ever be emitted.
5. THE controller SHALL implement the transition table of `design.md` ("Transition Table") exactly. For every pair (state, signal) the table SHALL define either a transition (with effects) or an explicit rejection.
6. WHEN a signal is not a valid transition for the current state, THE controller SHALL reject it: the state, hint and caption SHALL stay unchanged, no `whisp_state` SHALL be emitted, no timer SHALL change, and one counter-only debug log line (signal name, state, no content) SHALL be written.
7. WHEN `wake` arrives in `idle`, THE controller SHALL move to `listening`, set `wake_open` and start the wake-session idle timer of `WAKE_IDLE_MS` (8000 ms, inclusive; plan §7.11). WHEN a further `wake` or voice activity arrives in `listening`, the timer SHALL restart.
8. WHEN the wake-session idle timeout elapses while in `listening` (`wake_timeout`), THE controller SHALL move to `idle`. WHEN it elapses in any other state, THE controller SHALL clear `wake_open` and SHALL NOT change state.
9. WHEN `fusion_emitted` arrives in `listening` (or in `idle`, `success` or `error` while `wake_open`), THE controller SHALL move to `thinking` and clear any hint. In every other state it SHALL be rejected (a dropped busy input is handled by `busy`).
10. WHEN `fusion_hold_started` arrives in `listening`, THE controller SHALL stay in `listening` and set the hint "point at it". WHEN the hold resolves (`fusion_emitted`), the hint SHALL be cleared and the state SHALL become `thinking`.
11. WHEN the plan becomes ready (`task_update` with `plan.status == "executing"`), THE controller SHALL move `thinking` to `executing`.
12. WHEN `permission_request` arrives, THE controller SHALL move to `confirming` from `thinking`, `executing`, or `idle` with `hidden_task` set (requirement 12.19), and SHALL store `confirmation_id` for matching.
13. WHEN `confirmation_resolved` arrives with the stored `confirmation_id` and `outcome == "approved"`, THE controller SHALL move `confirming` to `executing`. WHEN the outcome is `rejected`, `expired` or `cancelled`, it SHALL move `confirming` to `idle`.
14. WHEN `task_update` shows `plan.status == "completed"`, THE controller SHALL move to `success` and start a 2000 ms timer; WHEN the timer fires in `success`, it SHALL move to `idle`.
15. WHEN `task_update` shows `plan.status == "failed"` with an `error.code` outside {`approval_rejected`, `approval_expired`, `cancelled`, `estop`}, THE controller SHALL move to `error` with a fixed caption for the code and start a 4000 ms timer; WHEN the timer fires in `error`, it SHALL move to `idle`. For the excluded codes it SHALL NOT enter `error`.
16. WHEN `task_update` shows `plan.status == "cancelled"`, THE controller SHALL move to `idle`.
17. WHEN `busy` arrives while the state is not `idle`, THE controller SHALL keep the state and set the hint "busy" (cleared on the next state change; gap G12).
18. WHEN `estop` arrives from any state, THE controller SHALL move to `blocked` and SHALL cancel any running timers. State `blocked` SHALL persist until `estop_reset` (`EVT_ESTOP {engaged:false}`, published after `POST /api/estop/reset` succeeds), and then SHALL move to `idle`. Every other signal in `blocked` SHALL be rejected.
19. WHEN `dismiss` arrives in `listening` or `thinking`, THE controller SHALL move to `idle` and clear `wake_open`. IF a task is active, the task SHALL continue (gap G7: no cancel). WHEN it arrives in `executing`, THE controller SHALL move to `idle` on the wire, set an internal `hidden_task` flag, and SHALL NOT cancel the task. While `hidden_task` is set, `executing`-level updates SHALL NOT change the wire state, a `permission_request` SHALL still move to `confirming` (safety first), and completion or failure SHALL clear the flag without showing `success` or `error`.
20. WHEN `dismiss` arrives in `confirming`, THE controller SHALL treat it as REJECT: it SHALL publish `EVT_TASK_CANCEL {task_id: None, all: false, reason: "cancel", session_id: None}` (plan §8.3 and §7.10, which list presence as a producer only for `dismiss` while `confirming`) and SHALL move to `idle` only when the resulting `confirmation_resolved` (outcome `cancelled`) arrives. WHEN `dismiss` arrives in `success` or `error`, THE controller SHALL move to `idle` and cancel the transient timer. WHEN it arrives in `idle`, it SHALL be accepted with no state change. WHEN it arrives in `blocked`, it SHALL be rejected.
21. THE only source of `dismiss` SHALL be `control.dismiss` sent by the dashboard: the Dismiss button, Esc when no dialog is open, or the local phrases "dismiss" / "go away" captured by `voice-engine` (plan §7.4). It is routed to `voice_gateway`, which publishes `EVT_VOICE_CONTROL {signal:"dismiss"}` (plan §7.10); the `overlay` role cannot send it (plan §7.4, §8.1). The idle timeout of requirement 12.8 is the other dismissal path (plan §4).
22. THE controller SHALL emit `whisp_state` `{state, hint?, caption?, since}` on every accepted transition and on hint/caption changes, and SHALL re-emit the current state to a newly connected socket (hello complete) so a reconnecting client resynchronises. (The hub replay of plan §7.4/X16 covers `system_status`, `task_update` and `permission_request` only, not `whisp_state`, so this re-emit stays here.)
23. THE controller SHALL use an injectable clock/scheduler so all timers are testable with fake time. A stale timer (scheduled in a previous state) SHALL never fire an action.
24. THE controller SHALL be safe to call from the event-bus thread; all signal handling SHALL be serialised (single lock or single-consumer queue).
25. IN local mode, THE controller SHALL treat every bus payload as belonging to the one owner (`session_id = None`, plan X17), SHALL publish `EVT_TASK_CANCEL` with `session_id: None`, and SHALL send `whisp_state` through `ws_hub` without a session id, so the dashboard and the overlay (same user) receive it. A payload that carries a non-`None` `session_id` SHALL NOT occur in local mode and SHALL be ignored with a counter-only log line.

### Requirement 13: Whisp captions, hints and the blocked state

**User Story:** As the user, I want Whisp to say short, safe things, so that no private text appears on the desktop.

#### Acceptance Criteria

1. THE `caption` and `hint` fields SHALL come only from a fixed table of strings in `presence.py` (design "Caption and Hint Rules"). THEY SHALL NOT include email text, subject, sender, recipient, reply body, transcript text, `element_text`, or any value taken from a tool result.
2. THE only surfaces that show email text SHALL be the card window and the dashboard PermissionModal. THE ghost SHALL never receive or render email text.
3. THE error caption SHALL map from `ErrorInfo.code` (plan §7.7) to a fixed phrase; unknown codes SHALL map to "Something went wrong".
4. IN `blocked`, THE ghost SHALL show a persistent red "Stopped" badge and SHALL hide 3000 ms after entering `blocked` (renderer-side presentation timer; the wire state remains `blocked` until reset; gap G7). THE Dashboard SHALL keep the red banner of requirement 7.4 until reset.
5. THE `since` field SHALL be the controller's timestamp (unix seconds) of the last accepted transition.

### Requirement 14: Ghost renderer and click-through rule

**User Story:** As the user, I want Whisp to appear only when I call it and never block my pointing, so that it is helpful and out of the way.

#### Acceptance Criteria

1. THE Ghost SHALL render only from the latest `whisp_state`. It SHALL NOT infer, extend or predict state.
2. THE mapping from wire state to window modes SHALL be a pure function `modeForState(state, connected, sessionOk, hasPending)` in `common.js` returning `{ghost, card}`: `ghost` is `hidden` when disconnected, without session, or `idle`, and `passive` for `listening`, `thinking`, `executing`, `confirming`, `success`, `error` and `blocked`; `card` is `interactive` if and only if state is `confirming`, a pending confirmation exists, and the socket and session are OK, otherwise `hidden`.
3. THE Ghost SHALL appear only after "Hey Whisp": it is visible if and only if the wire state is not `idle`. The wire state leaves `idle` only through `wake` (voice or the implicit wake of typed input), through a `permission_request` for a task the user dismissed while it ran (`hidden_task`, safety), or through `estop` (the red "Stopped" badge). These are the only appearance paths (gap G7).
4. THE Ghost SHALL call `window.whisphand.setGhostVisible(bool)` only when its computed visibility changes, and SHALL have no way to request an interactive or focusable window.
5. THE Ghost SHALL be click-through and non-focusable in EVERY state, including `confirming` and `blocked`. THE Ghost SHALL keep its size while the card window is open.
6. THE Ghost SHALL render a distinct, text-labelled appearance for each of `listening`, `thinking`, `executing`, `confirming`, `success`, `error`, `blocked`, with a `hint` and `caption` line, inside the configured square size (140×140 px by default). A simple static rendering using `assets/ghost/*.svg` and `ghost-states.css` SHALL satisfy the states (cut line).
7. WHILE `confirming`, THE Ghost SHALL show only the label "Needs your OK". It SHALL contain no buttons and no preview text.
8. THE Ghost SHALL never take keyboard focus in any state and SHALL NOT steal focus when it appears (`showInactive`).
9. WHEN the preload API is absent (running `ghost.html` in a normal browser during development), THE page SHALL render in a bordered dev frame, and `setGhostVisible` calls SHALL be no-ops logged to the dev console.
10. THE Ghost SHALL animate only when `prefers-reduced-motion` is not set; with reduced motion it SHALL use static art with the text label.
11. WHILE disconnected, THE Ghost SHALL call `setGhostVisible(false)` within one render.

### Requirement 15: Electron shell, windows and preload bridge

**User Story:** As the user, I want the floating windows to behave like a ghost that never blocks my clicks, and to be as locked down as the dashboard.

#### Acceptance Criteria

1. THE `overlay/main.js` (plain JavaScript) SHALL create exactly two `BrowserWindow`s, both with `frame:false`, `alwaysOnTop:true`, `skipTaskbar:true`, `hasShadow:false`, `resizable:false`, `show:false`, and `webPreferences` `{contextIsolation:true, nodeIntegration:false, sandbox:true, webviewTag:false, preload}`:
   - **ghost**: `width` and `height` equal to the ghost size, `transparent:true`, `focusable:false`.
   - **card**: 520×560 px, `focusable:false` until shown.
2. THE ghost size SHALL come from `GHOST_SIZE_PX` (default 140), SHALL be clamped to the range 120 to 160, and SHALL fall back to 140 when the value is missing or not an integer (plan X13: the launcher passes the value to Electron through the environment).
3. THE ghost SHALL call `setIgnoreMouseEvents(true, {forward:true})` when it is created and before every show, SHALL be shown only with `showInactive()` (never `show()` or `focus()`), and SHALL NEVER call `setIgnoreMouseEvents(false)` or `setFocusable(true)`, in every state.
4. THE ghost and card SHALL be placed by a pure function `centerOnActiveDisplay(screen, width, height)` that uses the display returned by `screen.getDisplayNearestPoint(screen.getCursorScreenPoint())` and returns the position that centres the window in that display's `workArea`. THE position SHALL be recomputed every time the window is shown (hidden to visible), not cached.
5. WHEN `setCardVisible(true)` is accepted, THE shell SHALL position the card, call `setFocusable(true)`, `show()` and `focus()`. WHEN `setCardVisible(false)` is accepted, THE shell SHALL call `hide()` and `setFocusable(false)`. THE card SHALL be stacked above the ghost (Interim rule, gap G4) so the preview is never covered; the ghost stays click-through.
6. THE preload SHALL expose via `contextBridge.exposeInMainWorld('whisphand', ...)` only: `setGhostVisible(bool)`, `setCardVisible(bool)`, `getLaunchToken()` (returns the token once, then `null`). No `ipcRenderer`, `process`, `require` or `shell` SHALL be exposed.
7. THE main process SHALL validate every IPC call: the argument of the two setters SHALL be strictly a boolean, and the sender frame SHALL be checked (`event.senderFrame` URL origin is `http://127.0.0.1:<port>` and path is the page of the window that owns the capability). `setGhostVisible` and `getLaunchToken` SHALL be accepted only from the ghost window; `setCardVisible` only from the card window. Anything else SHALL be ignored and counted.
8. THE main process SHALL register the global shortcut `Ctrl+Alt+X`. WHEN pressed, it SHALL run a constant, non-interpolated script in the ghost and card renderers that dispatches the DOM event `whisphand:estop` on `window` (the renderers own the session and CSRF token); each renderer SHALL call the same handler as the dashboard button logic (REST `POST /api/estop`, then `control.estop` if the socket is open). The handler SHALL be idempotent.
9. THE shell SHALL block navigation (`will-navigate`, `will-redirect`), SHALL deny `window.open` and new windows (`setWindowOpenHandler` returns `deny`), SHALL deny every permission request and check (`setPermissionRequestHandler`, `setPermissionCheckHandler` → false), and SHALL allow only the origin `http://127.0.0.1:<port>` (loopback, configured port), for both windows.
10. THE shell SHALL NOT load remote content, SHALL load the pages and shared art only from the loopback origin (`/overlay/`, `/assets/`, plan X7), with no inline script or style in any page so a same-origin-only policy can be applied, and SHALL disable `webviewTag` and `enableRemoteModule`.
11. WHEN a window crashes or its renderer is unresponsive, THE shell SHALL hide it and attempt one reload; failing that it SHALL stay hidden. A card crash while `confirming` SHALL NOT approve anything; the dashboard modal remains available.
12. THE launcher (owned by `project-scaffold`) SHALL pass the overlay launch token to the shell via an environment variable; the shell SHALL clear that variable after reading.
13. THE shell SHALL hold no state other than window visibility, geometry and the one-time token flag. THE ghost and card SHALL share one Electron session partition (the default), so the HttpOnly session cookie is common to both.

### Requirement 16: No persistence of sensitive content in the browser

**User Story:** As the user, I want nothing I say or read stored by the UI, so that privacy matches the policy.

#### Acceptance Criteria

1. THE dashboard, ghost and card window SHALL NOT write transcripts, partials, typed commands, email text, previews, plans, activity messages, launch token or CSRF token to `localStorage`, `sessionStorage`, `IndexedDB`, cookies (other than the server-set session cookie), the Cache API, service workers, or the URL.
2. THE Zustand store SHALL NOT use the `persist` middleware for any slice that can contain such content. If any UI preference is persisted (for example "reduced fog"), it SHALL be limited to a non-sensitive allowlist: `ui.theme`, `ui.fogEnabled`, `ui.cameraPanelOpen`.
3. THE app SHALL NOT call `console.log/info/debug` with message payloads in production builds (only types, ids and status codes).
4. THE activity log SHALL live in memory only and SHALL be cleared on page unload.

### Requirement 17: Confirmation resolved from either surface

**User Story:** As the user, I want to approve from whichever window is in front, and the other to follow, so that nothing is left hanging.

#### Acceptance Criteria

1. WHEN `permission_request` is broadcast, BOTH the Dashboard (PermissionModal) and the Card window SHALL show the same pending request by `confirmation_id`.
2. WHEN either surface resolves it, THE other SHALL dismiss its UI on `confirmation_resolved` and SHALL NOT submit a second resolution.
3. IF a surface submits after the other has resolved, THEN THE call SHALL return 409 and the surface SHALL show the 409 notice (requirement 8.8).
4. THE Card window's Approve SHALL NOT be callable while the card's WebSocket is disconnected.
5. THE `overlay` role (ghost and card) SHALL be able to approve, reject, cancel a task and e-stop only: `POST /api/task/confirm`, `POST /api/task/{id}/cancel`, `POST /api/estop` and GET routes. It SHALL NOT be able to change settings or consent, send dismiss, wake, `ui_lock`, `ui_unlock` or subscribe (plan §8.1).

### Requirement 18: Error states

**User Story:** As the user, I want clear, specific messages for each failure, so that I know what to do next.

#### Acceptance Criteria

1. THE frontend SHALL implement the error behaviours of `design.md` "Error Handling" table for: WebSocket disconnect, session expired/401, 403, 423 e-stop, 503, `llm_unavailable`, camera error, microphone denied, speech unavailable (typed fallback), `consent_required`, browser `needs_login`/`crashed`, `busy`, and unknown message version.
2. EACH error state SHALL give a user-visible text message and an action or instruction, SHALL be announced via `aria-live`, and SHALL be shown only on the surface specified in the table.
3. WHEN `activity` has `level:"error"` or the plan has `error`, THE ActivityLog SHALL show the safe `message` and code; it SHALL NOT show raw exception text beyond what the backend sends.
4. WHEN `consent_required` is returned or appears as a task `error.code`, THE Dashboard SHALL open the matching consent prompt (the flag named in the `message` or `details`; if unknown, the Privacy panel) and SHALL NOT enable any flag automatically.

### Requirement 19: Activity and execution log

**User Story:** As the user, I want a readable log of what happened, so that I can audit WhispHand's actions.

#### Acceptance Criteria

1. THE `ActivityLog` SHALL render `activity` `{kind, level, message, data?}` events in arrival order with the envelope `ts`, `correlation_id` grouping, a `kind` label (`gesture|voice|fusion|intent|step|security|privacy|system|error`) and a `level` indicator with text.
2. THE log SHALL use a single event shape; it SHALL NOT parse other message types into log lines except locally generated notices tagged `kind:"system"` and marked local.
3. THE log SHALL show transcript text from `activity` while the page is open and SHALL NOT persist it (requirement 16).
4. THE log SHALL be bounded (gap G9), SHALL offer a "Clear" control, and SHALL support filtering by `kind` and `level` by keyboard and pointer.
5. THE log region SHALL be `role="log"` with `aria-live="polite"`.
6. THE log SHALL render `message` and any `data` values as plain text only.

### Requirement 20: Verifiable acceptance (AT-11, AT-23 and extras)

**User Story:** As the developer, I want automated tests for the presence machine, the windows and the UI contracts, so that the safety properties of the UI are proven.

#### Acceptance Criteria

1. THE pytest suite SHALL contain a table-driven test covering every (state, signal) pair of the transition table, including every explicit rejection, using fake timers (AT-11).
2. THE pytest suite SHALL include a Hypothesis state-machine test that applies arbitrary signal sequences and asserts that the controller never emits a state outside the eight-state set, that every emitted transition appears in the table, and that rejected signals leave state, hint and caption unchanged.
3. THE pytest suite SHALL test the timers with fake time: wake idle 8000 ms (7999 stays `listening`, 8000 → `idle`), success 2000 ms, error 4000 ms, and that a stale timer cannot fire after a state change.
4. THE pytest suite SHALL test the §7.10 signal derivation: each topic payload maps to exactly the signal of requirement 12.2, `fusion_emitted` is the only trigger for `thinking` from `listening`, and under `INPUT_PATH=direct` the router's `EVT_FUSION_HOLD emitted` and implicit `wake` give the same `whisp_state` sequence as the fusion path.
5. THE Vitest suite SHALL run in the pnpm workspace with jsdom and SHALL cover the plain-JS modules (`common.js`, `ghost.js`, `card.js`) and the Electron `main.js`/`preload.js` with fakes, in addition to the React dashboard tests (the scaffold configures the workspace).
6. THE Vitest suite SHALL include one ghost component test per Whisp state (`listening`, `thinking`, `executing`, `confirming`, `success`, `error`, `blocked`) and an `idle`/hidden test, asserting text label, hint, caption and the `setGhostVisible` calls made (AT-11).
7. THE Vitest suite SHALL assert `modeForState` over states × connected × sessionOk × hasPending: `card` is `interactive` if and only if state is `confirming` with a pending confirmation and connected and sessionOk; `ghost` is never anything other than `hidden` or `passive` (AT-11).
8. THE Electron shell SHALL be tested with fake `BrowserWindow`, `screen`, `ipcMain`, `globalShortcut` and `session` (AT-11, AT-23):
   1. window options of requirement 15.1 for both windows;
   2. in every presence state, the ghost never receives `setIgnoreMouseEvents(false)` or `setFocusable(true)`, `setIgnoreMouseEvents(true,{forward:true})` precedes every `showInactive`, and `show()`/`focus()` are never called on the ghost (click-through in every state);
   3. the card receives `setFocusable(true)`, `show()` and `focus()` only through an accepted `setCardVisible(true)` and only while the state is `confirming`; it is hidden in every other state;
   4. the ghost and card are two distinct windows;
   5. size: `GHOST_SIZE_PX` of 100, 119, 120, 140, 160, 161, 1000, `NaN`, `"abc"` and unset gives 120, 120, 120, 140, 160, 160, 160, 140, 140, 140 respectively;
   6. centring: with a fake `screen` of several displays (including negative origins and work areas smaller than the bounds because of a taskbar), the window is centred on the work area of the display containing the cursor, recomputed on every show (cursor moved between two shows gives two different positions), for both windows;
   7. appears only after wake: a scripted `whisp_state` sequence shows no ghost while `idle`, shows it on `listening`, hides it again on `idle`;
   8. preload exposes only `setGhostVisible`, `setCardVisible` and `getLaunchToken`; setters reject non-boolean arguments; wrong-window senders and foreign origins are ignored; the token is returned once;
   9. `Ctrl+Alt+X` is registered and dispatches the constant script; navigation, `window.open` and permissions are denied.
9. THE Vitest suite SHALL include: Approve unreachable by voice or typed command (requirement 8.6); a static test that `approved: true` appears in exactly the allowed handlers (PermissionModal and `card.js`); synthetic click ignored in both; consent dialog sends `ui_lock` before the buttons render and balanced `ui_unlock`; no `localStorage`/`sessionStorage` writes of transcript, email or token (spy on `Storage.prototype`) in dashboard, ghost and card; both surfaces close on `confirmation_resolved`; role-limited message sending; a scan proving `common.js`, `ghost.js` and `card.js` contain none of `/api/settings`, `/api/estop/reset`, `/api/browser/setup`, `dismiss`, `ui_lock`; unknown `v` handling; WS reconnect backoff with fake timers; the typed-command box limits (requirement 22).
10. THE plain-JS modules SHALL use JSDoc `@typedef`s that mirror plan §7.2 (`WhispStateMsg`, `ConfirmationPreview`, `PendingView`, `TaskPlan` subset, `ErrorInfo`). A snapshot test SHALL compare the field names of those typedefs with the field names of the same models in `frontend/src/types/index.ts`, and with a committed snapshot, so drift from the plan fails the build.
11. THE Vitest suite SHALL include automated accessibility checks (axe via `vitest-axe` or equivalent) on Dashboard, PermissionModal, ConsentDialog and the card page, a contrast check of the token pairs listed in `design.md`, and `prefers-reduced-motion` tests for dashboard, ghost and card.
12. THE spec SHALL include one manual demo checklist (`design.md` "Manual Demo Checklist", task 15.2) covering Demos B and C on the real desktop with the ghost and the card window.
13. UI work on Fri 20 and Sat 21 Nov SHALL run against a mock WebSocket/REST server (dashboard) and scripted fake sockets (ghost and card) built from plan §7.3-7.4 contracts only; live integration SHALL run on Mon 30 Nov (with P8 live tools and P6 gestures) and the end-to-end pass on Tue 1 Dec.
14. THE suite SHALL cover the UI sides of AT-05 (overlay role limits in the client), AT-06 (full preview, approve only through an explicit trusted click), AT-08 (cloud-speech dialog lock reuses ConsentDialog), AT-09 (e-stop button and hotkey) and AT-14 (consent dialog `ui_lock`).
15. THE Vitest suite SHALL assert that the store reads `modules`, `settings`, `consent`, `estop`, `browser` and `speech_mode` from a `system_status` message, that no other WebSocket type updates them, and that after a reconnect the replayed `system_status`, `task_update` and `permission_request` restore the UI without any REST call.

### Requirement 21: Card window

**User Story:** As the user, I want a separate confirmation card that appears only when approval is needed, so that I see the exact text before anything is created.

#### Acceptance Criteria

1. THE Card window SHALL be a second Electron window of 520×560 px loading `card.html` (plain HTML/CSS/JS), centred on the active monitor each time it is shown (requirement 15.4), shown only while the wire state is `confirming` and a pending confirmation exists, and hidden in every other state, on `confirmation_resolved`, on disconnect and on session loss.
2. THE Card window SHALL be interactive and focusable only while shown (requirement 15.5). It SHALL be hidden and non-focusable otherwise, so it never blocks the desktop.
3. THE card SHALL show the FULL preview from `permission_request`: `title`, every entry in `fields` (for `email_draft`: `to`, `subject`, the complete `body`, `in_reply_to{sender,subject}`), `identified_email{sender,subject}`, every string in `warnings` (above the body, with icon and text), the tool name, and a countdown to `expires_at`.
4. THE body SHALL be shown without truncation in a scrollable region with a visible scroll affordance. ALL preview text SHALL be rendered with `textContent` (never `innerHTML`, `insertAdjacentHTML` or Markdown/HTML rendering).
5. THE card SHALL offer Approve, Reject and Cancel task. Escape SHALL behave as Reject. Cancel task SHALL call `POST /api/task/{correlation_id}/cancel`.
6. THE Approve handler SHALL run only on a trusted activation (`event.isTrusted === true`), only after the preview has rendered, only while the socket is connected and `now < expires_at`, and SHALL be disabled while the request is in flight (single submit). The call SHALL be `POST /api/task/confirm` with `{confirmation_id, correlation_id, step_index, approved}`; Reject uses `approved:false`.
7. WHEN the response is `409`, THE card SHALL show the `reason` (`already_resolved | expired | cancelled | not_pending`) inside itself for 2000 ms and then close (ghost captions are fixed and never show it). WHEN `404`, it SHALL show "This request no longer exists" and close. WHEN `423`, it SHALL close (the ghost shows `blocked` through `whisp_state`).
8. WHEN `expires_at` passes, THE card SHALL disable Approve and show "Expired" until `confirmation_resolved` or the next `whisp_state` arrives.
9. THE card SHALL trap focus, use `role="alertdialog"` with an accessible name, and respect `prefers-reduced-motion`.
10. NO code path in the card SHALL approve other than its Approve handler. Voice, typed text, WebSocket messages and the global shortcut SHALL be unable to approve. Gesture clicks are suppressed by `ClickLock` (backend) while a confirmation is pending; the card SHALL NOT claim to suppress them.
11. THE card SHALL NOT persist preview content to any storage, cookie or URL, and SHALL obtain its session as defined in requirement 9.2.

### Requirement 22: Typed-command box (dashboard)

**User Story:** As the user, I want to type a command when speech is unavailable, so that I can still use WhispHand.

#### Acceptance Criteria

1. THE Dashboard `VoiceCard` SHALL include a typed-command box that calls `POST /api/task` `{text}` with the dashboard role and CSRF (plan §7.3). It SHALL NOT send `selected_email_id` (local mode, 422).
2. THE box SHALL trim the text and SHALL accept 1 to 500 characters; it SHALL disable submit and show a counter outside that range.
3. WHEN the response is `202`, THE box SHALL clear itself. WHEN `409` (`reason: "busy"`), it SHALL keep the text and show "Task in progress, input ignored". WHEN `422`, it SHALL show the safe `message`. WHEN `423`, it SHALL show the e-stop banner state. WHEN `503`, it SHALL show "Service unavailable".
4. THE box SHALL NOT retry mutations automatically and SHALL NOT persist the text. A typed "yes", "approve" or "confirm" SHALL have no effect on a pending confirmation (requirement 8.6).
5. WHEN the task ends with `consent_required`, THE Dashboard SHALL follow requirement 18.4.
6. THE typed path SHALL be `POST /api/task` only; the Dashboard SHALL NOT send a typed command as a `voice_event`.

