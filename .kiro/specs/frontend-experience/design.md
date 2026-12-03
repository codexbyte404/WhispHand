# Design Document

## Overview

Authoritative contract: `docs/architecture-plan.md` v2.1. This document restates only the needed subset and adds design-level choices, each tagged with a gap id (G#, see "Plan Gaps"). It covers the LOCAL runtime mode only (plan §2.4); the judge demo page belongs to `demo-mode` and reuses the shared assets defined here.

Three local interfaces (plan §4):

- **Dashboard** (React 18 + TypeScript + Vite + Tailwind + Zustand + Framer Motion, `frontend/`, route `/`, Chrome tab). Owns the microphone and mounts `voice-engine` hooks. Shows status cards, activity log, typed-command box, privacy and consent, Emergency Stop, PermissionModal.
- **Ghost** (plain HTML/CSS/JS, `overlay/renderer/ghost.{html,js,css}`). 140×140 px, click-through and non-focusable in every state, centred on the active monitor, hidden at `idle`.
- **Card window** (plain HTML/CSS/JS, `overlay/renderer/card.{html,js,css}`). 520×560 px, a separate Electron window, shown only in `confirming`, interactive only then.

`backend/core/presence.py` `PresenceController` is the single owner of Whisp state and the only emitter of `whisp_state` (plan §7.8 rule 7). The ghost renders `whisp_state` and nothing else. `security-permissions` no longer broadcasts it.

Phases: P5 (Fri 20 to Sun 22 Nov 2026, together with `voice-engine`; prerequisites P1, P2, P3 so that task events exist for presence) and the live integration part of P8/P9 (Mon 30 Nov dashboard/ghost/card live integration with `execution-layer`, Tue 1 Dec end to end; feature freeze at the end of Tue 1 Dec). Deadline Fri 4 Dec 2026 2:00 PM PT = Sat 5 Dec 2026 3:30 AM IST.

No implementation code is in this spec. State tables, component trees and short pseudocode are used for precision.

## Architecture

```mermaid
flowchart LR
  subgraph Backend[FastAPI process, local mode]
    BUS[event bus, plan 7.10 topics] --> PC[PresenceController]
    PC -->|whisp_state| HUB[ws_hub]
    VG[voice_gateway] -->|EVT_VOICE_CONTROL wake, wake_timeout, dismiss| BUS
    ROUTER[input_router: implicit wake and emitted under INPUT_PATH=direct] -->|EVT_VOICE_CONTROL wake, EVT_FUSION_HOLD emitted| BUS
    FUSION[Fusion, from P7] -->|EVT_FUSION_HOLD started, emitted| BUS
    ORCH[Orchestrator] -->|EVT_TASK_UPDATE, EVT_ACTIVITY| BUS
    ORCH -->|task_update, activity| HUB
    SEC[Security] -->|EVT_CONFIRMATION_REQUESTED/RESOLVED, EVT_ESTOP| BUS
    BUS -->|module, settings, consent, click lock, estop, browser changes: hub sends system_status, the full status body| HUB
    PC -->|EVT_TASK_CANCEL on dismiss in confirming| BUS
  end
  HUB <-->|/ws/events| DASH[Dashboard /]
  HUB <-->|/ws/events overlay role| GHOST[Ghost page]
  HUB <-->|/ws/events overlay role| CARD[Card page]
  HUB -->|/ws/camera binary| DASH
  DASH -->|REST + CSRF dashboard role| API["/api/*"]
  GHOST -->|REST + CSRF overlay role: estop| API
  CARD -->|REST + CSRF overlay role: confirm, cancel, estop| API
  GHOST -->|setGhostVisible, getLaunchToken| ELEC[Electron main.js]
  CARD -->|setCardVisible| ELEC
  GHOST <-->|BroadcastChannel whisphand-overlay: csrf_token, role, expires_at| CARD
  ELEC -->|Ctrl+Alt+X: DOM event whisphand:estop| GHOST
  ELEC -->|Ctrl+Alt+X: DOM event whisphand:estop| CARD
```

### Layers

| Layer | Files | Rule |
|---|---|---|
| Dashboard transport | `frontend/src/services/api.ts`, `hooks/useEventsSocket.ts`, `hooks/useSession.ts` | Only place in the dashboard that touches fetch/WebSocket. |
| Dashboard state | `stores/appStore.ts` (Zustand) | Single store, slices below. No persistence middleware for sensitive slices. |
| Dashboard pure logic | `lib/captions.ts` (display fallbacks only), `lib/format.ts` | No React, unit-tested. |
| Dashboard components | `components/*` | Read from store, call actions. No own network. |
| Dashboard route | `routes/Dashboard.tsx` | Composes components and mounts the voice hooks. |
| Plain-JS shared | `overlay/renderer/common.js` | Session bootstrap (ghost) and session adoption (card), REST client (allowed calls only), WebSocket client (envelope check, `hello`, backoff), `modeForState`, `renderPreview` (textContent only), JSDoc typedefs. No framework. |
| Plain-JS pages | `ghost.html/js/css`, `card.html/js/css` | Render only. Each page imports `common.js` as a classic script or ES module, no bundler. |
| Electron | `overlay/main.js`, `overlay/preload.js` | Window management only. No business logic, no session, no tokens beyond the one-time handoff. |
| Shared assets | `assets/ghost/*.svg`, `assets/ghost/ghost-states.css`, `assets/theme.css` | Used by ghost, card and the demo page; mirrored by the dashboard tokens. |

`lib/` is an added folder beyond plan §5; it holds only pure helpers (gap G10). `modeForState` lives in `common.js` (not in `frontend/`).

### Design Tokens

Defined once in `assets/theme.css`; mirrored with identical values in `frontend/src/styles/globals.css` and `tailwind.config.js`. A test compares the three.

| Token | Value | Use |
|---|---|---|
| `--bg-0` | `#07060d` | page background |
| `--bg-1` | `#0e0c1a` | panel background |
| `--bg-2` | `#171428` | raised surface, modal, card window |
| `--border` | `#2a2547` | borders, ≥3:1 vs `--bg-1` is NOT required for decorative borders; focus ring uses `--focus` |
| `--text-0` | `#ecebff` | primary text |
| `--text-1` | `#b4b0d6` | secondary text |
| `--accent` | `#5ff0e6` | spectral cyan, active/ready |
| `--accent-2` | `#a78bfa` | pale violet, info |
| `--warn` | `#ffb454` | amber, warnings |
| `--danger` | `#ff4d6d` | red, Emergency Stop, blocked, errors |
| `--ok` | `#6ee7a0` | success |
| `--focus` | `#ffffff` | 2 px focus ring plus 2 px offset |
| Font sans | `"Inter", system-ui, "Segoe UI", sans-serif` | body (local font or system, no CDN: no external requests) |
| Font display | `"Space Grotesk", "Segoe UI", sans-serif` | headings (self-hosted or fall back to system) |
| Font mono | `"JetBrains Mono", Consolas, monospace` | ids, logs |
| Scale | 12/14/16/20/28/40 px, line-height 1.5 body | |
| `--glow-accent` | `0 0 12px rgba(95,240,230,.35)` | active card |
| `--glow-danger` | `0 0 14px rgba(255,77,109,.45)` | e-stop |
| `--fog` | radial gradients of `--accent-2` at 6-10 % alpha over `--bg-0`, slow drift 40 s | background layer, `pointer-events:none` |
| Radius / spacing | 12 px radius, 4 px spacing unit | |
| Motion | `--dur-fast 120ms`, `--dur-med 240ms`, `--dur-slow 600ms`, ease `cubic-bezier(.2,.8,.2,1)` | |

Contrast pairs asserted by test (computed ratio, AA): `--text-0`/`--bg-0`, `--text-0`/`--bg-1`, `--text-0`/`--bg-2`, `--text-1`/`--bg-1`, `--accent`/`--bg-1`, `--warn`/`--bg-1`, `--danger`/`--bg-1`, `--ok`/`--bg-1`, text on `--danger` button (`#0e0c1a` on `--danger`), `--focus`/`--bg-1`. Values are proposals; the test is authoritative and values are adjusted until each pair passes (≥ 4.5:1 text, ≥ 3:1 UI). The plain-JS pages read the tokens from `assets/theme.css` only, so the same test covers them.

Motion rules:

1. Looping motion only on: fog drift (dashboard), ghost idle float, listening pulse, thinking shimmer. All are `@media (prefers-reduced-motion: no-preference)` only.
2. With reduced motion: no loops, no parallax, no scale/translate transitions; opacity cross-fade ≤120 ms or instant. State is always also text.
3. No flashing above 3 Hz. Pulse period ≥ 1.2 s.
4. Ghost art: an SVG per state in `assets/ghost/*.svg` with state-specific classes in `ghost-states.css`; a static version is the cut-line baseline. The ghost layout scales with a CSS variable `--ghost-size` read from the window inner width at load (120 to 160 px).

Spooky guardrails: fog, glow, ghost motif only. Never obscure data.

## Components and Interfaces

### Dashboard layout

```
Dashboard
├─ Header: logo, ArmedIndicator, ConnectionBadge, SessionBadge, WhispBadge(static), DismissWhispButton
├─ EstopBanner (when engaged)          (red, persistent)
├─ BrowserSetupBanner
├─ Grid
│   ├─ GestureCard   ├─ VoiceCard (typed-command box, PTT)   ├─ OrchestratorCard   ├─ SecurityCard
│   ├─ ControlsPanel (camera, mic, wake word, arming)
│   ├─ CameraPanel (optional, cut-line)
│   ├─ PrivacySettings ──► ConsentDialog
│   └─ ActivityLog
├─ PermissionModal (portal)
└─ EmergencyStopButton (fixed, outside the grid, z-index above modal backdrop)
```

### Ghost page layout (`ghost.html`, 140×140 px)

```
ghost (transparent body, no pointer handlers, no focusable elements)
├─ <img>/inline art from assets/ghost/<state>.svg   (state class from ghost-states.css)
├─ caption  (fixed string, ≤2 lines, 12 px)
└─ hint     (fixed string, optional, 11 px)
```
No buttons, no inputs, no `tabindex`, no preview text, and no element with `pointer-events` other than `none`.

### Card page layout (`card.html`, 520×560 px)

```
card (role="alertdialog", aria-labelledby=title)
├─ header: state label "Needs your OK", countdown to expires_at
├─ title, tool name
├─ warnings (icon + text), identified_email {sender, subject}
├─ fields: to, subject, in_reply_to, FULL body (scrollable <pre>-like block, textContent)
└─ actions: Reject (initial focus) | Approve | Cancel task
```
Initial focus is on Reject (the safe direction) so that an accidental Enter never approves. Escape = Reject. The same initial-focus rule applies to the dashboard PermissionModal.

### Component ownership

| Component / file | Owner of logic | Inputs (store / props) | Outputs |
|---|---|---|---|
| `routes/Dashboard.tsx` | frontend | session, connection | composes cards, mounts voice hooks |
| `StatusCard.tsx` | frontend | `title`, `ModuleStatus`, children | none (presentational) |
| `GestureCard.tsx` | frontend | `modules.gesture`, `cursor`, `settings.gesture_control_armed` | arming toggle via `api.postSettings` |
| `VoiceCard.tsx` | frontend (UI and typed box); hooks from `voice-engine` | `voice` slice, `modules.voice`, settings | typed command via `api.postTask`, PTT, mic toggle |
| `OrchestratorCard.tsx` | frontend | `task.plan` | none |
| `SecurityCard.tsx` | frontend | `session`, `estop`, `consent`, `modules.security`, `confirmation` | none |
| `CameraPanel.tsx` (cut-line) | frontend | `/ws/camera` frames, `settings.camera_enabled` | `control.subscribe` topic `"camera"` |
| `ActivityLog.tsx` | frontend | `activity` ring | filter state (local), Clear |
| `PermissionModal.tsx` | frontend | `confirmation.pending`, connection | `api.confirm(approved)` via trusted click |
| `ConsentDialog.tsx` | frontend (frame); cloud-speech content per `voice-engine` | `flag`, text | `api.postConsent`, `control.ui_lock/ui_unlock` |
| `PrivacySettings.tsx` | frontend | `consent`, `settings` | opens ConsentDialog |
| `EmergencyStopButton.tsx` | frontend | `estop`, connection | `api.estop`, `control.estop` |
| `BrowserSetupBanner.tsx` | frontend | `browser` | `api.browserSetup`, refetch status |
| `useSession.ts` | frontend | URL fragment | session slice |
| `useEventsSocket.ts` | frontend | session | all store slices, `control` sends |
| `useVoice.ts`, `useWakeWord.ts`, `useSpeechAvailability.ts`, `dev/VoiceHarness.tsx` | **voice-engine** | mic settings | `voice_event`, `voice_status`, `control.wake/dismiss/cancel_task` |
| `stores/appStore.ts`, `services/api.ts`, `types/index.ts` | frontend / scaffold sync | all | slices, REST per plan §7.3, mirrors of plan §7.2 |
| `overlay/renderer/common.js` | frontend | server messages | allowed REST calls, `modeForState`, `renderPreview` |
| `overlay/renderer/ghost.{html,js,css}` | frontend (render only) | `whisp_state`, connection | `setGhostVisible` |
| `overlay/renderer/card.{html,js,css}` | frontend | `permission_request`, `confirmation_resolved`, `whisp_state` | `setCardVisible`, `POST /api/task/confirm`, `POST /api/task/{id}/cancel` |
| `overlay/main.js`, `overlay/preload.js` | frontend (Electron shell) | IPC | window changes, hotkey |
| `assets/ghost/*`, `assets/theme.css` | frontend | none | styling shared with `demo-mode` |
| `backend/core/presence.py` | frontend spec | bus signals | `whisp_state` |

`ControlsPanel` is a dashboard grouping component (not listed in plan §5, gap G10).

### Zustand store slices (dashboard)

| Slice | Contents | Source | Persisted |
|---|---|---|---|
| `session` | `{role, csrf, expiresAt, status: "none"|"starting"|"ready"|"expired"|"failed"}` | `POST /api/session` | no |
| `connection` | `{ws: "connecting"|"open"|"closed", attempt, lastError, camera: "off"|"on"}` | socket hook | no |
| `modules` | `ModuleStatus` per gesture, voice, fusion, orchestrator, security, execution, llm | `system_status` (full `GET /api/status` body), `GET /api/status` | no |
| `settings` | `{camera_enabled, mic_enabled, gesture_control_armed, wake_word_enabled}` and `speech_mode` | `system_status`, `GET /api/status` (plan §7.4, X5) | no |
| `consent` | `ConsentState` (four flags) | `system_status`, `GET /api/status` | no |
| `estop` | `{engaged, since, source}` | `system_status`, `GET /api/status` | no |
| `browser` | `BrowserStatus` | `system_status`, `GET /api/status`; `GET /api/browser/status` only for Check again and fallback | no |
| `task` | `{plan: TaskPlan|null}` | `task_update` | no |
| `confirmation` | `{pending: PendingView|null, lastOutcome}` where `PendingView = {confirmation_id, correlation_id, step_index, tool, preview, expires_at}` | `permission_request`, `confirmation_resolved` | no |
| `activity` | bounded ring of `{id, ts, correlation_id, kind, level, message, data?, local?}` | `activity` | no |
| `whisp` | `{state, hint?, caption?, since}` | `whisp_state` | no |
| `voice` | `{state, speech_mode, partial?}` | voice hooks | no |
| `cursor` | `{x,y,state,armed,locked,fps}` | `cursor_state` | no |
| `notices` | transient toasts | local | no |
| `ui` | `{theme, fogEnabled, cameraPanelOpen}` | local | yes (allowlist only) |

`PendingView.correlation_id` comes from the `permission_request` envelope (plan §7.4 puts it in the envelope). The ghost and card keep the same data in plain module variables (memory only).

### Role limits (client side)

| Capability | dashboard | ghost / card (`overlay` role) |
|---|---|---|
| `GET` status/settings/browser/task (readable by any role, plan §7.3) | yes | yes (`GET /api/status`, `GET /api/task/{id}` only are used) |
| `POST /api/task` (typed command) | yes | not present |
| `POST /api/settings`, `/api/settings/consent` | yes | not present |
| `POST /api/estop` | yes | yes |
| `POST /api/estop/reset` | yes | not present |
| `POST /api/task/confirm` | yes | yes (card only calls it) |
| `POST /api/task/{id}/cancel` | yes | yes (card only calls it) |
| `POST /api/browser/setup` | yes | not present |
| WS `voice_event`, `voice_status` | yes (voice hooks) | never |
| WS `control` wake, dismiss, ui_lock, ui_unlock, subscribe | yes | never |
| WS `control` cancel_task, estop | yes | yes |
| `/ws/camera`, topics `cursor_state` / `camera` | yes | never |

Server enforcement is `security-permissions` (plan §8.1); the client limits are defence in depth and are asserted by tests.

### REST calls used (plan §7.3 only)

Dashboard: `POST /api/session`, `DELETE /api/session`, `GET /api/status`, `POST /api/task`, `POST /api/task/confirm`, `GET /api/task/{correlation_id}`, `POST /api/task/{correlation_id}/cancel`, `POST /api/estop`, `POST /api/estop/reset`, `GET /api/settings` (any role; the store normally gets settings from `system_status`), `POST /api/settings` (dashboard), `POST /api/settings/consent`, `GET /api/browser/status` and `POST /api/browser/setup` (handlers owned by `execution-layer`; the BrowserSetupBanner calls only these two). Ghost and card (`common.js`): `POST /api/session` (ghost), `GET /api/status`, `GET /api/task/{correlation_id}`, `POST /api/task/confirm` and `POST /api/task/{correlation_id}/cancel` (card), `POST /api/estop`. `GET /healthz` is not used. No other endpoint exists or is called.

### WebSocket messages used (plan §7.4, verbatim subset)

Envelope: `{ "v": 1, "type": str, "id": uuid, "ts": float, "correlation_id": str|null, "payload": object }`.

| Type | Direction | Payload | Frontend use |
|---|---|---|---|
| `hello` | C→S | `{csrf_token, role}` within 3 s, else close 4401 | all three |
| `voice_event` | C→S dashboard, S→C echo | `VoiceEvent` | voice hooks, VoiceCard partial |
| `voice_status` | C→S dashboard | `{state, speech_mode, reason?}` | voice hooks |
| `control` | C→S | `{action: "wake"|"dismiss"|"cancel_task"|"estop"|"ui_lock"|"ui_unlock"|"subscribe", reason?, topics?}`; `subscribe.topics` values `"cursor_state"`, `"camera"`; `ui_lock` reason `"consent_dialog"` | role-limited (table above) |
| `gesture_event` | S→C | `GestureEvent` | GestureCard last event |
| `cursor_state` | S→C subscribed | `{x,y,state,armed,locked,fps}` ≤15 Hz | GestureCard |
| `task_update` | S→C | `{plan: TaskPlan}` | OrchestratorCard (presence is backend) |
| `permission_request` | S→C | `{confirmation_id, step_index, tool, preview, expires_at}` | dashboard modal, card |
| `confirmation_resolved` | S→C | `{confirmation_id, outcome}` | dashboard modal, card |
| `activity` | S→C | `{kind, level, message, data?}` | ActivityLog |
| `whisp_state` | S→C | `{state, hint?, caption?, since}` | ghost, card (mode), dashboard badge |
| `system_status` | S→C | the full `GET /api/status` body (`version`, `modules`, `settings`, `estop`, `browser`, `consent`, `speech_mode`); re-sent on any module, setting, consent, click lock, e-stop or browser change (plan §7.4, X5). There are no separate WebSocket types for those. | cards, controls, privacy, e-stop banner, browser banner |
| `error` | S→C | `{code, message}` | error handler |
| `ping`/`pong` | both | `{}` | keepalive |

### Session bootstrap

```mermaid
sequenceDiagram
  participant L as Launcher
  participant D as Dashboard (Chrome)
  participant E as Electron main
  participant G as Ghost renderer
  participant C as Card renderer
  participant S as Backend
  L->>D: open http://127.0.0.1:port/#launch token (dashboard)
  L->>E: start with env launch token (overlay) and GHOST_SIZE_PX
  D->>D: read fragment, history.replaceState (remove)
  D->>S: POST /api/session {launch_token}
  S-->>D: Set-Cookie (HttpOnly, SameSite=Strict) + {csrf_token, role, expires_at}
  D->>S: WS /ws/events upgrade (cookie, Origin, Host)
  D->>S: hello {csrf_token, role} (<= 3 s)
  S-->>D: replay (X16): system_status, latest task_update, pending permission_request; then whisp_state (presence re-emit)
  E->>G: load /overlay/ghost.html (loopback only)
  E->>C: load /overlay/card.html (hidden)
  G->>E: window.whisphand.getLaunchToken() (one-time, ghost only)
  G->>S: POST /api/session {launch_token}
  S-->>G: cookie (shared partition) + {csrf_token, role=overlay, expires_at}
  G->>S: WS hello {csrf_token, role:"overlay"}
  S-->>G: replay (X16), then whisp_state
  C->>G: BroadcastChannel whisphand-overlay: request session
  G-->>C: {csrf_token, role, expires_at} (never the launch token)
  C->>S: WS hello {csrf_token, role:"overlay"}
  S-->>C: replay (X16): pending permission_request with original expires_at, then whisp_state
```

Reconnect: backoff 1, 2, 4, 8, 10 s (cap) plus 0-250 ms jitter. After reconnect: `hello`, re-send `subscribe` (dashboard) and, if a consent dialog is open, `ui_lock`. The hub then replays `system_status`, the latest `task_update` of the active or most recent task and any pending `permission_request` with its original `expires_at` (plan §7.4, X16), and the controller re-emits `whisp_state` on hello complete (requirement 12.22). The clients rely on that replay. Fallback only: if the replay does not arrive after `hello`, the dashboard refetches `GET /api/status` and `GET /api/task/{id}` for the current task; ghost and card refetch `GET /api/status` and `GET /api/task/{id}`.

The launch token is single use and 60 s long, so a session cannot be restarted after the first exchange. Local sessions last 12 h (2 h idle); there is no refresh endpoint, and expiry shows the blocking screen (dashboard) or hides the windows.

### Confirmation from either surface

```mermaid
sequenceDiagram
  participant SEC as Security (ConfirmationRegistry)
  participant HUB as ws_hub
  participant D as Dashboard PermissionModal
  participant C as Card window
  participant G as Ghost
  participant PC as PresenceController
  SEC->>HUB: permission_request {confirmation_id, step_index, tool, preview, expires_at}
  SEC->>PC: EVT_CONFIRMATION_REQUESTED
  HUB-->>D: open modal (full preview)
  HUB-->>C: pending stored, preview rendered (window still hidden)
  PC->>HUB: whisp_state confirming
  HUB-->>C: whisp_state confirming, modeForState -> card interactive
  C->>C: setCardVisible(true) (centre on active monitor, focus Reject)
  HUB-->>G: whisp_state confirming, ghost stays passive (click-through)
  Note over C,D: user clicks Approve in either surface (trusted click)
  C->>SEC: POST /api/task/confirm {confirmation_id, correlation_id, step_index, approved}
  SEC->>HUB: confirmation_resolved {confirmation_id, outcome}
  HUB-->>D: close modal, notice
  HUB-->>C: close card, setCardVisible(false)
  PC->>HUB: whisp_state executing (approved) or idle (rejected, expired, cancelled)
```

If both surfaces submit, the registry returns 409 `already_resolved` to the second; the second shows the notice (requirement 8.8, 21.7).

### Approve guard (pseudocode, dashboard and card)

```
onApproveClick(ev):
  if not ev.isTrusted: return
  if connection != open or now >= pending.expires_at or inFlight: return
  inFlight = true
  confirm({confirmation_id, correlation_id, step_index, approved: true})
```

`approved: true` appears only in this handler of `PermissionModal` and its twin in `card.js`. A source-scan test asserts that.

### Electron shell (`overlay/main.js`, plain JavaScript)

Window options (asserted by test with a fake `BrowserWindow`):

```
size = clampGhostSize(process.env.GHOST_SIZE_PX)      # integer 120..160, default 140 (NaN, unset, "abc" -> 140)
ghost = new BrowserWindow({ width: size, height: size, show: false,
  frame: false, transparent: true, alwaysOnTop: true, skipTaskbar: true,
  focusable: false, hasShadow: false, resizable: false,
  webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true,
                    webviewTag: false, preload } })
card  = new BrowserWindow({ width: 520, height: 560, show: false,
  frame: false, alwaysOnTop: true, skipTaskbar: true,
  focusable: false, hasShadow: false, resizable: false, backgroundColor: <--bg-2>,
  webPreferences: <same> })
ghost.setAlwaysOnTop(true, 'floating'); card.setAlwaysOnTop(true, 'screen-saver')   # card above ghost (gap G4)
ghost.setIgnoreMouseEvents(true, {forward: true})                                    # at creation
```

Placement (pure, tested with a fake `screen`):

```
centerOnActiveDisplay(screen, w, h):
  d  = screen.getDisplayNearestPoint(screen.getCursorScreenPoint())
  wa = d.workArea
  return { x: wa.x + round((wa.width - w) / 2), y: wa.y + round((wa.height - h) / 2) }
```

Visibility handlers (the only way a window changes; IPC from the preload, arguments validated):

```
setGhostVisible(v):                  # accepted only from the ghost window
  if v and not ghostShown:
      ghost.setIgnoreMouseEvents(true, {forward: true})
      ghost.setBounds({...centerOnActiveDisplay(screen, size, size), width: size, height: size})   # recomputed every show
      ghost.showInactive(); ghostShown = true
  if not v and ghostShown: ghost.hide(); ghostShown = false
  # never: setIgnoreMouseEvents(false), setFocusable(true), show(), focus()

setCardVisible(v):                   # accepted only from the card window
  if v and not cardShown:
      card.setBounds({...centerOnActiveDisplay(screen, 520, 560), width: 520, height: 560})
      card.setFocusable(true); card.show(); card.focus(); cardShown = true
  if not v and cardShown: card.hide(); card.setFocusable(false); cardShown = false
```

IPC validation:

```
on('whisphand:set-ghost-visible', (event, v)):
  if typeof v != 'boolean': ignore+count
  if event.sender != ghost.webContents: ignore+count
  f = event.senderFrame; if origin(f.url) != 'http://127.0.0.1:<port>' or path(f.url) != '/overlay/ghost.html': ignore+count
  setGhostVisible(v)
(setCardVisible and getLaunchToken follow the same pattern with card.html / ghost.html)
```

Security hardening (both windows): `will-navigate`/`will-redirect` → `preventDefault` unless the URL origin equals `http://127.0.0.1:<port>`; `setWindowOpenHandler(() => ({action:'deny'}))`; `session.setPermissionRequestHandler((_,__,cb) => cb(false))`; `setPermissionCheckHandler(() => false)`; only the loopback origin loads; pages and shared art are served from `/overlay/` and `/assets/` by the backend (plan X7), load only same-origin resources, and contain no inline script or style, so a same-origin-only policy (as in plan X8 for demo mode) can be applied by `project-scaffold`/`security-permissions` without changing these pages.

Preload bridge (the complete surface):

```
contextBridge.exposeInMainWorld('whisphand', {
  setGhostVisible(bool)   # ipcRenderer.send, ghost window
  setCardVisible(bool)    # ipcRenderer.send, card window
  getLaunchToken()        # ipcRenderer.invoke -> token once, then null (ghost window)
})
```

Global shortcut: `globalShortcut.register('Control+Alt+X', () => for w in [ghost, card]: w.webContents.executeJavaScript("window.dispatchEvent(new Event('whisphand:estop'))"))`. The script is a constant, so no injection surface. Each renderer's listener calls the idempotent estop action (REST with CSRF, then `control.estop` if the socket is open). If registration fails (key taken), the shell logs the failure with no content (gap G13); the dashboard button remains.

### Window mode function (`common.js`, pure)

```
modeForState(state, connected, sessionOk, hasPending) -> { ghost: 'hidden'|'passive', card: 'hidden'|'interactive' }
  if not connected or not sessionOk: return { ghost: 'hidden', card: 'hidden' }
  ghost = (state == 'idle') ? 'hidden' : 'passive'
  card  = (state == 'confirming' and hasPending) ? 'interactive' : 'hidden'
  return { ghost, card }
```

`blocked` timing: the ghost renderer shows `passive` on entry and requests `setGhostVisible(false)` after 3000 ms (presentation timer, cancelled on any `whisp_state` change). If `confirming` arrives before the `permission_request` (ordering race), the card stays `hidden` until the card data exists, then becomes `interactive`. The card renders its preview before calling `setCardVisible(true)`, so the window never shows empty.

### BrowserStatus detail messages (fixed strings)

| `BrowserStatus.detail` | Banner message |
|---|---|
| `profile_in_use` | "The WhispHand Chrome profile is already open. Close the other WhispHand Chrome window." |
| `chrome_not_found` | "Google Chrome was not found. Install Chrome, then check again." |
| `login_expired` | "Gmail sign-in expired. Sign in again in the WhispHand Chrome window." |
| `crash_restart_failed` | "The Gmail window crashed and could not restart. Use Set up Gmail window." |
| `setup_running` | "Setup is running. Sign in in the WhispHand Chrome window, then close it." |
| `None` | the message of the `state` alone |

### Typed-command box

```
submit(text):
  t = trim(text); if len(t) < 1 or len(t) > 500: disable submit, show counter
  r = POST /api/task {text: t}           # dashboard role, CSRF, no selected_email_id
  202 -> clear box (correlation_id may be null; the id arrives in task_update)
  409 conflict (reason "busy") -> keep text, notice "Task in progress, input ignored"
  422 -> safe message; 423 -> e-stop banner; 503 -> "Service unavailable"; no auto retry
```

### Presence: signals (plan §7.10 mapping)

| Signal | Topic and payload | Meaning |
|---|---|---|
| `wake` | `EVT_VOICE_CONTROL` `{signal:"wake"}` (a typed command publishes `wake` first, implicit wake, published only by `input_router`, local mode) | wake session opened or extended |
| `wake_timeout` | `EVT_VOICE_CONTROL` `{signal:"wake_timeout"}` | wake session ended by idle (`WAKE_IDLE_MS` 8000) |
| `dismiss` | `EVT_VOICE_CONTROL` `{signal:"dismiss"}` (from dashboard `control.dismiss`) | user dismissed |
| `fusion_hold_started` | `EVT_FUSION_HOLD` `{state:"started"}` | deictic hold begins |
| `fusion_emitted` | `EVT_FUSION_HOLD` `{state:"emitted"}` | a `MultimodalInput` was emitted: the only trigger for "command accepted → thinking" |
| `plan_started` | `EVT_TASK_UPDATE`, `plan.status == "planning"` | task created |
| `plan_executing` | `EVT_TASK_UPDATE`, `plan.status == "executing"` | plan ready |
| `task_completed` | `EVT_TASK_UPDATE`, `plan.status == "completed"` | terminal |
| `task_failed(code)` | `EVT_TASK_UPDATE`, `plan.status == "failed"`, `code = plan.error.code` | terminal |
| `task_cancelled` | `EVT_TASK_UPDATE`, `plan.status == "cancelled"` | terminal |
| `busy` | `EVT_ACTIVITY` with `data.code == "busy"` | dropped input |
| `permission_request(confirmation_id)` | `EVT_CONFIRMATION_REQUESTED` | confirmation pending |
| `confirmation_resolved(confirmation_id, outcome)` | `EVT_CONFIRMATION_RESOLVED` | outcome |
| `estop` / `estop_reset` | `EVT_ESTOP` `{engaged: true / false}` | e-stop engaged / reset |
| `cancel_task` (out) | presence publishes `EVT_TASK_CANCEL {task_id: None, all: false, reason: "cancel", session_id: None}` (plan §7.10 lists presence as producer for this case only) | dismiss during confirming |

`plan.status == "confirming"` yields no signal; `permission_request` drives the state. Internal flags: `wake_open` (bool), `hidden_task` (bool), `pending_confirmation_id`.

Input path (plan §7.10): under `INPUT_PATH=direct` (until P7) the `input_router` publishes the implicit `wake` for typed input and `EVT_FUSION_HOLD {state:"emitted"}` right after `EVT_MULTIMODAL_INPUT`; from P7 Fusion publishes `started`/`emitted`. Presence consumes the same signals either way, so state behaviour is identical before and after P7. Owner key (plan X17): in local mode every bus payload and every `whisp_state` send uses `session_id = None`, and presence publishes `EVT_TASK_CANCEL` with `session_id: None`; the controller ignores (counter log) any payload carrying a session id.

### Presence: state diagram

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> listening: wake
    idle --> thinking: fusion_emitted (wake_open)
    idle --> confirming: permission_request (hidden_task)
    listening --> listening: wake (restart 8000 ms) / fusion_hold_started (hint "point at it")
    listening --> thinking: fusion_emitted / plan_started
    listening --> idle: wake_timeout 8000 ms / dismiss
    thinking --> executing: plan_executing
    thinking --> confirming: permission_request
    thinking --> success: task_completed
    thinking --> error: task_failed(code)
    thinking --> idle: task_cancelled / dismiss (hidden_task)
    executing --> confirming: permission_request
    executing --> success: task_completed
    executing --> error: task_failed(code)
    executing --> idle: task_cancelled / dismiss (hidden_task)
    confirming --> executing: resolved approved
    confirming --> idle: resolved rejected / expired / cancelled
    confirming --> confirming: dismiss (publish EVT_TASK_CANCEL, wait for resolved)
    success --> idle: timer 2000 ms / dismiss
    success --> listening: wake
    success --> thinking: fusion_emitted (wake_open)
    error --> idle: timer 4000 ms / dismiss
    error --> listening: wake
    error --> thinking: fusion_emitted (wake_open)
    idle --> blocked: estop
    listening --> blocked: estop
    thinking --> blocked: estop
    executing --> blocked: estop
    confirming --> blocked: estop
    success --> blocked: estop
    error --> blocked: estop
    blocked --> idle: estop_reset
```

### Presence: transition table

Legend: `→S` transition to state S; `·` valid no-op (accepted, no wire change); `✗` REJECTED (state, hint, caption, timers unchanged; counter log only). Effects are listed beneath. Rows are signals, columns are current states.

| Signal \ State | idle | listening | thinking | executing | confirming | success | error | blocked |
|---|---|---|---|---|---|---|---|---|
| `wake` | →listening (wake_open=1, start 8000 ms) | · restart 8000 ms | ✗ | ✗ | ✗ | →listening (cancel timer, wake_open=1, start 8000 ms) | →listening (cancel timer, wake_open=1, start 8000 ms) | ✗ |
| `wake_timeout` | · clear wake_open | →idle (clear wake_open) | · clear wake_open | · clear wake_open | · clear wake_open | · clear wake_open | · clear wake_open | ✗ |
| `fusion_hold_started` | ✗ | · set hint "point at it" | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |
| `fusion_emitted` | wake_open ? →thinking : ✗ | →thinking (clear hint) | ✗ | ✗ | ✗ | wake_open ? →thinking : ✗ | wake_open ? →thinking : ✗ | ✗ |
| `plan_started` | ✗ | →thinking | · | ✗ | ✗ | ✗ | ✗ | ✗ |
| `plan_executing` | ✗ | ✗ | →executing | · | ✗ | ✗ | ✗ | ✗ |
| `permission_request(id)` | hidden_task ? →confirming : ✗ | ✗ | →confirming | →confirming | ✗ (duplicate) | ✗ | ✗ | ✗ |
| `confirmation_resolved(id, approved)` | ✗ | ✗ | ✗ | ✗ | id matches ? →executing : ✗ | ✗ | ✗ | ✗ |
| `confirmation_resolved(id, rejected/expired/cancelled)` | ✗ | ✗ | ✗ | ✗ | id matches ? →idle : ✗ | ✗ | ✗ | ✗ |
| `task_completed` | hidden_task ? · clear hidden_task : ✗ | ✗ | →success (2000 ms timer) | →success (2000 ms timer) | ✗ | ✗ | ✗ | ✗ |
| `task_failed(code)` code ∉ {approval_rejected, approval_expired, cancelled, estop} | hidden_task ? · clear : ✗ | ✗ | →error (4000 ms timer) | →error (4000 ms timer) | ✗ | ✗ | ✗ | ✗ |
| `task_failed(code)` code ∈ excluded set | · (clear hidden_task) | · | · | · | · | · | · | · |
| `task_cancelled` | hidden_task ? · clear : ✗ | ✗ | →idle | →idle | ✗ (resolved arrives first) | ✗ | ✗ | ✗ |
| `busy` | · (no wire change) | ✗ | · hint "busy" | · hint "busy" | · hint "busy" | · hint "busy" | · hint "busy" | ✗ |
| `dismiss` | · clear wake_open | →idle (clear wake_open) | →idle (hidden_task=1 if plan active) | →idle (hidden_task=1) | · publish `EVT_TASK_CANCEL`; wait for resolved(cancelled) → idle | →idle (cancel timer) | →idle (cancel timer) | ✗ |
| `timer_success` (2000 ms) | ✗ stale | ✗ stale | ✗ stale | ✗ stale | ✗ stale | →idle | ✗ stale | ✗ stale |
| `timer_error` (4000 ms) | ✗ stale | ✗ stale | ✗ stale | ✗ stale | ✗ stale | ✗ stale | →idle | ✗ stale |
| `estop` | →blocked | →blocked | →blocked | →blocked | →blocked | →blocked | →blocked | · |
| `estop_reset` | · | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | →idle |

Notes:

- `hidden_task` is set when the user dismissed while a task was active (executing or thinking). Updates for that task never change the wire state, except `permission_request` (confirming is always shown) and `estop`.
- A task that completes while `hidden_task` is set clears the flag and stays `idle`; the dashboard shows the result (OrchestratorCard, activity).
- The e-stop path clears `wake_open`, `hidden_task`, `pending_confirmation_id` and all timers.
- `estop` in `idle` moves to `blocked`, so the ghost shows the red badge for 3 s (an appearance without "Hey Whisp", gap G7). The other appearance without a wake is `permission_request` with `hidden_task`.
- `plan_started` in `idle` is rejected: a task only starts through wake or typed input (implicit wake), so `fusion_emitted` precedes it. The `plan_started` entry in `listening` covers a missed `fusion_emitted`.
- `confirmation_resolved` ids must match `pending_confirmation_id`; a mismatch is rejected (stale or duplicate broadcast).
- `busy` arrives after Fusion has emitted a dropped input; `fusion_emitted` itself is rejected in `thinking`, `executing` and `confirming` and does not affect state.
- Rejected signals never emit `whisp_state`.

Explicit invalid transitions (must be rejected; each has a test):

1. `wake` in `thinking`, `executing`, `confirming`, `blocked`.
2. `fusion_emitted` in `confirming`, `executing`, `thinking`, `blocked`; `fusion_emitted` in `idle` without `wake_open`.
3. `plan_executing` in `idle`, `listening`, `confirming`, `success`, `error`, `blocked`.
4. `permission_request` in `listening`, `success`, `error`, `blocked`, `confirming` (duplicate), and in `idle` without `hidden_task`.
5. `confirmation_resolved` in any state other than `confirming`, and in `confirming` with a non-matching id.
6. `task_completed`/`task_failed`/`task_cancelled` in `listening`, `confirming`, `success`, `error`, `blocked`.
7. Any timer firing in a state that did not schedule it.
8. Every signal except `estop` and `estop_reset` in `blocked`; `estop_reset` anywhere except `blocked` is a no-op or rejected as tabulated.
9. Direct `idle → success`, `idle → error`, `listening → executing`, `listening → confirming`, `confirming → success`, `confirming → error`.

### Caption and Hint Rules

| State | Caption (fixed) | Hint (fixed, optional) |
|---|---|---|
| idle | none (ghost hidden) | none |
| listening | "Listening…" | "point at it" while a deictic hold is active |
| thinking | "Thinking…" | "busy" if input was dropped |
| executing | "Working on it…" | "busy" if input was dropped |
| confirming | "Needs your OK" | "busy" if input was dropped |
| success | "Done" | none |
| error | per code (table below) | none |
| blocked | "Stopped" | none |

Error caption by code (plan §7.7 codes; anything else: "Something went wrong"):

| Code | Caption |
|---|---|
| `ambiguous_target` | "Point again" |
| `stale_target` | "Point again" |
| `target_resolution_failed`, `unsupported_target`, `coordinate_mapping_unavailable` | "Couldn't find that" |
| `login_required` | "Sign in to Gmail" |
| `browser_unavailable`, `email_inaccessible` | "Couldn't reach the page" |
| `missing_information` | "Missing details" |
| `consent_required` | "Permission needed" |
| `llm_unavailable`, `llm_invalid_output`, `plan_invalid`, `calls_exhausted` | "Can't plan that now" |
| `busy` | "Busy" |
| `tool_exception` | "Something went wrong" |
| `denied_*`, `approval_required` | "Not allowed" |

Rules: captions and hints are constants; no interpolation of any runtime string. Email text appears only in the card window and PermissionModal. The Dashboard may show a richer message from `TaskPlan.error.message` (backend-provided safe text) but the ghost may not.

Message `since` is the transition time.

## Data Models

TypeScript mirrors are in `frontend/src/types/index.ts` and follow plan §7.2 verbatim. The plain-JS modules use JSDoc `@typedef`s with the same field names (no TypeScript, no build step). The frontend adds only view types:

```
WhispState = "idle"|"listening"|"thinking"|"executing"|"confirming"|"success"|"error"|"blocked"
WhispStateMsg = { state: WhispState, hint?: string, caption?: string, since: number }   # plan §7.4
PendingView   = { confirmation_id, correlation_id, step_index, tool, preview: ConfirmationPreview, expires_at }
WindowModes   = { ghost: "hidden"|"passive", card: "hidden"|"interactive" }
Notice        = { id, level: "info"|"warn"|"error", text }       # local only
```

Plan models used (not redefined): `TaskPlan`, `TaskStep`, `ErrorInfo`, `ConfirmationPreview`, `ModuleStatus`, `VoiceEvent`, `GestureEvent`, `BrowserStatus` (`state`, `detail`, `since`, `restart_count`) and `ConsentState` (four booleans), both defined in plan §7.2 (`core/types.py`).

JSDoc typedef drift test: the test parses the `@typedef` blocks in `common.js` and compares their field names with (a) the same models in `frontend/src/types/index.ts` and (b) a committed snapshot `overlay/test/__snapshots__/typedefs.snap`. Changing a model requires changing plan §7.2 first, then the snapshot.

Backend presence model (design level):

```
PresenceContext { state, hint|None, caption|None, since, wake_open, hidden_task, pending_confirmation_id|None, timer_token }
transition(ctx, signal) -> Accepted(ctx', effects[]) | Rejected(reason)     # pure; effects = emit, schedule(timer), cancel(timer), publish(EVT_TASK_CANCEL)
```

## Correctness Properties

### Property 1: Presence state closure
*For any* sequence of signals applied to `PresenceController`, every emitted `whisp_state.state` is one of the eight table states, and every accepted transition appears in the transition table.
**Validates: Requirements 12.4, 12.5, 20.2**

### Property 2: Rejection is a no-op
*For any* state and any signal marked ✗ in the table, the context (state, hint, caption, flags, timers) is unchanged and nothing is emitted.
**Validates: Requirements 12.6, 20.1**

### Property 3: Card interactive iff confirming
*For any* wire state, connection and session flags, `modeForState` returns `card: interactive` if and only if the state is `confirming` and a pending confirmation exists and the socket and session are OK; and an accepted `setCardVisible(true)` is the only call that enables focus or mouse input on any window.
**Validates: Requirements 14.2, 15.5, 20.7, 21.1, 21.2**

### Property 4: Ghost hidden unless Whisp is awake
*For any* state `idle`, any disconnected socket, or missing session, the ghost mode is `hidden`; the ghost is `passive` for every other state.
**Validates: Requirements 10.9, 14.2, 14.3, 14.11**

### Property 5: Timers are exact and non-stale
*For any* entry into `success`, `error` or `listening`, the controller returns to `idle` after exactly 2000, 4000 and 8000 ms of fake time respectively (not before), and a timer scheduled in one state never changes another state.
**Validates: Requirements 12.7, 12.8, 12.14, 12.15, 12.23, 20.3**

### Property 6: Blocked is sticky
*For any* sequence of signals after `estop`, the state remains `blocked` until `estop_reset`.
**Validates: Requirements 12.18**

### Property 7: Dismiss semantics
*For any* state, `dismiss` in `listening`/`thinking` yields `idle` without cancelling a task; in `executing` yields wire `idle` with the task still running; in `confirming` publishes exactly one `EVT_TASK_CANCEL` and the machine reaches `idle` only through `confirmation_resolved`.
**Validates: Requirements 12.19, 12.20, 12.21**

### Property 8: Voice can never approve
*For any* sequence of voice events, typed commands and WebSocket messages, no `POST /api/task/confirm` with `approved:true` is issued; only a trusted activation of the Approve control (dashboard modal or card) issues it.
**Validates: Requirements 8.5, 8.6, 21.6, 21.10, 22.4**

### Property 9: Captions never carry private text
*For any* signal inputs carrying arbitrary strings (email text, subjects, transcripts, errors), every emitted `caption` and `hint` belongs to the fixed set, and the ghost page never contains preview text.
**Validates: Requirements 13.1, 13.2, 13.3, 14.7**

### Property 10: Consent dialog holds ClickLock, balanced
*For any* sequence of open, close, unmount, unload and reconnect events, the number of `ui_lock` messages sent minus `ui_unlock` messages sent equals the number of dialogs currently open, and a dialog's buttons render only after `ui_lock` was sent.
**Validates: Requirements 5.4, 5.5, 5.6**

### Property 11: No sensitive persistence
*For any* UI session in the dashboard, ghost or card, no transcript, email text, preview, plan content, launch token or CSRF token is written to any Web Storage, cookie, IndexedDB or the URL.
**Validates: Requirements 9.7, 16.1, 16.2, 16.4, 21.11**

### Property 12: One resolution, both surfaces follow
*For any* order of Approve/Reject clicks from the two surfaces and `confirmation_resolved` messages, each surface closes its UI on the first `confirmation_resolved` for the id, and no surface submits a second resolution after it closed.
**Validates: Requirements 8.12, 17.1, 17.2, 17.3, 21.1**

### Property 13: Role-limited messaging
*For any* UI action in the ghost or card, no REST call outside {session, status GET, task GET, confirm, cancel, estop} and no WS message other than {hello, ping/pong, control cancel_task/estop} is produced.
**Validates: Requirements 10.6, 11.3, 17.5**

### Property 14: Envelope version safety
*For any* message with `v != 1` or unknown `type`, store state is unchanged.
**Validates: Requirements 10.2, 10.3**

### Property 15: Reduced motion
*For any* component or page, when `prefers-reduced-motion: reduce` is set, no looping animation or transform transition is active and each state still has a text label.
**Validates: Requirements 2.5, 14.10, 21.9**

### Property 16: Electron window and bridge invariants
*For any* configuration produced by `overlay/main.js`, the window options match requirement 15.1, the bridge exposes only `setGhostVisible`, `setCardVisible` and `getLaunchToken`, setters accept only booleans from the owning window and origin, and navigation, new windows and permission requests are denied.
**Validates: Requirements 15.1, 15.6, 15.7, 15.9**

### Property 17: Ghost is click-through and non-focusable in every state
*For any* sequence of `whisp_state` messages (all eight states, with and without a pending confirmation), the ghost window never receives `setIgnoreMouseEvents(false)`, `setFocusable(true)`, `show()` or `focus()`, and `setIgnoreMouseEvents(true,{forward:true})` precedes every `showInactive()`.
**Validates: Requirements 14.5, 14.8, 15.3, 20.8**

### Property 18: Ghost size is clamped
*For any* value of `GHOST_SIZE_PX` (including missing and non-numeric), the ghost window size is an integer in 120..160, and equals 140 when the value is missing or not an integer.
**Validates: Requirements 15.2, 20.8**

### Property 19: Windows are centred on the active monitor at every show
*For any* set of displays and cursor positions, each show of the ghost or card is placed at the centre of the work area of the display containing the cursor at that moment, recomputed per show.
**Validates: Requirements 15.4, 20.8**

### Property 20: Presence signals derive only from plan §7.10 topics
*For any* bus payload, the signal produced is the one in requirement 12.2, and under `INPUT_PATH=direct` the router publishes the same `EVT_FUSION_HOLD emitted` and implicit `wake` so the `whisp_state` sequence equals that of the fusion path.
**Validates: Requirements 12.2, 12.3, 20.4**

## Error Handling

| # | Condition | Detected by | Dashboard | Ghost / card | Action |
|---|---|---|---|---|---|
| E1 | WebSocket disconnected | `onclose` (not 4401) | Banner "Disconnected, reconnecting", cards stale, Approve disabled, E-stop stays enabled | ghost `setGhostVisible(false)`, card `setCardVisible(false)` | Backoff reconnect, resync from the replay on `hello` (REST refetch only as fallback) |
| E2 | Session expired or 401 | REST 401 or close 4401 | Blocking "Session expired. Restart WhispHand." | hide both | No retry loop (no refresh endpoint) |
| E3 | 403 (role, Origin, Host, CSRF) | REST 403 | Toast "Not allowed" with code; never retried automatically | hide if on session calls | Log code only |
| E4 | 423 e-stop engaged | REST 423 or e-stop state | Red banner, controls disabled, "Reset" | ghost `blocked` badge, hidden after 3 s; card closes | Close modals |
| E5 | 503 dependency unavailable | REST 503 | Toast "Service unavailable", retry button on the owning card | hide if none | No auto-retry for mutations |
| E6 | `llm_unavailable` | `error`, `TaskPlan.error`, `modules.llm` | OrchestratorCard error with code and message, banner on llm status | ghost `error` caption "Can't plan that now" | Task already failed fast |
| E7 | Camera error | `modules.gesture` error, `/ws/camera` close | GestureCard error "Camera unavailable", CameraPanel "No camera" | none | Instruction: check camera, retry toggle |
| E8 | Microphone denied | `voice_status{unavailable, reason}` | VoiceCard "Microphone blocked" + browser instructions | none | Typed fallback, no auto retry (voice-engine 13.3) |
| E9 | Speech unavailable (`speech_mode: unavailable`) | `voice_status` | VoiceCard "On-device speech unavailable" + install instructions; typed box focused; offer cloud-speech consent | none | Typed commands continue |
| E10 | `consent_required` | `TaskPlan.error.code` or `error` | Open matching consent prompt or Privacy panel | ghost `error` caption "Permission needed" | Never auto-enable |
| E11 | Browser `needs_login` | `BrowserStatus.state` | Banner "Sign in to Gmail" | ghost `error` caption "Sign in to Gmail" for `login_required` | Manual sign-in |
| E12 | Browser `crashed`/`closed` | `BrowserStatus.state` | Banner with Retry and the `detail` message | ghost `error` caption "Couldn't reach the page" | Retry via status refetch or setup |
| E13 | `busy` | `activity` with `data.code == "busy"` | Notice "Task in progress, input ignored" | hint "busy" | None |
| E14 | Unknown message version or type | envelope check | One-time notice "Incompatible message version" | ignore | Drop message |
| E15 | `409` on confirm | REST | Close modal, notice with `reason` | card shows `reason` for 2 s, then closes | Wait for next `whisp_state` |
| E16 | `404` on confirm | REST | Close modal, "Request no longer exists" | card shows the same, then closes | |
| E17 | `422` | REST | Toast with safe `message` (typed box: inline) | | |
| E18 | `429` | REST | Toast "Slow down", disable control for the `Retry-After` hint if provided else 2 s | | |
| E19 | Preload missing (page opened in a browser) | `window.whisphand` undefined | n/a | Dev frame, setters no-op | Dev only |
| E20 | Electron renderer crash | `render-process-gone` | n/a | Hide, reload once; card crash never approves | Else stay hidden |
| E21 | `Ctrl+Alt+X` registration failure | `register()` false | n/a | none | Log; button still works (gap G13) |
| E22 | Card cannot get the session from the ghost | no reply on `whisphand-overlay` | n/a | card stays hidden, asks again every 1 s; dashboard modal remains available | Dashboard approval path |
| E23 | 409 on typed task (`busy`) | `POST /api/task` | Keep text, notice | | |

Principles: fail closed (hide the ghost and card, disable Approve) when state is uncertain; e-stop remains reachable; no error message includes email text, transcript text or tokens.

## Testing Strategy

Stacks: pytest + Hypothesis (presence), Vitest + Testing Library + `vitest-axe` (dashboard), Vitest + jsdom run from the pnpm workspace for the plain-JS modules (`common.js`, `ghost.js`, `card.js`) and for Electron `main.js`/`preload.js` with fakes (the scaffold configures the workspace and the `overlay/test/` location, gap G10). CI: no network, no camera, no Gemini, no real Gmail, no real Electron window (fakes).

Test layers:

1. **Presence table** (pytest): parametrised over every (state, signal) cell from the transition table, loaded from a single data structure that the controller also uses. Fake clock: 7999/8000 ms, 1999/2000 ms, 3999/4000 ms boundaries; stale timer test; `hidden_task` flows; dismiss in each state; duplicate `permission_request`; id mismatch.
2. **Signal derivation** (pytest): bus payload to signal mapping of requirement 12.2; direct and fusion paths give the same sequence (Demo B typed, Demo B voice, Demo C).
3. **Presence property** (Hypothesis `RuleBasedStateMachine`): arbitrary signal order; Properties 1, 2, 5, 6, 9.
4. **Store and hooks** (Vitest, dashboard): `system_status` fills `modules`, `settings`, `consent`, `estop`, `browser` and `speech_mode` and no other type does; reconnect restores the UI from the `hello` replay (`system_status`, `task_update`, `permission_request` with original `expires_at`) with no REST call; envelope handling, unknown `v`, role-limited sends, reconnect backoff with fake timers and resubscribe, `ui_lock` balance, storage spy, typed-command box limits (0, 1, 500, 501 chars after trim) and status handling.
5. **Plain-JS pages** (Vitest + jsdom): ghost per state (label, hint, caption, `setGhostVisible` calls), card (full preview, warnings, countdown, disabled-when-expired, trusted click only, 409/404/423 handling, closes on `confirmation_resolved`, textContent only: hostile `<img onerror>` strings render as text), `common.js` (only allowed REST paths, only allowed WS messages, envelope version), session adoption over a fake `BroadcastChannel`.
6. **Electron** (Vitest with fakes, AT-11 and AT-23): window options; ghost click-through in every state (Property 17); card interactive only in `confirming` (Property 3); size clamp (Property 18); centring with a fake `screen` including multi-monitor, negative origins and taskbar-reduced work areas, recomputed per show (Property 19); appears only after wake; bridge exactly three functions; sender frame and boolean validation; navigation, `window.open` and permission denial; shortcut registered with a constant script.
7. **JSDoc drift** (Vitest): typedef field names equal the TS mirrors and the committed snapshot.
8. **Approve unreachable by voice**: drive the voice hooks and typed box with "yes/approve/confirm" and assert no `confirm` request; source scan asserts `approved: true` only in `PermissionModal` and `card.js`.
9. **Accessibility**: axe on Dashboard, modals, card page; keyboard-only flow; contrast pairs; reduced-motion media-query tests (dashboard, ghost, card).
10. **Mock server**: `frontend/src/dev/mockServer.ts` (dev/test only) replays plan §7.4 messages for the dashboard, including `permission_request` and `whisp_state` sequences for Demos B and C. The ghost and card tests use scripted fake sockets from the same fixtures. Built from the plan contracts only.

Acceptance coverage: AT-11 (layers 1, 3, 5, 6) and AT-23 (layer 6); extras: AT-05 UI side (Property 13), AT-06 UI side (full preview, trusted click), AT-08 UI side (cloud-speech dialog lock reuses ConsentDialog), AT-09 UI side (e-stop button and hotkey), AT-14 UI side (consent dialog lock).

### Presence Test Flow (sequence)

```mermaid
sequenceDiagram
  participant T as Test (fake clock)
  participant PC as PresenceController
  participant H as FakeHub
  T->>PC: wake
  PC->>H: whisp_state listening
  T->>PC: advance 7999 ms
  Note over PC: still listening
  T->>PC: advance 1 ms
  PC->>H: whisp_state idle
  T->>PC: permission_request (idle, no hidden_task)
  Note over PC,H: rejected, nothing emitted
```

### Manual Demo Checklist (ghost and card window, real desktop; task 15.2)

1. Start the launcher; dashboard opens in Chrome; Electron starts with both windows hidden (no window visible, no taskbar entry).
2. Say "Hey Whisp": the 140 px ghost appears at the centre of the monitor where the mouse cursor is, without taking focus from the active app. Type in another app: keystrokes still go there.
3. With two monitors, move the cursor to the second monitor, dismiss, say "Hey Whisp" again: the ghost appears centred on the second monitor.
4. With the ghost visible, click and drag on the desktop and apps beneath the ghost area: clicks pass through in every state.
5. Say "reply to this" without pointing: hint "point at it" appears; point at an email; the ghost goes `thinking` then `executing`.
6. At `confirming`: the 520×560 card window appears centred on the active monitor with the full preview; the ghost stays 140 px, click-through; the card is the only thing that takes clicks; Approve with a real mouse click creates an unsent draft. A cursor pinch cannot press Approve (ClickLock). Saying "yes" does nothing.
7. Open the same request in the dashboard modal: resolve in one surface; the other closes.
8. Reject once and let a second request expire; the card hides both times and the ghost hides; no draft.
9. Dismiss during `executing` (dashboard Dismiss button, Esc, or say "dismiss"): the ghost hides, the task finishes, the dashboard shows the result. Say "go away" while listening: the ghost hides.
10. Dismiss during `confirming`: the task is cancelled, no draft is created, card and ghost hide.
11. Press `Ctrl+Alt+X` with the ghost hidden: red "Stopped" badge for about 3 s, dashboard red banner stays; reset in the dashboard; the ghost stays hidden.
12. Type a command in the dashboard box (Demo B); a 501-character text is refused.
13. Kill the backend: ghost and card hide; the dashboard shows the reconnecting banner.
14. Enable reduced motion in Windows: the ghost is static, states still labelled.
15. Record the result in `docs/kiro-evidence/` per steering.

## Plan Gaps

The items below are the only ones plan v2.1 still leaves open. Each has an interim rule. Ids are kept stable; the removed ids are settled by the plan: G1 (card session) by X13; G2 (typed implicit wake and `emitted` under `INPUT_PATH=direct`) by §7.10; G3 (presence as `EVT_TASK_CANCEL` producer for dismiss in `confirming`) by §7.10; G5 (`GHOST_SIZE_PX` handoff) by X13; G6 (serving of `assets/` and `overlay/`) by X7; G11 (no replay) by §7.4 and X16. Other plan-settled items (session body, `BrowserStatus` and `ConsentState` shapes, `control.subscribe` topics, no refresh endpoint, preload surface, `system_status` as the full status body, local owner key `None` in X17) are not listed.

| ID | Gap or conflict | Interim rule |
|---|---|---|
| G4 | Ghost (140×140) and card (520×560) are both centred on the same monitor, so they overlap. | Interim rule (gap G4): card stacked above the ghost (`screen-saver` vs `floating` level); the ghost is click-through, so nothing is blocked; the card header repeats the "Needs your OK" label. |
| G7 | `whisp_state` has no field for "window hidden while a task runs"; the plan does not say whether `blocked` persists after the 3 s badge, nor which events may show the ghost without a wake, nor whether dismiss cancels a running task. | Interim rule (gap G7): wire `idle` plus internal `hidden_task`; `blocked` stays on the wire until reset while the ghost hides itself after 3 s; the ghost appears without a wake only for `estop` and for `permission_request` with `hidden_task`; dismiss in `listening`/`thinking`/`executing` never cancels the task, dismiss in `confirming` cancels it (§8.3). |
| G8 | Behaviour for unknown envelope `v` is not defined. | Interim rule (gap G8): drop and notify once. |
| G9 | The activity log bound is not defined. | Interim rule (gap G9): frontend-local cap of 500 entries, one partial transcript buffer. |
| G10 | `frontend/src/lib/`, `ControlsPanel`, `frontend/src/dev/mockServer.ts` and `overlay/test/` are not in the plan §5 layout. | Interim rule (gap G10): added as helper and test locations only. |
| G12 | After a task ends the wake session may still be open (up to 8000 ms), so further speech starts a new task while Whisp shows `idle`; the lifetime of the `busy` hint is not defined. | Interim rule (gap G12): presence tracks `wake_open` and re-shows the ghost (thinking) in that case; the `busy` hint is cleared on the next state change. |
| G13 | No channel exists to report a failed `Ctrl+Alt+X` registration to the user. | Interim rule (gap G13): log without content; the dashboard button remains the guaranteed path. |
