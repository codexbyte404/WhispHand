# Requirements Document

## Introduction

The gesture engine is the Vision module of WhispHand (`backend/vision/{camera_manager,hand_tracker,gesture_recognizer,cursor_controller}.py`, plan §3.1). It is built in phase **P6, Mon 23 - Tue 24 Nov 2026**, before Fusion exists (P7). It turns a webcam stream into two separate streams:

1. **Cursor stream** (in-process only). Postures `move`, `scroll` and `pause` drive `CursorController` directly and produce throttled `cursor_state` telemetry (at most 15 Hz) for the UI. This stream never reaches Fusion, the Orchestrator or Gemini.
2. **Meaningful gesture stream**. Only `activate` (pointing) and `click` (pinch, and only when the OS click was actually performed) are published on `EVT_GESTURE`. Until P7 the topic has no consumer except `ws_hub`, which forwards the events to the UI as `gesture_event` (plan §7.4, §7.10) with `hand_landmarks` always `None`. Demo A (cursor, pinch click, scroll) needs no Fusion.

The gesture engine exists **only in local mode**. In demo mode (`WHISPHAND_MODE=demo`) `backend/vision/` is never imported or started, and the `gesture` module status is `off` with detail `demo` (plan §2.4, §7.8 rule 10, §7.11).

Authoritative source: `docs/architecture-plan.md` v2.1 (§2.2, §2.4, §3.1, §3.10, §7.2, §7.4, §7.8, §7.9, §7.10, §7.11, §8.2-8.3, §11.3, §12) and `docs/privacy-and-egress-policy.md`. If this document disagrees with the plan, the plan wins.

Acceptance tests covered, all run on Tue 24 Nov (Mon 23 Nov builds camera, tracking, mapping, smoothing and arming and has no acceptance test): **AT-02** (vision half: 10,000 `move` events produce zero pipeline outputs; the Fusion half belongs to `multimodal-fusion`), **AT-09** (gesture part: e-stop disarms gestures), **AT-14** (click suppressed while `ClickLock` is held). AT-23 (ghost) belongs to `frontend-experience` and is not covered here.

Deadline context: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST. Feature freeze: end of Tue 1 Dec.

### Contract subset restated from the plan

`GestureEvent` (plan §7.2, owner `fusion/models.py`, created data-only in P1; imported here, never redefined):

```
GestureEvent
  event_id: str
  type: "move"|"click"|"scroll"|"pause"|"activate"     # only "activate" and "click" cross into Fusion
  position: (int,int)|None        # physical screen px, primary monitor
  confidence: float [0,1]
  timestamp: float                # unix s. activate = dwell completion. click = pinch onset
  dwell_ms: int|None
  hand_landmarks: list|None       # None on every event sent to Fusion or the UI
  session_id: str|None            # server-side annotation; None for real gestures (always None from this engine)
ModuleStatus
  state: "off"|"starting"|"ready"|"degraded"|"error"|"locked"; detail: str|None; since: float
```

Event bus topics used (plan §7.10, closed set, constants from `core/event_bus.py`):

| Constant | Direction for this module | Payload |
|---|---|---|
| `EVT_GESTURE` | publish | `GestureEvent` (`activate`, `click` only). `ws_hub` also forwards it as `gesture_event`. |
| `EVT_CURSOR_STATE` | publish, at most 15 Hz | `{x, y, state, armed, locked, fps}`; `ws_hub` forwards as `cursor_state` to subscribed dashboard sockets |
| `EVT_MODULE_STATUS` | publish | `{module: "gesture", ModuleStatus}` |
| `EVT_ACTIVITY` | publish | `{kind, level, message, data?}` (status-change notices, no frame, landmark or transcript data) |
| `EVT_CLICK_LOCK_CHANGED` | subscribe | `{locked: bool, reasons: list[str]}` |
| `EVT_SETTINGS_CHANGED` | subscribe | `{key, value}`; keys used: `camera_enabled`, `gesture_control_armed` |
| `EVT_ESTOP` | subscribe | `{engaged: bool, source, since}` |
| `EVT_DESKTOP_ACTION` | subscribe | `{active: bool, task_id: str\|None}`; published by execution desktop helpers (plan §7.10) |

Other plan rules used: input handling and pointing episodes (§2.2), `/ws/camera` binary JPEG at most 15 fps, only when a dashboard session subscribes (§7.4), `ClickLock` reasons `confirmation_pending | consent_dialog | estop` (§7.6), settings `camera_enabled` (default true) and `gesture_control_armed` (default **false**) (§7.9), boundary rules 1, 9 and 10 (§7.8), e-stop behaviour (§8.3), PyAutoGUI corner clamp decision (§13.1).

### Out of scope

- `CameraPanel` and every other frontend component (owner: `frontend-experience`). Only a CLI dev harness is in scope.
- Session, cookie, CSRF and role verification logic (owner: `security-permissions`). This spec only uses security's dependency in the `/ws/camera` handler.
- `ClickLock`, `EmergencyStop` and the settings store implementations (owner: `security-permissions`). This spec only reads them and reacts to their events.
- Publishing `EVT_DESKTOP_ACTION` (owner: `execution-layer`).
- Fusion, correlation and the `MultimodalInput` model (owner: `multimodal-fusion`).
- Multi-hand, multi-monitor, gaze and face tracking (plan §1, product steering).
- Any cloud use of camera frames or landmarks (never allowed).

## Glossary

- **Gesture_Engine**: the Vision module as a whole (`backend/vision/`).
- **CameraManager, HandTracker, GestureRecognizer, CursorController**: the four modules named in the Introduction.
- **FrameRelay**: the part of `camera_manager.py` that sends JPEG frames to `/ws/camera` sinks.
- **Camera route**: the `/ws/camera` WebSocket route handler, owned by this spec.
- **Cursor stream**: `move`, `scroll`, `pause`; in-process only.
- **Gesture stream**: `activate` and performed `click`; published on `EVT_GESTURE`.
- **ClickLock**: security-owned lock with reasons `confirmation_pending`, `consent_dialog`, `estop` (plan §7.6).
- **Desktop pause**: cursor control pause while `EVT_DESKTOP_ACTION` says `active` is `true` (Requirement 12). It is not a `ClickLock` reason.
- **Armed**: `gesture_control_armed` is `true` (plan §7.9, default `false`).
- **Pointing episode**: one continuous pointing hold. It keeps one `event_id`, is refreshed every 500 ms and lasts at most 3000 ms (plan §2.2).
- **Clamp box**: the rectangle [2, w-3] x [2, h-3] to which every cursor target is limited (plan §13.1).

## Requirements

### Requirement 1: Two separate streams

**User Story:** As a user, I want cursor movement to stay on my machine's input path and only deliberate gestures to reach the assistant, so that moving my hand never triggers a task or an LLM call.

#### Acceptance Criteria

1. THE Gesture_Engine SHALL drive `CursorController` directly, in-process, for postures `move`, `scroll` and `pause`, and SHALL NOT publish `move`, `scroll` or `pause` events on `EVT_GESTURE`.
2. THE Gesture_Engine SHALL publish only events with `type` in {`activate`, `click`} on `EVT_GESTURE`.
3. THE Gesture_Engine SHALL publish `cursor_state` telemetry `{x, y, state, armed, locked, fps}` on `EVT_CURSOR_STATE` at no more than 15 events per second, and the telemetry SHALL be consumed only by `ws_hub` for the UI path (never by Fusion, the Orchestrator or Gemini).
4. THE Gesture_Engine SHALL publish gesture events on the in-process event bus only, so that `ws_hub` can forward them to the UI as `gesture_event`, and the Gesture_Engine SHALL NOT open, hold or write to any WebSocket for gesture events. The only WebSocket the engine owns is the binary camera route (Requirement 4).
5. THE Gesture_Engine SHALL set `hand_landmarks` to `None` and `session_id` to `None` on every `GestureEvent` it publishes (local owner key, plan X17: no real session ids exist in local gesture events) and SHALL reject (not publish) any event whose `hand_landmarks` is not `None`.
6. THE `backend/vision/` package SHALL NOT import `backend.orchestrator`, `backend.llm`, `backend.mcp_server` or `google.genai`, and SHALL NOT call the Orchestrator, Gemini or MCP (plan §7.8 rule 1). It MAY import the `GestureEvent` model from `fusion/models.py` (data-only, created in P1) and SHALL NOT redefine it.
7. WHEN 10,000 `move` events are produced by the Gesture_Engine, THE system under test SHALL show zero events published on `EVT_GESTURE`, zero `MultimodalInput` created, and zero Gemini calls (AT-02, vision half).
8. WHILE no Fusion subscriber exists (before P7), THE Gesture_Engine SHALL behave identically; publishing on `EVT_GESTURE` SHALL NOT depend on a consumer being present.

### Requirement 2: Camera lifecycle

**User Story:** As a user, I want the camera to run only when I enable it and to be released when I disable it, so that the webcam light and handle reflect my choice.

#### Acceptance Criteria

1. WHILE `camera_enabled` is `false`, THE CameraManager SHALL NOT capture frames and SHALL hold no OpenCV `VideoCapture` handle.
2. WHEN `EVT_SETTINGS_CHANGED` carries `camera_enabled` = `true`, THE CameraManager SHALL set its status to `starting`, open the camera at the configured index and begin producing frames within 1 second under nominal conditions.
3. WHEN `EVT_SETTINGS_CHANGED` carries `camera_enabled` = `false`, THE CameraManager SHALL stop the capture loop, release the `VideoCapture` handle, join its threads, and set its status to `off` with detail `camera_disabled`.
4. WHEN the backend shuts down, THE CameraManager SHALL release the `VideoCapture` handle and join all vision threads with no leaked handle.
5. THE CameraManager SHALL treat repeated `start()` and `stop()` calls as idempotent.
6. AT start-up THE CameraManager SHALL obtain the initial `camera_enabled` value (default `true`) once with `Settings.get("camera_enabled")` (plan X12), and thereafter SHALL follow only `EVT_SETTINGS_CHANGED`. THE CameraManager SHALL NOT persist any state of its own.
7. THE CameraManager and HandTracker SHALL import `cv2` and `mediapipe` lazily (inside `start()` or the first call), so that importing `backend.vision` itself requires no hardware package (these belong to the `local` extra, plan §6).

### Requirement 3: Status and error reporting

**User Story:** As a user, I want to see why the camera is not working, so that I can fix it without reading logs.

#### Acceptance Criteria

1. THE Gesture_Engine SHALL report its health only as a `ModuleStatus` (plan §7.2) published on `EVT_MODULE_STATUS` with `module` = `gesture`, mapped as: `off` = camera disabled (or demo mode, Requirement 17); `starting` = opening; `ready` = frames flowing; `degraded` = frames flowing but over the frame budget, repeated per-frame tracker errors, or the desktop pause watchdog fired; `error` = camera cannot be used or OS control is unavailable; `locked` = e-stop engaged.
2. THE `ModuleStatus.detail` SHALL be `None` or one value from the closed token set defined in design "Data Models" (`camera_disabled`, `camera_busy`, `camera_unplugged`, `camera_open_failed`, `camera_permission_denied`, `dpi_unaware`, `tracker_failed`, `over_budget`, `desktop_lock_timeout`, `estop`, `demo`), and SHALL NOT be free-form text. The token set is an interim design decision of this spec (G5, not a plan gap); the frontend treats unknown tokens as plain text.
3. IF the camera is already in use by another process, THEN THE CameraManager SHALL set `error` with detail `camera_busy`, release any partially opened handle, and keep the backend running.
4. IF the camera is disconnected while running, THEN THE CameraManager SHALL detect it after a configurable number of consecutive failed reads, release the handle, set `error` with detail `camera_unplugged`, reset any pending dwell or pinch, and perform no OS mouse action until frames resume.
5. WHEN the camera has failed, THE CameraManager SHALL attempt a bounded number of reopen attempts with backoff, SHALL return to `ready` when frames resume, and SHALL otherwise stay in `error` until `camera_enabled` is toggled off and on.
6. WHEN the status changes, THE Gesture_Engine SHALL publish one `EVT_ACTIVITY` event (`kind` `system`, or `error` when state is `error`) and SHALL include no frame data, landmark data or transcript text.
7. IF the process is not per-monitor DPI aware when `CursorController` initialises (checked through `core/dpi.py`), THEN THE CursorController SHALL set status `error` with detail `dpi_unaware` and SHALL disable all OS mouse actions while pointing recognition continues.

### Requirement 4: Camera frame relay, `/ws/camera` route and privacy

**User Story:** As a user, I want to see my camera preview in the dashboard without any frame leaving my machine, so that I can trust the camera feature.

#### Acceptance Criteria

1. THE Gesture_Engine SHALL own the `/ws/camera` route handler. It SHALL send binary JPEG frames at no more than 15 frames per second, and only to sockets that (a) completed the plan §7.4 handshake through security's session dependency (valid cookie, allowed `Origin` and `Host`, `hello` with the CSRF token within 3 s) with role `dashboard`, and (b) subscribed to topic `camera`, checked with `ws_hub.is_subscribed(session_id, "camera")` (plan §3.10, X12). `camera_route.py` is listed in the plan folder tree and owned by this spec; `ws_hub` remains the only sender of `/ws/events` messages and this binary route is the documented exception.
2. THE camera route SHALL refuse the handshake with HTTP 403 `forbidden` for a session whose role is not `dashboard` (`overlay`, `demo`), SHALL never be mounted in demo mode, and SHALL close with code 4401 when authentication or the `hello` fails (plan §7.4).
3. WHILE no sink is registered, THE FrameRelay SHALL NOT encode JPEG frames.
4. THE FrameRelay SHALL give each sink a single-slot latest-frame buffer, so a slow or blocked client causes dropped frames and never delays recognition or grows memory. A dead sink SHALL be unregistered.
5. WHEN a sink's `camera` subscription ends, its session ends, or its socket closes, THE camera route SHALL unregister the sink.
6. THE Gesture_Engine SHALL draw the hand skeleton overlay only on the copy of the frame that is relayed to a sink.
7. THE Gesture_Engine SHALL NOT write frames or landmarks to disk, logs, the audit log, `activity` events, event bus payloads or any network endpoint other than a subscribed local dashboard socket (plan §7.8 rule 9; privacy policy, "Camera frames and hand landmarks: Never").
8. THE `backend/vision/` package SHALL NOT import HTTP client, WebSocket client or cloud SDK libraries (structural test). The server-side route handler module (`camera_route.py`) MAY import the FastAPI/Starlette server types and nothing else network-related.

### Requirement 5: Hand tracking

**User Story:** As a user, I want one hand tracked reliably, so that gestures are predictable.

#### Acceptance Criteria

1. THE HandTracker SHALL return, per frame, a `HandResult` with 21 normalized landmarks (x, y in [0.0, 1.0]), a detection confidence in [0.0, 1.0] and the handedness label reported by MediaPipe.
2. WHEN no hand is detected, THE HandTracker SHALL return an empty `HandResult` and SHALL NOT raise.
3. WHEN more than one hand is detected, THE HandTracker SHALL use the first hand only and discard the others without error.
4. WHEN the detection confidence is below the configured minimum, THE HandTracker SHALL return an empty `HandResult`.
5. THE posture classification SHALL NOT depend on the handedness label (left and right hands, and mirrored landmark sets, SHALL classify identically).
6. IF MediaPipe raises for a frame, THEN THE HandTracker SHALL skip that frame, count the failure, and set status `degraded` with detail `tracker_failed` after repeated consecutive failures, without stopping the loop.

### Requirement 6: Postures

**User Story:** As a user, I want a small, clear set of hand postures, so that I can control the cursor without accidental actions.

#### Acceptance Criteria

1. THE GestureRecognizer SHALL classify `move` as: index finger extended, and the cursor tracks landmark 8 (index fingertip).
2. THE GestureRecognizer SHALL classify `click` as: distance between thumb tip (landmark 4) and index tip (landmark 8) below the PINCH threshold, with hysteresis (press below `PINCH_DISTANCE_THRESHOLD`, release only above `PINCH_DISTANCE_THRESHOLD` plus `PINCH_HYSTERESIS`), the distance being normalised by hand size so it does not depend on camera distance.
3. THE GestureRecognizer SHALL classify `scroll` as: index and middle fingers extended, ring and pinky curled, with vertical motion producing the scroll amount.
4. THE GestureRecognizer SHALL classify `pause` as: a fist, or no hand.
5. THE GestureRecognizer SHALL classify `activate` as: the `move` posture stable within `POINT_STABILITY_RADIUS_PX` = 40 for `POINT_DWELL_MS` = 600 with confidence >= 0.7 (plan §2.2).
6. THE GestureRecognizer SHALL assign exactly one posture per processed frame, with `click` taking precedence over `move`, and a posture change SHALL require the new posture on a configurable number of consecutive frames to prevent flicker (except entering `pause` on no hand).
7. THE GestureRecognizer SHALL compute `confidence` for every event it creates and SHALL keep it within [0.0, 1.0].

### Requirement 7: Cursor mapping and control

**User Story:** As a user, I want the cursor to follow my fingertip smoothly and reach every screen edge, so that gesture control is usable.

#### Acceptance Criteria

1. THE process SHALL be per-monitor DPI aware (`core/dpi.py`, applied at process start by the scaffold) before `pyautogui` is imported, so that all screen coordinates are physical pixels on the primary monitor (plan §9.4 step 1), and `cursor_controller.py` SHALL NOT import `pyautogui` at module import time.
2. THE CursorController SHALL mirror the horizontal axis, so moving the hand to the user's right moves the cursor to the right on screen.
3. THE CursorController SHALL map landmark 8 through an active region: a configurable inset, default 10% on each side of the frame, rescaled to the full screen, so that screen edges are reachable without the hand leaving the camera view.
4. THE CursorController SHALL apply exponential moving average (EMA) smoothing with a configurable alpha in (0, 1].
5. THE CursorController SHALL apply a dead-zone: IF the distance between the new target and the previous output is below `DEAD_ZONE_PX`, THEN the output SHALL equal the previous output.
6. THE CursorController SHALL clamp every cursor target and output coordinate to the clamp box [2, w-3] x [2, h-3], where w and h are the primary monitor physical pixel size, so that PyAutoGUI's fail-safe corner (0, 0 and the other three corners) is never targeted by normal use (plan §13.1). The same clamped position SHALL be used for OS actions and for the `position` of published events.
7. THE CursorController SHALL leave the PyAutoGUI fail-safe enabled. IF PyAutoGUI raises `FailSafeException` anyway (for example the user moves the real mouse to a corner), THEN THE CursorController SHALL catch it, skip that action, log locally, and continue without crashing.
8. THE CursorController SHALL call PyAutoGUI with its per-call pause disabled so that OS calls do not consume the frame budget.
9. THE CursorController SHALL bound each scroll call to a configurable integer range (default plus or minus 10 clicks).
10. THE CursorController SHALL NOT perform any OS mouse action while `EVT_DESKTOP_ACTION` reports `active` (Requirement 12).

### Requirement 8: Pointing (`activate`) and pointing episodes

**User Story:** As a user, I want to hold my pointing finger on a spot to mark it, so that I can say "reply to this" and be understood, without one hold producing a flood of commands.

#### Acceptance Criteria

1. WHEN the `move` posture stays within `POINT_STABILITY_RADIUS_PX` = 40 of its anchor for at least `POINT_DWELL_MS` = 600 with confidence >= 0.7, THE GestureRecognizer SHALL start a pointing episode and publish its first `activate` event.
2. THE `activate` event SHALL have exactly the `GestureEvent` fields: a new `event_id` (uuid4 hex) at episode start, `type` "activate", `position` (physical pixels inside the clamp box, the smoothed cursor position at dwell completion), `confidence`, `timestamp` (dwell completion, unix seconds), `dwell_ms`, `hand_landmarks` `None` and `session_id` `None`.
3. WHILE the same pointing episode continues, THE GestureRecognizer SHALL re-emit the event every 500 ms with the SAME `event_id` and the SAME `timestamp`, so that the publish rate is at most 2 events per second.
4. THE GestureRecognizer SHALL end an episode's refreshes once the episode age exceeds `EPISODE_MAX_MS` = 3000 ms (inclusive: a refresh due at an age of exactly 3000 ms is still published; none is published at an age of 3001 ms or later). The age is measured from the episode's first emission.
5. WHEN an episode has ended by age while pointing continues, THE GestureRecognizer SHALL re-anchor at the current position at the first frame past the limit, and SHALL start a new episode with a NEW `event_id` only after another `POINT_DWELL_MS` = 600 ms of stable pointing (confidence >= 0.7, within 40 px). THE Fusion consumer ignores re-emissions of a consumed `event_id` (plan §2.2), so a second command requires a new episode.
6. WHEN the cursor leaves the stability radius, the posture changes, a pinch begins, the hand disappears or confidence falls below 0.7, THE GestureRecognizer SHALL end the episode and the dwell, and the next dwell SHALL use a new `event_id`.
7. THE Gesture_Engine SHALL publish `activate` events whenever the camera is enabled, regardless of `gesture_control_armed`, `ClickLock` state or the desktop pause.
8. THE Gesture_Engine SHALL NOT perform any OS mouse action for `activate`.

### Requirement 9: Click (pinch)

**User Story:** As a user, I want one pinch to be one click, so that I never double-click by accident.

#### Acceptance Criteria

1. WHEN a pinch begins with confidence >= 0.8 and at least 400 ms have passed since the previous accepted click, THE Gesture_Engine SHALL treat it as a click candidate.
2. THE Gesture_Engine SHALL produce at most one click decision per pinch (press to release), evaluated once at pinch onset, and SHALL NOT re-evaluate while the pinch is held.
3. WHEN a click candidate exists AND `gesture_control_armed` is `true` AND `ClickLock` is not held AND the desktop pause is not active AND e-stop is not engaged, THE CursorController SHALL perform exactly one OS click at the current smoothed cursor position.
4. WHEN, and only when, the OS click was performed without error, THE Gesture_Engine SHALL publish one `click` `GestureEvent` on `EVT_GESTURE` with `event_id`, `position` (physical pixels), `confidence` >= 0.8, `timestamp` = pinch onset, `dwell_ms` `None`, `hand_landmarks` `None` and `session_id` `None`.
5. IF the click candidate is suppressed (not armed, `ClickLock` held, desktop pause, e-stop, `FailSafeException` or other OS error), THEN THE Gesture_Engine SHALL perform no OS click and SHALL NOT publish a `click` event (a suppressed click is never forwarded).
6. IF a pinch is rejected at onset (confidence below 0.8 or inside the 400 ms debounce), THEN it SHALL stay rejected until the pinch is released.
7. IF `ClickLock` is released while a suppressed pinch is still held, THEN THE Gesture_Engine SHALL NOT perform a delayed click for that pinch.

### Requirement 10: Arming

**User Story:** As a user, I want gesture control to be off until I turn it on, so that nothing moves my mouse unexpectedly.

#### Acceptance Criteria

1. THE Gesture_Engine SHALL hold `gesture_control_armed` defaulting to `false`, SHALL initialise it once at start with `Settings.get("gesture_control_armed")` (plan X12), SHALL update it only from `EVT_SETTINGS_CHANGED` (key `gesture_control_armed`), and SHALL evaluate it on every processed frame and again immediately before every OS action. The update SHALL be thread-safe, so the next frame after the event sees the new value.
2. WHILE `gesture_control_armed` is `false`, THE CursorController SHALL perform no OS mouse movement, click or scroll.
3. WHILE `gesture_control_armed` is `false` AND `camera_enabled` is `true`, THE Gesture_Engine SHALL still recognise postures, publish `activate` events and publish `cursor_state` telemetry with `armed` `false`.
4. THE Gesture_Engine SHALL NEVER set `gesture_control_armed` itself. Arming SHALL change only through the dashboard settings route owned by `security-permissions`.
5. WHEN `EVT_SETTINGS_CHANGED` sets `gesture_control_armed` to `false`, THE Gesture_Engine SHALL clear any pending pinch decision.

### Requirement 11: ClickLock and emergency stop

**User Story:** As a user, I want a pinch never to press Approve and the emergency stop to switch gestures off, so that gestures cannot cause harm.

#### Acceptance Criteria

1. WHILE `ClickLock` is held (any reason: `confirmation_pending`, `consent_dialog`, `estop`), THE CursorController SHALL perform no OS click, and cursor movement and scroll SHALL remain allowed when armed and not otherwise locked (AT-14).
2. THE Gesture_Engine SHALL subscribe to `EVT_CLICK_LOCK_CHANGED` to keep its `locked` telemetry current, SHALL additionally read `ClickLock.locked` immediately before each OS click (the read is authoritative), and SHALL NOT acquire or release `ClickLock`.
3. WHEN `EVT_ESTOP` reports `engaged` = `true`, THE Gesture_Engine SHALL perform no OS mouse action from the next processed frame onward, SHALL treat itself as disarmed, SHALL clear any pending pinch and dwell, and SHALL report `ModuleStatus` `locked` with detail `estop` (AT-09, gesture part; the disarm itself is performed by `EmergencyStop`, plan §8.3).
4. WHEN `EVT_ESTOP` reports `engaged` = `false`, THE Gesture_Engine SHALL return its status to `ready` (or the camera state) but SHALL NOT re-arm gesture control; re-arming SHALL require the explicit dashboard toggle (plan §8.3).
5. THE `cursor_state` telemetry SHALL report `armed` and `locked` as observed in the same frame in which the decision for that frame was taken, where `locked` is `true` when `ClickLock` is held OR the desktop pause is active OR e-stop is engaged.

### Requirement 12: Contention with desktop actions

**User Story:** As a user, I want my hand not to fight the assistant for the mouse, so that task actions are not disturbed.

#### Acceptance Criteria

1. THE Gesture_Engine SHALL subscribe to `EVT_DESKTOP_ACTION` (payload `{active: bool, task_id: str|None}`, produced by execution desktop helpers; the engine does not use `task_id`). No new topic, REST route or WebSocket message type is added.
2. WHILE the latest `EVT_DESKTOP_ACTION` payload has `active` = `true`, THE CursorController SHALL be paused (desktop pause): no OS movement, click or scroll.
3. WHEN `EVT_DESKTOP_ACTION` carries `active` = `false`, or `EVT_ESTOP` reports `engaged` = `true`, THE desktop pause SHALL be released within one processed frame.
4. IF `active` = `true` is never cleared, THEN the watchdog `DESKTOP_ACTION_MAX_MS` = 15000 (plan §7.10, §7.11) SHALL release the desktop pause and report `degraded` with detail `desktop_lock_timeout`, so the mouse is never paused forever. The status SHALL return to `ready` at the next `active` = `false`.
5. WHILE the desktop pause is active, THE Gesture_Engine SHALL continue recognition, `activate` publishing and `cursor_state` telemetry, with `locked` `true` in the telemetry.
6. THE desktop pause SHALL NOT use `ClickLock` (whose reasons are fixed by plan §7.6).

### Requirement 13: Performance and back-pressure

**User Story:** As a user, I want the cursor to feel immediate, so that gesture control is comfortable.

#### Acceptance Criteria

1. THE vision pipeline (tracker, recognizer, cursor decision) SHALL target less than 33 ms per frame, measured per frame, with a rolling fps value reported in `cursor_state.fps`.
2. WHEN processing is slower than the frame arrival rate, THE pipeline SHALL drop to the latest frame and discard older frames.
3. THE pipeline SHALL NOT use any unbounded queue: the frame hand-off, the relay slots and the bus publisher SHALL be bounded or single-slot.
4. THE FrameRelay (JPEG encode and send) SHALL run decoupled from recognition, so a slow relay never delays cursor control or event publishing.
5. WHEN the rolling frame time exceeds the 33 ms target for a sustained period, THE CameraManager SHALL set status `degraded` with detail `over_budget` and SHALL return to `ready` when it recovers.
6. THE publisher SHALL be safe to call from the capture thread (plan §3.10 thread-safe event bus) and SHALL NOT block on subscribers.

### Requirement 14: Dev harness

**User Story:** As a developer, I want to check the camera and gestures from a terminal before the UI exists, so that I can verify P6 without frontend work.

#### Acceptance Criteria

1. THE project SHALL provide a CLI dev harness module under `backend/devtools/` (in the plan's folder tree; described in the design; no frontend, not shipped) with sub-commands to list and test the camera, run live recognition, replay recorded fixtures, and record fixtures.
2. THE harness SHALL default to dry-run: it SHALL NOT move the real mouse unless started with an explicit arming flag.
3. THE harness SHALL print postures, published events (type, position, confidence) and `ModuleStatus` transitions, and SHALL print the measured per-frame time and fps.
4. THE harness SHALL release the camera on exit and on interrupt.
5. THE harness SHALL NOT open any network connection and SHALL NOT store frames unless the `record` sub-command is explicitly used.

### Requirement 15: Verifiability and fixtures

**User Story:** As a maintainer, I want CI to prove the gesture rules without a camera, so that regressions are caught.

#### Acceptance Criteria

1. THE test suite SHALL include recorded fixtures under `backend/tests/fixtures/frames/` for: open-hand move, pointing dwell, pinch hold, scroll, fist, no hand, two hands, and low light, each with an expected event sequence, and CI SHALL run them with no camera, no network and no Gemini.
2. THE test suite SHALL include an AT-02 (vision half) test that feeds 10,000 `move` samples through the pipeline with a fake Fusion subscriber and a fake Gemini client, and asserts that only `activate` and `click` are ever published, zero `MultimodalInput` are created and zero Gemini calls are made.
3. THE test suite SHALL include an AT-14 test showing that a pinch while `ClickLock` is held performs no OS click and publishes no `click` event, while movement still happens.
4. THE test suite SHALL include an AT-09 (gesture part) test showing that after e-stop no OS mouse action occurs, pending state is cleared, and a reset does not re-arm.
5. THE test suite SHALL include Hypothesis properties for: mapping bounds in the clamp box, mirroring and edge reachability, smoothing bounds, dead-zone, one click per pinch, click debounce spacing, dwell threshold behaviour, pointing episode length and identity, confidence in [0,1], forwarded types a subset of {`activate`, `click`}, no OS action when unarmed or locked, and handedness invariance.
6. THE test suite SHALL mock `pyautogui` and the camera so that CI never moves a real mouse or opens a real device.
7. THE test suite SHALL include episode boundary tests at episode ages 2999, 3000 and 3001 ms, and a test that a new `event_id` appears only after another 600 ms dwell (599 ms: none, 600 ms: new id).

### Requirement 16: Edge cases

**User Story:** As a user, I want predictable behaviour in odd situations, so that gesture control fails safe.

#### Acceptance Criteria

1. THE Gesture_Engine SHALL behave as specified in the design "Edge Cases" table for: no hand, multiple hands, low confidence, screen edges and corners, camera busy, camera unplugged mid-run, poor lighting and handedness, and the additional rows listed there.
2. WHEN a hand disappears during a pinch, THE Gesture_Engine SHALL end the pinch without an extra click.
3. WHEN a hand disappears during a dwell or an episode, THE Gesture_Engine SHALL end it without an extra `activate`.

### Requirement 17: Local mode only

**User Story:** As the project owner, I want the gesture engine to exist only on the local Windows machine, so that the public demo image contains no hardware code.

#### Acceptance Criteria

1. WHEN `WHISPHAND_MODE` is `demo`, THE application SHALL NOT import any module under `backend/vision/` (including `camera_route.py`), SHALL NOT start the engine, and SHALL NOT mount `/ws/camera` (plan §7.8 rule 10).
2. WHILE `WHISPHAND_MODE` is `demo`, the `gesture` entry of `GET /api/status` SHALL be `ModuleStatus` `off` with detail `demo`, produced by the status aggregator in `core/status.py` from the demo mode guard (owned by the `demo-mode` spec).
3. THE Gesture_Engine SHALL be started by the application lifespan only when `WHISPHAND_MODE` is `local`.
4. THE hardware dependencies `opencv-python`, `mediapipe` and `pyautogui` SHALL be declared only in the `local` extra of `pyproject.toml` and SHALL be imported lazily (Requirements 2.7, 7.1), so that the core install and the Docker image contain none of them.
5. THE test suite SHALL include a structural test that importing the demo-mode application graph leaves `backend.vision` absent from `sys.modules`.
