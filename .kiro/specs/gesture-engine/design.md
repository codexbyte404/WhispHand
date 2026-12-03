# Design Document

## Overview

The gesture engine (`backend/vision/`, plan Â§3.1, phase P6, Mon 23 - Tue 24 Nov 2026) converts webcam frames into two streams. It exists only in local mode (`WHISPHAND_MODE=local`). In demo mode it is never imported or started, `/ws/camera` is not mounted, and the status aggregator reports the `gesture` module as `off` with detail `demo`, driven by the demo mode guard (owned by the `demo-mode` spec).

Schedule: Mon 23 Nov builds camera, tracking, mapping, smoothing and arming, with unit and property tests only (no acceptance test). Tue 24 Nov builds the state machine, events, click lock, relay and camera route, and runs AT-02 (vision half), AT-09 (gesture part: e-stop disarms) and AT-14.

- **Cursor stream.** `move`, `scroll` and `pause` postures drive `CursorController` in-process. The UI sees only throttled `cursor_state` telemetry on `EVT_CURSOR_STATE` (at most 15 Hz). Nothing from this stream reaches Fusion, the Orchestrator or Gemini.
- **Meaningful gesture stream.** `activate` (pointing) and `click` (pinch, only when the OS click was performed) are published on `EVT_GESTURE`. `ws_hub` forwards the same events to the UI as `gesture_event` (plan Â§7.4). The engine runs before Fusion exists (P7): until then `EVT_GESTURE` has no consumer besides `ws_hub`, and Demo A (cursor, pinch click, scroll) works without Fusion.

This design restates only the needed subset of plan Â§7.2 (`GestureEvent`, `ModuleStatus`), Â§7.4 (`gesture_event`, `cursor_state`, `/ws/camera`), Â§7.6 (`ClickLock`), Â§7.9 (settings) and Â§7.10 (topics). The plan wins on any disagreement.

Design decisions:

| Decision | Reason |
|---|---|
| Recognition runs on landmark data. Pure functions for mapping, smoothing, posture classification | Deterministic Hypothesis tests with no camera (R5, plan Â§11.2). |
| The OS mouse is behind an `OsMouse` adapter (PyAutoGUI inside, imported lazily after DPI awareness is verified through `core/dpi.py`) | Plan Â§9.4 step 1 requires DPI awareness before PyAutoGUI import. CI injects a fake. |
| `cv2` and `mediapipe` are imported lazily inside `start()` and the first tracker call | They live in the `local` extra (plan Â§6); importing `backend.vision` needs no hardware package. |
| Arming, `ClickLock`, desktop pause and e-stop are checked by one `ControlGate`, once per frame, and again right before an OS action | One place to test AT-14 and AT-09. |
| A click decision is made once at pinch onset | Prevents a delayed click when a lock is released during a held pinch. |
| Single-slot "latest frame" hand-offs | Drop to latest frame, no unbounded queue. |
| Pinch distance is normalised by hand size (wrist landmark 0 to middle MCP landmark 9) | Threshold works at any distance from the camera. |
| Cursor targets are clamped to [2, w-3] x [2, h-3]; PyAutoGUI fail-safe stays enabled | Plan Â§13.1: normal use never targets a fail-safe corner; the exception is still caught. |
| One pointing episode = one `event_id`, at most 3000 ms, new episode after a fresh 600 ms dwell | Plan Â§2.2: bounds the event rate and makes "one command per pointing" decidable by Fusion. |
| Settings, locks and e-stop reach the engine only through bus events, with one initial read of the settings at start | Plan Â§7.10; no polling of foreign state, no private channel. |

### Non-goals

Intent parsing, task planning, tool execution, screen-target resolution (execution-layer), session verification logic (security-permissions), the frontend `CameraPanel` (frontend-experience), Fusion pairing (multimodal-fusion), multi-hand, multi-monitor and gaze.

## Architecture

```mermaid
flowchart LR
  CAM[Webcam] --> CM[CameraManager<br/>capture thread]
  CM -->|latest-frame slot| REC[Recognition worker]
  CM -->|latest-frame slot| REL[FrameRelay<br/>encode thread]
  REC --> HT[HandTracker]
  HT --> GR[GestureRecognizer]
  GR -->|cursor samples| CC[CursorController]
  CC --> GATE{ControlGate<br/>armed, ClickLock, desktop pause, e-stop}
  GATE -->|allowed| OS[OsMouse adapter<br/>PyAutoGUI]
  GR -->|activate, click candidates| PUB[GesturePublisher]
  CC -->|click performed| PUB
  GR -->|telemetry| TEL[cursor_state throttle 15 Hz]
  PUB -->|activate, click only| BUS[(Event bus)]
  TEL -->|EVT_CURSOR_STATE| BUS
  BUS -->|EVT_GESTURE| FUS[Fusion - P7, no consumer before]
  BUS -->|EVT_GESTURE, EVT_CURSOR_STATE, EVT_MODULE_STATUS| HUB[ws_hub]
  HUB -->|gesture_event, cursor_state, system_status| UI[Dashboard UI]
  REL -->|JPEG â‰¤15 fps| CR[camera_route /ws/camera<br/>dashboard sinks only]
  CR --> UI
  SEC[Security events: EVT_CLICK_LOCK_CHANGED, EVT_SETTINGS_CHANGED, EVT_ESTOP] -.subscribe.-> GATE
  EXE[Execution: EVT_DESKTOP_ACTION] -.subscribe.-> GATE
```

Threads:

| Thread | Work | Hand-off |
|---|---|---|
| Capture | `cv2.VideoCapture.read()`, write latest frame | single slot, overwrite |
| Recognition | tracker, recognizer, cursor decision, OS call, publish | reads the slot, skips if no new frame |
| Relay | skeleton overlay, JPEG encode, per-sink send, only if a sink exists | single slot per sink |

The bus publish call is thread-safe from the recognition thread (plan Â§3.10) and never blocks on subscribers. Bus callbacks for subscribed topics (settings, lock, e-stop, desktop action) write thread-safe atomic fields read by the recognition thread; they never run recognition work.

### Event bus wiring (plan Â§7.10 topics only)

| Topic constant | Use | Rule |
|---|---|---|
| `EVT_GESTURE` | publish `GestureEvent` | `activate`, `click` only; `hand_landmarks=None`, `session_id=None` |
| `EVT_CURSOR_STATE` | publish `{x, y, state, armed, locked, fps}` | at most 15 Hz; dropped samples are not queued |
| `EVT_MODULE_STATUS` | publish `{module: "gesture", ModuleStatus}` (the camera and vision state is part of this one `gesture` status) | on every change. The status aggregator and `ws_hub` send the full `system_status`; this module sends no other status message |
| `EVT_ACTIVITY` | publish one notice per status change | `kind` `system` or `error`; no frame or landmark data |
| `EVT_CLICK_LOCK_CHANGED` | subscribe `{locked, reasons}` | updates the `locked` telemetry cache; the click path additionally reads `ClickLock.locked` directly |
| `EVT_SETTINGS_CHANGED` | subscribe `{key, value}` | `camera_enabled` starts/stops the camera; `gesture_control_armed` updates the armed flag (false clears the pending pinch). Other keys ignored |
| `EVT_ESTOP` | subscribe `{engaged, source, since}` | engaged: no OS actions, clear state, status `locked`/`estop`; released: status back, armed unchanged |
| `EVT_DESKTOP_ACTION` | subscribe `{active: bool, task_id: str\|None}` | `active=true` starts the desktop pause and the `DESKTOP_ACTION_MAX_MS` watchdog; `false` clears it |

Initial values (plan X12): at start the engine reads `camera_enabled` and `gesture_control_armed` once with `Settings.get(key)`; later changes arrive only on `EVT_SETTINGS_CHANGED`. The cached armed flag defaults to `false` until that read succeeds.

Local owner key (plan X17): in local mode every gesture event, bus payload and status from this module carries `session_id = None`. No real session id exists in local gesture events; only demo mode stamps session ids, and the engine does not run there.

### Pointing episode and posture state machine

```mermaid
stateDiagram-v2
  [*] --> pause
  pause --> move: index extended, conf ok, held N frames
  move --> pause: fist or no hand
  move --> scroll: index+middle extended, held N frames
  scroll --> move: index only, held N frames
  scroll --> pause: fist or no hand
  move --> click: pinch below threshold
  click --> move: pinch above threshold+hysteresis
  click --> pause: no hand (pinch ends, no extra click)
  move --> episode: stable â‰¤40 px for 600 ms, conf â‰¥0.7 (new event_id, first emit)
  episode --> episode: refresh every 500 ms, same event_id, age â‰¤3000 ms
  episode --> redwell: age >3000 ms and still pointing (re-anchor, no emit)
  redwell --> episode: stable â‰¤40 px for another 600 ms (NEW event_id, first emit)
  episode --> move: drift >40 px, pinch, posture change, conf <0.7
  redwell --> move: drift >40 px, pinch, posture change, conf <0.7
  episode --> pause: no hand or fist
  redwell --> pause: no hand or fist
```

`episode` and `redwell` are sub-states of `move` (dwell tracking). The cursor keeps following landmark 8 while they run.

Episode pseudocode (all times in ms, `now` from the injected clock):

```
on posture == move and conf >= 0.7 and dist(pos, anchor) <= 40:
    state "dwell":    if now - t_start >= POINT_DWELL_MS (600):
                          event_id = new uuid4 hex; t_done = now; t_first = now; last_emit = now
                          emit(first); state = "episode"
    state "episode":  age = now - t_first
                      if age > EPISODE_MAX_MS (3000):
                          anchor = pos; t_start = now; event_id = None; state = "dwell"     # re-dwell, no emit
                      elif now - last_emit >= POINT_REFRESH_MS (500):
                          emit(refresh, same event_id, timestamp = t_done); last_emit = now
on any end condition (drift > 40, posture change, pinch, no hand, conf < 0.7):
    reset anchor, t_start, event_id; state = "idle"
```

Boundary semantics (tested with a 1 ms fake clock): at age 2999 and 3000 a due refresh is published (the 3000 ms refresh is the last of the episode: emissions at 0, 500, ..., 3000, so 7 events, still at most 2 per second); at age 3001 the episode ends with no emission and the re-dwell starts at that frame's time; the next `activate` appears 600 ms after that frame (599 ms: none, 600 ms: new `event_id`). A dwell that is interrupted anywhere resets, as before.

### Click sequence (AT-14 path)

```mermaid
sequenceDiagram
  participant GR as GestureRecognizer
  participant CC as CursorController
  participant G as ControlGate
  participant CL as ClickLock (security)
  participant OS as OsMouse
  participant P as GesturePublisher
  GR->>CC: pinch onset (conf, t0)
  CC->>G: may_click()
  G->>CL: locked?
  CL-->>G: true (confirmation_pending)
  G-->>CC: deny
  CC-->>GR: suppressed (no OS call)
  Note over P: nothing published (suppressed click is not forwarded)
  GR->>CC: pinch onset (ClickLock free)
  CC->>G: may_click()
  G-->>CC: allow
  CC->>OS: click(x, y)
  OS-->>CC: ok
  CC->>P: click performed (t0, x, y, conf)
  P->>P: publish GestureEvent(click) on EVT_GESTURE
```

## Components and Interfaces

Pseudo-signatures only. Names with a plan reference are from the plan. Other names are internal to `backend/vision/`.

### `camera_manager.py`: `CameraManager`

```
start() / stop()                      # idempotent; driven by EVT_SETTINGS_CHANGED camera_enabled and app lifespan (local mode only)
status() -> ModuleStatus              # plan Â§7.2; published on EVT_MODULE_STATUS with module="gesture"
latest_frame() -> Frame | None        # read-only view for the recognition worker
frame_relay: FrameRelay

FrameSource (protocol)                # CvFrameSource (cv2, imported lazily), ReplayFrameSource (fixtures), FakeFrameSource (tests)
  open(index) -> None | raises CameraOpenError(reason)
  read() -> Frame | None              # None = failed read
  release()

FrameRelay
  register_sink(sink) / unregister_sink(sink)   # called by camera_route after auth + ws_hub.is_subscribed(session_id, "camera")
  offer(frame, hand_result)                     # no-op when no sinks; â‰¤15 fps; encodes JPEG with skeleton overlay
```

Lifecycle pseudocode:

```
start():  if running: return
          status = starting
          try: source.open(CAMERA_INDEX) except reason: status = error(reason); return
          spawn capture, recognition, relay threads; status = ready on first frame
loop():   frame = source.read()
          if frame is None: fails += 1; if fails >= CAMERA_READ_FAIL_LIMIT: release; status = error(camera_unplugged); schedule bounded reopen
          else: fails = 0; slot.put(frame)        # overwrite = drop to latest
stop():   signal threads, join, source.release(), status = off(camera_disabled)
```

Reason mapping: `open()` fails because another process holds the device â†’ `camera_busy`; OS denies access â†’ `camera_permission_denied`; any other open failure â†’ `camera_open_failed`.

### `camera_route.py`: the `/ws/camera` handler (owned by this spec)

Local mode only; mounted by the application when the engine is started; never imported in demo mode. The file is listed in the plan folder tree (Â§5) and owned by this spec (Â§3.10, X12). `ws_hub` is the only sender of `/ws/events` messages; this binary route is the documented exception and carries JPEG frames only.

```
@route /ws/camera
  1. Handshake through security's dependency: valid session cookie, allowed Origin and Host.
     Role must be "dashboard": overlay or demo -> reject the handshake with HTTP 403 forbidden (plan Â§7.3).
  2. Client must send hello {csrf_token, role} within 3 s, else close 4401 (plan Â§7.4).
  3. Create a Sink (single-slot latest frame). Register it with FrameRelay only while
     ws_hub.is_subscribed(session_id, "camera") is true (plan Â§3.10, X12). Unregister on unsubscribe,
     session end, socket close or send error.
  4. Writer loop: take the latest JPEG from the slot, send binary, never await more than one frame, drop on slow send.
```

Frames are sent only to this local socket. No other route, topic or log receives frame bytes.

### `hand_tracker.py`: `HandTracker`

```
process(frame) -> HandResult
HandResult: landmarks: list[(x,y,z)] (21, x,y in [0,1]) | empty, handedness: str|None,
            detection_confidence: float [0,1], timestamp: float          # internal, never leaves vision/
draw_overlay(frame_copy, hand_result) -> frame_copy                       # relay path only
```

Wraps MediaPipe Hands (imported lazily) with `max_num_hands=1`; if MediaPipe still reports several, take index 0. A result with detection confidence below `MIN_DETECTION_CONFIDENCE` becomes empty. Exceptions per frame are caught and counted.

### `gesture_recognizer.py`: `GestureRecognizer`

```
update(hand: HandResult, cursor_xy: (int,int)|None, now: float) -> RecognizerOutput
RecognizerOutput:
  posture: "pause"|"move"|"scroll"|"click"        # one per frame
  scroll_delta: float                              # signed, normalised vertical motion, 0 outside scroll
  pinch_onset: PinchOnset | None                   # set only on the onset frame (conf, timestamp)
  activate: ActivateEmit | None                    # first emit or refresh (event_id, dwell_ms, conf, timestamp)
  confidence: float [0,1]
```

Posture classification (landmark indices, handedness-independent):

```
extended(finger) = dist(tip, wrist0) > dist(pip, wrist0) * 1.0     # index 8/6, middle 12/10, ring 16/14, pinky 20/18
size = dist(landmark0, landmark9)                                  # hand size
pinch_d = dist(landmark4, landmark8) / size
pinch state: press when pinch_d < PINCH_DISTANCE_THRESHOLD;
             release when pinch_d > PINCH_DISTANCE_THRESHOLD + PINCH_HYSTERESIS
posture = click   if pinch active
        = scroll  if extended(index) and extended(middle) and not extended(ring) and not extended(pinky)
        = move    if extended(index) and not extended(middle)
        = pause   otherwise (fist, open palm without index-only shape, no hand)
```

Only landmark geometry relative to the wrist is used, so it does not need the handedness label and it is symmetric under horizontal mirroring. Dwell and episode logic: see "Pointing episode" above.

Confidence:

```
click_conf    = clamp(detection_conf * pinch_certainty, 0, 1)    # pinch_certainty = clamp((T+H - d) / H, 0, 1), T=threshold, H=hysteresis; 1 when d <= T
activate_conf = clamp(mean_detection_conf_over_dwell * (1 - max_drift_px / 40), 0, 1)
other postures: clamp(detection_conf, 0, 1)
```

Position source for `activate` and `click` is the smoothed, clamped cursor position computed by `CursorController`, even when OS control is not allowed, so it is always a physical pixel inside the clamp box.

### `cursor_controller.py`: `CursorController`

```
CursorController(screen: (w,h), os_mouse: OsMouse, gate: ControlGate, cfg)
map_and_smooth(landmark8: (x_n, y_n)) -> (x, y)         # pure part, always runs, also when not allowed
apply_move(x, y) -> bool                                # OS call only if gate.may_move()
apply_scroll(delta) -> bool                             # OS call only if gate.may_move()
try_click(x, y) -> bool                                 # gate.may_click() immediately before the OS call; True only if performed

OsMouse (protocol): move_to(x,y), click(x,y), scroll(n)    # PyAutoGUI impl; FailSafeException caught inside, returns False
```

Mapping (pure, physical pixels, clamp box):

```
xm = 1 - x_n                                   # horizontal mirroring
u  = clamp((xm  - inset) / (1 - 2*inset), 0, 1)    # active region, inset default 0.10 per side
v  = clamp((y_n - inset) / (1 - 2*inset), 0, 1)
raw = (2 + round(u * (w-5)), 2 + round(v * (h-5)))   # lands in [2, w-3] x [2, h-3]
if first sample: out = raw
elif dist(raw, prev) < DEAD_ZONE_PX: out = prev         # dead-zone
else: out = (alpha*raw + (1-alpha)*prev), then round
out = clamp(out, [2, w-3] x [2, h-3])
```

Notes:
- `w`, `h` come from the primary monitor in physical pixels after the process is DPI aware (`core/dpi.py`, applied by the scaffold at process start). `CursorController` verifies the awareness at init, imports PyAutoGUI lazily after that check, and sets `pyautogui.PAUSE = 0`.
- Corner decision (plan Â§13.1): the clamp box keeps all four corner pixels untargetable by normal use. The PyAutoGUI fail-safe stays enabled, so a user who drives the real mouse to a corner still gets the standard abort path; `FailSafeException` is caught in `OsMouse`, the action returns `False`, it is logged locally, and the loop continues.
- The clamp box needs a screen of at least 6 x 6 px. A smaller reported size disables OS control and is logged locally. Real monitors are far larger.
- Scroll: `clicks = clamp(round(SCROLL_GAIN * scroll_delta), -SCROLL_MAX_CLICKS, SCROLL_MAX_CLICKS)`, default max 10.

### `ControlGate` (in `cursor_controller.py`)

```
cached (updated by bus callbacks, thread-safe):
  armed            <- EVT_SETTINGS_CHANGED gesture_control_armed (initial Settings.get at start, default false)
  click_lock_hint  <- EVT_CLICK_LOCK_CHANGED (telemetry only)
  desktop_pause    <- EVT_DESKTOP_ACTION active, with DESKTOP_ACTION_MAX_MS (15000) watchdog
  estop            <- EVT_ESTOP engaged
direct read (authoritative): ClickLock.locked, immediately before each OS click
may_move()  = armed and not desktop_pause and not estop and os_control_available   # ClickLock does not block movement
may_click() = may_move() and not ClickLock.locked
```

`os_control_available` is false when status is `dpi_unaware`. `ControlGate` never writes settings or `ClickLock`. On `estop` engaged or `armed` false it clears pending pinch and dwell state in the recognizer.

### Desktop pause

`EVT_DESKTOP_ACTION {active: bool, task_id: str|None}` is published by the execution desktop helpers around desktop actions (plan Â§7.10); execution publishes `active=false` in a `finally` block. While `active` is true the engine pauses OS mouse control (no movement, click or scroll) and telemetry shows `locked=true`. The pause is released by `active=false`, by e-stop, or by the watchdog `DESKTOP_ACTION_MAX_MS = 15000`: vision clears the pause after that time (status `degraded`, detail `desktop_lock_timeout`, back to `ready` at the next `active=false`). The engine tracks one boolean and does not use `task_id`. No REST route or WebSocket message type is added.

### `GesturePublisher`

```
publish_activate(emit) / publish_click(performed_click)      # build GestureEvent, validate, bus.publish(EVT_GESTURE, event)
publish_cursor_state(x, y, state, armed, locked, fps)        # EVT_CURSOR_STATE, throttled to CURSOR_STATE_MAX_HZ = 15, drops extra samples
publish_status(ModuleStatus)                                 # EVT_MODULE_STATUS {module: "gesture", ...} and one EVT_ACTIVITY
```

Invariants enforced in code (and asserted by tests):

1. `event.type in {"activate", "click"}` for `EVT_GESTURE`, else `ForbiddenGestureType` and nothing is published.
2. `event.hand_landmarks is None` and `event.session_id is None`.
3. `0 <= confidence <= 1`; `position` inside the clamp box; `click.confidence >= 0.8`; `activate.confidence >= 0.7`.
4. `click` is created only from a `try_click(...) == True` result.

### Application wiring (local mode only)

The app lifespan constructs `VisionService` and mounts `camera_route` only when `WHISPHAND_MODE=local`. In demo mode neither is imported. The structural test asserts that the demo application graph leaves `backend.vision` out of `sys.modules`.

### Dev harness: `backend/devtools/gesture_cli.py` (description only)

Run as `uv run python -m backend.devtools.gesture_cli <command>` in the style of a small argparse CLI. It lives in `backend/devtools/` (plan Â§5), is not shipped, and opens no network port.

| Command | Behaviour |
|---|---|
| `camera-check [--index N]` | Lists indices that open, reports resolution and measured fps for 3 s, prints the resulting `ModuleStatus`, releases the camera. |
| `live [--arm] [--preview] [--seconds N]` | Runs the real pipeline. Dry-run by default: OS calls go to a printing fake `OsMouse`. `--arm` uses the real mouse and still honours the gate. `--preview` shows a local OpenCV window with the skeleton. Prints posture, published events, status transitions, per-frame ms and fps. |
| `replay <fixture>` | Feeds a recorded fixture through tracker/recognizer or landmark-only recognizer with a fake `OsMouse` and prints the event sequence (used in CI too). |
| `record <name> [--seconds N]` | Writes frames (downscaled) and the derived landmark sequence to `backend/tests/fixtures/frames/`. Explicit command only. Keep the face out of frame. |

The harness uses the same `CameraManager`, `FrameSource`, `OsMouse` and publisher classes as the app, with an in-memory bus.

## Data Models

Owned elsewhere (restated, do not redefine): `GestureEvent` (`fusion/models.py`, created data-only in P1, plan Â§7.2) and `ModuleStatus` (`core/types.py`, plan Â§7.2). This spec imports them. Internal models stay inside `backend/vision/`.

```
Published payloads
  activate  -> GestureEvent(type="activate", position=smoothed clamped cursor px, timestamp=t_done (episode start), dwell_ms=ms,
                            hand_landmarks=None, session_id=None)
  click     -> GestureEvent(type="click", position=cursor px at click, timestamp=pinch onset, dwell_ms=None,
                            hand_landmarks=None, session_id=None)
  cursor_state (plan Â§7.4) payload {x, y, state, armed, locked, fps}
  gesture_event (plan Â§7.4): ws_hub forwards the GestureEvent above

Internal (vision/ only)
  HandResult, RecognizerOutput, PinchOnset, ActivateEmit, CursorSample, Frame, Sink
  VisionConfig                       # tunables below
```

**Interim design decision (G5): `cursor_state.state` values.** This is a decision of this spec, not a plan gap. The plan leaves the values open, so this spec defines the closed set `pause | move | scroll | click | activate`: the current posture name, or `activate` while a pointing episode is emitting. `armed` and `locked` are separate booleans (`locked` = ClickLock held OR desktop pause OR e-stop). Telemetry is published only while the camera runs and a position exists. The frontend treats an unknown `state` token as plain text.

**Interim design decision (G5): `ModuleStatus.detail` tokens for the `gesture` module.** Also a decision of this spec. The closed set below is used, with the state each token appears under. The frontend treats unknown tokens as plain text:

| Token | State | Meaning |
|---|---|---|
| `camera_disabled` | `off` | `camera_enabled` is false |
| `demo` | `off` | demo mode; reported by the status aggregator from the demo mode guard (`demo-mode` spec), not by this module |
| `camera_busy` | `error` | another process holds the camera |
| `camera_unplugged` | `error` | consecutive failed reads |
| `camera_open_failed` | `error` | any other open failure |
| `camera_permission_denied` | `error` | OS denied access |
| `dpi_unaware` | `error` | process not per-monitor DPI aware; OS control disabled, recognition continues |
| `tracker_failed` | `degraded` | repeated MediaPipe exceptions |
| `over_budget` | `degraded` | rolling frame time above 33 ms |
| `desktop_lock_timeout` | `degraded` | desktop pause watchdog fired |
| `estop` | `locked` | e-stop engaged |

`detail` is `None` for `starting` and `ready`. `frontend-experience` must treat unknown tokens as plain text; adding a token later is a change to this spec only, with no plan change.

Constants from the plan (fixed): `POINT_STABILITY_RADIUS_PX = 40`, `POINT_DWELL_MS = 600`, activate confidence >= 0.7, refresh 500 ms (max 2 events/s), episode length 3000 ms, click confidence >= 0.8, click debounce 400 ms, `cursor_state` <= 15 Hz, `/ws/camera` <= 15 fps, active-region inset default 10% each side, clamp box [2, w-3] x [2, h-3], frame target < 33 ms. Names `CURSOR_STATE_MAX_HZ`, `CAMERA_RELAY_MAX_FPS`, `POINT_REFRESH_MS`, `EPISODE_MAX_MS`, `CLICK_MIN_CONFIDENCE`, `CLICK_DEBOUNCE_MS`, `POINT_MIN_CONFIDENCE`, `ACTIVE_REGION_INSET`, `CLAMP_MARGIN_PX` (2) are spec-local names for those plan numbers.

### Tunables and calibration (task 1.1)

The plan sets no value for the following. The starting values below are used first and then calibrated on the demo machine; final values go into `config.py` and `docs/kiro-usage.md`.

| Name | Meaning | Starting value |
|---|---|---|
| `CAMERA_INDEX` | Webcam index | 0 |
| `MIN_DETECTION_CONFIDENCE` | Below this, treat as no hand | 0.6 |
| `PINCH_DISTANCE_THRESHOLD` | Press level, thumb-index distance / hand size | 0.25 |
| `PINCH_HYSTERESIS` | Release margin (release above 0.33) | 0.08 |
| `SMOOTHING_ALPHA` | EMA alpha in (0, 1] | 0.35 |
| `DEAD_ZONE_PX` | Dead-zone radius, physical pixels at the demo screen | 6 |
| `POSTURE_HOLD_FRAMES` | Consecutive frames to confirm a posture change | 3 |
| `SCROLL_GAIN` | Scroll clicks per unit normalised vertical motion per frame | 100 |
| `SCROLL_MAX_CLICKS` | Scroll bound per call | 10 |
| `CAMERA_READ_FAIL_LIMIT` | Consecutive failed reads that mean unplugged | 30 (about 1 s at 30 fps) |
| `CAMERA_REOPEN_ATTEMPTS`, `CAMERA_REOPEN_BACKOFF_S` | Bounded reopen | 5 attempts, 1 s doubling to 8 s |
| `OVER_BUDGET_WINDOW_S` | Sustained window before `degraded: over_budget` | 3 |
| `DESKTOP_ACTION_MAX_MS` | Desktop pause watchdog (plan Â§7.12 value, not tunable here) | 15000 |

Calibration procedure on the demo machine (about 30 minutes on Mon 23 Nov, done with the dev harness in dry-run, then armed):

1. `camera-check`: confirm index, resolution and at least 25 fps; note the per-frame ms with the tracker on.
2. Pinch: with `live --preview`, record the printed normalised pinch distance for 20 deliberate pinches and 20 relaxed open hands at arm's length and close. Set `PINCH_DISTANCE_THRESHOLD` between the two clusters (about 25% above the pinch median), and `PINCH_HYSTERESIS` to the gap that gives no chatter when holding a pinch for 3 s.
3. Cursor: with `live --arm`, trace the screen edges and corners. Raise or lower `ACTIVE_REGION_INSET` if an edge needs the hand out of view. Tune `SMOOTHING_ALPHA` (0.2 to 0.5): lowest value that still feels immediate. Set `DEAD_ZONE_PX` just above the tremor seen while holding still for 5 s (4 to 10 px).
4. Posture hold: raise `POSTURE_HOLD_FRAMES` (2 to 4) until no flicker over 30 s of normal use.
5. Scroll: scroll a long page; choose `SCROLL_GAIN` so a comfortable hand sweep scrolls about one screen; keep the bound at 10.
6. Camera retry: unplug and replug once; confirm `error`/`camera_unplugged` then recovery within the backoff schedule.
7. Pointing: hold still on 10 targets; confirm `activate` fires at 600 ms and does not fire while moving.

Record the measured values, fps and ms per frame in `docs/kiro-usage.md`.

## Correctness Properties

*A property is a statement that must hold for all valid inputs. Each is verified by a Hypothesis test (or an equivalent model-based test) in `backend/tests/test_properties.py` and `test_gesture_*.py`.*

### Property 1: Mapping bounds
For any normalised landmark `(x_n, y_n)` in [0,1]Â², any screen size with `w, h >= 6` and any inset in [0, 0.45], the mapped coordinate satisfies `2 <= x <= w-3` and `2 <= y <= h-3`, and values are integers. No output equals a screen corner pixel.
**Validates: Requirements 7.3, 7.6**

### Property 2: Mirroring and edge reachability
For `x1 < x2`, the mapped `X(x1) >= X(x2)` (mirrored, monotone). For `x_n <= inset` (mirrored side) the output is `w-3`, and for `x_n >= 1-inset` it is `2` (same for y with `h-3` and `2`), so each screen edge is reachable with the hand still inside the camera view.
**Validates: Requirements 7.2, 7.3, 7.6**

### Property 3: Smoothing bounds
For any sequence of raw targets inside the clamp box and any alpha in (0, 1], each smoothed output lies between the previous output and the raw target on each axis (convex combination before rounding) and inside the clamp box after rounding and clamping.
**Validates: Requirements 7.4, 7.6**

### Property 4: Dead-zone
For any previous output and any raw target at distance `< DEAD_ZONE_PX`, the new output equals the previous output (zero displacement). For targets at distance `>= DEAD_ZONE_PX`, the output moves toward the target.
**Validates: Requirements 7.5**

### Property 5: One click per pinch
For any sequence of pinch distances and times, each maximal press-to-release run produces at most one click decision, and at most one `click` event, regardless of jitter inside the hysteresis band.
**Validates: Requirements 9.2, 9.6**

### Property 6: Click debounce and confidence gate
For any sequence of pinches, two published `click` events are at least 400 ms apart (by onset timestamp), and every published `click` has `confidence >= 0.8`.
**Validates: Requirements 9.1, 9.4**

### Property 7: Dwell threshold behaviour
For any position-and-time sequence in the `move` posture with confidence >= 0.7: no `activate` is emitted before 600 ms of stability within a 40 px radius; one is emitted at the first sample at or after 600 ms; any sample beyond 40 px from the anchor resets the dwell; and a confidence below 0.7 never emits.
**Validates: Requirements 6.5, 8.1, 8.6**

### Property 8: Episode identity and rate
Within one pointing episode all emits carry the same `event_id` and the same `timestamp` (dwell completion), consecutive emits are at least 500 ms apart (at most 2 per second), and after the episode ends by interruption the next dwell has a different `event_id`.
**Validates: Requirements 8.2, 8.3, 8.6**

### Property 9: Confidence range
For any landmark input, every confidence the engine computes or publishes is within [0.0, 1.0], and `activate >= 0.7`, `click >= 0.8` for published events.
**Validates: Requirements 6.7, 8.1, 9.1**

### Property 10: Forwarded types and payload
For any stream of recognizer outputs (including 10,000 `move` samples), every event on `EVT_GESTURE` has `type` in {`activate`, `click`}, `hand_landmarks is None`, `session_id is None`, and `position` is inside the clamp box. Zero `move`, `scroll` or `pause` events are published, and no `MultimodalInput` or Gemini call results (AT-02, vision half).
**Validates: Requirements 1.1, 1.2, 1.5, 1.7, 15.2**

### Property 11: No OS action without permission
For any interleaving of arming, `ClickLock`, desktop pause and e-stop changes with input frames, the `OsMouse` fake receives a move or scroll only when armed, not paused and not e-stopped, and a click only when additionally `ClickLock` is free at the decision time. A click that was not performed is never published.
**Validates: Requirements 7.10, 9.3, 9.5, 10.2, 11.1, 12.2, 11.3**

### Property 12: Click decision is final per pinch
If a pinch onset is suppressed, releasing `ClickLock` while the pinch is still held never produces a click for that pinch.
**Validates: Requirements 9.7**

### Property 13: Pointing is independent of arming
For any arming and lock state with the camera enabled, a qualifying dwell still publishes `activate`, and no OS call is made for `activate`.
**Validates: Requirements 8.7, 8.8, 10.3**

### Property 14: Handedness and mirror invariance
For any landmark set, the posture is identical for the set and its horizontal mirror, and does not depend on the handedness label.
**Validates: Requirements 5.5, 6.1, 6.3**

### Property 15: Telemetry rate
For any sequence of frame timestamps, `cursor_state` publications are spaced at least 1/15 s apart, and the publisher queue never exceeds one pending item.
**Validates: Requirements 1.3, 13.3**

### Property 16: Bounded hand-off
For any producer and consumer speed ratio, the latest-frame slot never holds more than one frame, and the consumer always receives the newest frame written so far.
**Validates: Requirements 13.2, 13.3**

### Property 17: E-stop disarms
After `EVT_ESTOP` with `engaged=true`, the next processed frame performs no OS action, pending pinch and dwell state is cleared, and after e-stop reset (arming still false) no OS action occurs until the armed flag is set true by an `EVT_SETTINGS_CHANGED` from the dashboard path.
**Validates: Requirements 11.3, 11.4, 10.5**

### Property 18: Episode length and renewal
For any continuous stable pointing hold with confidence >= 0.7: refreshes are published while the episode age is at most 3000 ms (inclusive) and never at 3001 ms or later; the first `activate` of the next episode appears exactly 600 ms after the re-anchor frame, never earlier, and carries a new `event_id`; the number of `activate` events in any 1000 ms window is at most 2 (plus the episode's boundary emit at an exact 500 ms multiple).
**Validates: Requirements 8.3, 8.4, 8.5, 15.7**

## Error Handling

| Situation | Behaviour | Status |
|---|---|---|
| Camera busy | Release partial handle, no crash | `error` / `camera_busy` |
| Camera open failed | Same | `error` / `camera_open_failed` |
| Camera permission denied | Same | `error` / `camera_permission_denied` |
| Camera unplugged mid-run | After `CAMERA_READ_FAIL_LIMIT` failed reads: release, clear pending state, bounded reopen with backoff | `error` / `camera_unplugged`, back to `ready` on recovery |
| Tracker exception | Skip frame, count | `degraded` / `tracker_failed` after repeated failures |
| Over budget | Keep dropping to latest frame | `degraded` / `over_budget`, back to `ready` on recovery |
| Not DPI aware | No OS actions, recognition continues | `error` / `dpi_unaware` |
| `FailSafeException` | Caught in `OsMouse`, action skipped, local log only | unchanged |
| Other PyAutoGUI error | Action returns `False`, no `click` event | unchanged |
| E-stop engaged | No OS actions, clear state | `locked` / `estop` |
| `EVT_DESKTOP_ACTION` `active` never cleared | Watchdog releases the desktop pause | `degraded` / `desktop_lock_timeout` |
| Publisher invariant violated | Raise internally, drop the event, count it | unchanged |
| `/ws/camera` handshake fails or role is not `dashboard` | 403 (role) or close 4401 (auth, hello) | unchanged |
| `/ws/camera` sink slow or gone | Drop frames, unregister dead sink | unchanged |
| Demo mode | Engine never imported; aggregator reports it | `off` / `demo` |

Every status change publishes one `EVT_ACTIVITY` event with no frame, landmark or transcript data. Error details use the closed reason tokens, never raw exception text. Exceptions are logged locally without frame data.

### Edge Cases

| Case | Expected behaviour |
|---|---|
| No hand | Empty `HandResult`, posture `pause`, no OS move, dwell and pinch cleared, no events |
| Multiple hands | First hand only, others discarded, no error |
| Low confidence (detection below minimum, or activate below 0.7 / click below 0.8) | Below minimum: treated as no hand. Activate/click gates: no event, pinch stays rejected until release |
| Hand at frame edge or leaves the frame | Edge landmarks clamp to the active region ends, cursor reaches the clamp-box edge; hand leaving = no hand |
| Screen corner | Targets are clamped to [2, w-3] x [2, h-3], so the corner pixels are not targeted; if the user drives the real mouse into a corner, `FailSafeException` is caught and the action skipped |
| Pointing held longer than 3000 ms | Episode ends at age 3001 ms, re-anchor, new `event_id` after another 600 ms dwell, then a new episode |
| Camera busy | `error` / `camera_busy`, retry only on `camera_enabled` toggle (and bounded reopen) |
| Camera unplugged mid-run | `error` / `camera_unplugged`, no OS actions, pending state cleared, bounded reopen |
| Poor or changing lighting | Detection confidence drops, hand treated as lost, posture `pause`; recovers automatically; no threshold changes at runtime |
| Left or right hand, mirrored landmarks | Same posture (handedness not used) |
| Hand lost mid-pinch | Pinch ends, no extra click |
| Hand lost mid-dwell or mid-episode | Dwell or episode ends, no extra `activate` |
| `ClickLock` taken or released while pinch held | Decision stays as taken at onset |
| `gesture_control_armed` set false while a pinch is held | Pending pinch decision cleared, no click |
| E-stop while dwell or episode in progress | Pending dwell and pinch state is cleared. Pointing is not blocked by e-stop (only OS control is), so a new full 600 ms dwell can still publish `activate`; Fusion clears its buffers on e-stop (plan Â§8.3) |
| Rapid camera toggle | `start`/`stop` idempotent, last write wins, handle always released |
| Display scaling above 100% | Coordinates are physical pixels because the process is DPI aware; otherwise `dpi_unaware` |
| Fast hand motion | Latest frame wins, EMA smooths, dead-zone ignores tremor |
| Dashboard closes while subscribed | Sink unregistered, no JPEG encoding until another subscriber exists |

## Testing Strategy

Layers (CI uses mocks and fixtures only: no camera, no network, no Gemini, no real mouse):

```mermaid
flowchart TB
  F[Recorded fixtures<br/>frames + landmark sequences] --> L1[Unit: tracker with mock MediaPipe,<br/>recognizer from landmarks, mapping,<br/>smoothing, ControlGate, publisher, camera_route]
  L1 --> L2[Property: Hypothesis<br/>Properties 1-18]
  L1 --> L3[Integration: pipeline with FakeFrameSource,<br/>fake OsMouse, in-memory bus,<br/>fake Fusion, fake Gemini]
  L3 --> AT[Acceptance: AT-02 vision half, AT-14, AT-09 gesture part]
  H[Dev harness live and replay] -.manual P6 check.-> L3
```

Mapping of required checks:

| Check | Test |
|---|---|
| AT-02 (vision half) | Feed 10,000 `move` samples (Hypothesis-generated and one fixed long run). Assert `EVT_GESTURE` recorded only `activate`/`click` (here: none), fake Fusion created zero `MultimodalInput`, fake Gemini count 0. Add a structural test: `backend/vision` imports no orchestrator, llm, mcp_server or google-genai module. The Fusion half of AT-02 is owned by `multimodal-fusion` (P7). |
| AT-14 | Hold a fake `ClickLock` (each of the three reasons). Pinch. Assert `OsMouse.click` not called, no `click` event, `move` still reaches `OsMouse`. Release lock mid-pinch: still no click. Next pinch clicks once. |
| AT-09 (gesture part) | Armed and moving. Publish `EVT_ESTOP` engaged (disarm via `EVT_SETTINGS_CHANGED` and `ClickLock(estop)`). Assert no OS calls from the next frame, state cleared, status `locked`. Publish reset: still no OS calls until armed is set true. |
| Episode boundaries | Fake 1 ms clock: ages 2999, 3000, 3001 ms; 599/600 ms re-dwell; new `event_id` after the dwell; interruption mid-episode gives a new id. |
| Corner clamp | Mapping at all four extremes returns (2, 2), (w-3, 2), (2, h-3), (w-3, h-3); a fake `OsMouse` raising `FailSafeException` is handled. |
| Bus wiring | Fake bus: settings/lock/e-stop/desktop-action events change gate decisions on the next frame; `EVT_MODULE_STATUS` payload has `module="gesture"`; only Â§7.10 topic constants appear in the module (grep test). |
| Camera route | Role `dashboard` with subscription receives frames; `overlay` and `demo` get 403; missing `hello` closes 4401; no sink means no JPEG encode; slow sink drops frames. |
| Demo mode | Import the demo application graph; assert `backend.vision` not in `sys.modules`, `/ws/camera` not mounted, status `off`/`demo`. |
| Properties | Section "Correctness Properties", Hypothesis with `max_examples` high enough for CI and a fixed seed profile for reproducibility. |
| Fixtures | `backend/tests/fixtures/frames/`: open-hand move, pointing dwell, pinch hold, scroll, fist, no hand, two hands, low light. Each has a `.npy` frame set (small, hand only, no face) and a derived landmark sequence plus expected event list. Frame-level tests run the real tracker in a smoke test; recognizer tests run on landmark sequences so they do not depend on the MediaPipe version. |
| Camera lifecycle | Fake `FrameSource`: open/release, `camera_enabled` false via event, busy, permission denied, unplug after N frames, reopen, shutdown without leaked handle. |
| Performance | Time the full per-frame path on a fixture (tracker excluded in CI, included in the manual run). Manual check on the demo machine with the harness: target < 33 ms. |
| Privacy | Structural: no HTTP/WebSocket client imports under `backend/vision/`; test that events and activity payloads contain no frame bytes or landmarks. |

Manual check (P6, not CI): run `gesture_cli camera-check`, then `live` in dry-run, then `live --arm`, and record the measured fps and ms in `docs/kiro-usage.md`.


## Interim design decisions

Plan v2.1 now covers the earlier plan gaps. They are resolved as follows:

- **`/ws/camera` handler (was G1).** `vision/camera_route.py` is in the plan folder tree (§5) and owned by this spec (§3.10, X12). `ws_hub` is the only sender of `/ws/events` messages; the camera route is the documented exception.
- **Camera subscription (was G2).** The route checks `ws_hub.is_subscribed(session_id, "camera")` and the `dashboard` role (X12).
- **Initial settings (was G3).** Initial values come from `Settings.get(key)`; changes arrive on `EVT_SETTINGS_CHANGED` (X12).
- **Desktop action (was G4).** `EVT_DESKTOP_ACTION` carries `{active: bool, task_id: str|None}`; vision pauses OS mouse control while `active` and clears the pause after `DESKTOP_ACTION_MAX_MS` = 15000 (§7.10).
- **Demo-mode status (was G6).** The `demo-mode` spec's mode guard makes the status aggregator report gesture `off`/`demo`.

One decision remains with this spec and is not a plan gap:

- **G5: `cursor_state.state` values and `ModuleStatus.detail` tokens.** The plan leaves both open. The closed sets in "Data Models" are interim design decisions of this spec. The frontend treats unknown tokens as plain text, and adding a token changes this spec only.
