# Implementation Plan: Gesture Engine

## Overview

Phase **P6** (plan §12): **Mon 23 Nov 2026 to Tue 24 Nov 2026** (schedule days 12 and 13). Prerequisites: **P1 (project-scaffold)**: config, event bus with the §7.10 topics, WS hub, `core/dpi.py`, data-only models (`GestureEvent` in `fusion/models.py`, `ModuleStatus` in `core/types.py`), root `pyproject.toml` `local` extra (X14). **P2 (security-permissions)**: `ClickLock`, `EmergencyStop`, settings store (`camera_enabled`, `gesture_control_armed`) and their bus events. If a P2 piece is missing, use the fakes defined in task 1.2 and wire the real one when it lands.

The engine runs before Fusion exists (P7). Meaningful gestures are published on `EVT_GESTURE` and have no consumer except `ws_hub` until P7. Demo A (cursor, pinch click, scroll) needs no Fusion. The engine is local mode only; it is never imported in demo mode.

Deadline context: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST; feature freeze end of Tue 1 Dec.

Acceptance tests covered, all on Tue 24 Nov: **AT-02** vision half (task 10.1; the Fusion half is in `multimodal-fusion`, P7), **AT-14** (task 10.2), **AT-09** gesture part, e-stop disarms (task 10.3). AT-23 is not covered here (owner: `frontend-experience`).

Scope: `backend/vision/{camera_manager,hand_tracker,gesture_recognizer,cursor_controller,camera_route}.py`, `backend/devtools/gesture_cli.py`, tests and fixtures. Not in scope: `CameraPanel` and any frontend file (frontend-experience).

Day split:
- **Mon 23 Nov**: camera, MediaPipe, cursor mapping, smoothing, arming. Tasks 1.1, 1.2, 2.1 to 2.4, 3.x, 4.x, 5.x, 9.1. No acceptance test runs on Monday (unit and property tests only).
- **Tue 24 Nov**: gesture state machine, pointing and click events, click-lock integration, relay, tests. Tasks 2.5, 2.6, 6.x, 7.x, 8.x, 9.2, 9.3, 10.x, 11.1. The acceptance tests run on Tuesday: AT-02 (vision half), AT-09 (gesture part: e-stop disarms) and AT-14.

## Task Dependency Graph

```mermaid
flowchart LR
  T11[1.1] --> T12[1.2]
  T11 --> T41[4.1]
  T12 --> T21[2.1] --> T22[2.2] --> T23[2.3]
  T22 --> T24[2.4] --> T25[2.5] --> T26[2.6]
  T23 --> T26
  T12 --> T31[3.1] --> T32[3.2] --> T33[3.3]
  T41 --> T42[4.2] --> T43[4.3]
  T12 --> T42
  T12 --> T51[5.1] --> T52[5.2] --> T53[5.3]
  T42 --> T53
  T12 --> T61[6.1] --> T62[6.2]
  T41 --> T62
  T62 --> T63[6.3]
  T62 --> T64[6.4]
  T63 --> T65[6.5]
  T64 --> T65
  T65 --> T66[6.6]
  T65 --> T71[7.1]
  T51 --> T71
  T71 --> T72[7.2]
  T72 --> T73[7.3]
  T42 --> T73
  T23 --> T73
  T32 --> T73
  T52 --> T73
  T73 --> T74[7.4]
  T26 --> T74
  T73 --> T81[8.1] --> T82[8.2]
  T41 --> T91[9.1]
  T65 --> T92[9.2]
  T72 --> T92
  T73 --> T93[9.3]
  T73 --> T101[10.1]
  T73 --> T102[10.2]
  T53 --> T102
  T73 --> T103[10.3]
  T53 --> T103
  T82 --> T104[10.4]
  T73 --> T104
  T74 --> T111[11.1]
  T66 --> T111
  T92 --> T111
  T93 --> T111
  T101 --> T111
  T102 --> T111
  T103 --> T111
  T104 --> T111
```

```json
{"waves":[
  {"id":0,"tasks":["1.1"]},
  {"id":1,"tasks":["1.2","4.1"]},
  {"id":2,"tasks":["2.1","3.1","4.2","5.1","6.1","9.1"]},
  {"id":3,"tasks":["2.2","3.2","4.3","5.2","6.2"]},
  {"id":4,"tasks":["2.3","2.4","3.3","5.3","6.3","6.4"]},
  {"id":5,"tasks":["2.5","6.5"]},
  {"id":6,"tasks":["2.6","6.6","7.1"]},
  {"id":7,"tasks":["7.2"]},
  {"id":8,"tasks":["7.3","9.2"]},
  {"id":9,"tasks":["7.4","8.1","9.3","10.1","10.2","10.3"]},
  {"id":10,"tasks":["8.2"]},
  {"id":11,"tasks":["10.4"]},
  {"id":12,"tasks":["11.1"]}
]}
```

## Tasks

- [ ] 1. Foundations (Mon 23 Nov)
  - [ ] 1.1 Confirm `opencv-python`, `mediapipe` and `pyautogui` are in the `local` extra of the repository-root `pyproject.toml` (plan X14; never in core dependencies; add only if P1 missed them) and add the `VisionConfig` keys from design "Data Models" to `backend/config.py`. Fixed plan values: dwell 600 ms, radius 40 px, activate confidence 0.7, refresh 500 ms, episode length 3000 ms, click confidence 0.8, debounce 400 ms, telemetry 15 Hz, relay 15 fps, inset 0.10, clamp margin 2 px. Enter the starting values for the tunables from design "Tunables and calibration", then run the calibration procedure on the demo machine (about 30 minutes, dry-run then armed) and record the chosen values in `config.py` and in `docs/kiro-usage.md`.
    - _Requirements: 6.2, 6.5, 7.3, 7.4, 7.5, 7.6, 8.1, 8.4, 9.1, 17.4_
  - [ ] 1.2 Create `backend/vision/__init__.py` (exports the four classes, imports no `pyautogui`, `cv2` or `mediapipe`) and the internal models (`HandResult`, `RecognizerOutput`, `Frame`, `VisionConfig`) inside `backend/vision/`. Import `GestureEvent` (from `fusion/models.py`) and `ModuleStatus` (from `core/types.py`); both exist from P1, do not recreate them. Add test fakes in `backend/tests/conftest.py`: `FakeClickLock`, `FakeSettingsView` (armed default false), `FakeEmergencyStop`, `FakeOsMouse`, in-memory `FakeEventBus` using the §7.10 topic constants, and a fake clock.
    - _Requirements: 1.5, 1.6, 2.7, 7.1_

- [ ] 2. Camera manager, frame relay and camera route
  - [ ] 2.1 (Mon 23 Nov) Define `FrameSource` protocol with `CvFrameSource` (OpenCV imported lazily, buffer size 1), `ReplayFrameSource` (fixtures) and `FakeFrameSource` (tests). Map open failures to `camera_busy`, `camera_permission_denied`, `camera_open_failed`.
    - _Requirements: 2.2, 2.7, 3.2, 3.3_
  - [ ] 2.2 (Mon 23 Nov) Implement `CameraManager` in `camera_manager.py`: idempotent `start`/`stop`, capture thread writing a single latest-frame slot, recognition worker reading it, handle release and thread join on disable and shutdown. Initial `camera_enabled` is read once with `Settings.get("camera_enabled")` (default true); afterwards the manager follows `EVT_SETTINGS_CHANGED` (`camera_enabled`).
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 13.2, 13.3_
  - [ ] 2.3 (Mon 23 Nov) Implement status mapping to `ModuleStatus` with the closed `detail` tokens from design "Data Models" (interim design decision G5; the frontend treats unknown tokens as plain text), published on `EVT_MODULE_STATUS` with `module="gesture"`; unplug detection after `CAMERA_READ_FAIL_LIMIT`, bounded reopen with backoff, reset of pending dwell and pinch on failure, and one `EVT_ACTIVITY` event per status change (no frame or landmark data).
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_
  - [ ] 2.4 (Mon 23 Nov) Implement `FrameRelay`: sink registry, single-slot latest frame per sink, no encode without sinks, 15 fps cap, skeleton overlay on a copy of the frame, JPEG encode on its own thread, dead-sink removal.
    - _Requirements: 4.3, 4.4, 4.6, 4.7, 13.4_
  - [ ] 2.5 (Tue 24 Nov) Implement `backend/vision/camera_route.py`, the `/ws/camera` handler owned by this spec (plan §3.10, §5, X12; the documented exception to "`ws_hub` is the only sender"): authenticate through security's session dependency (cookie, Origin, Host, `hello` with CSRF within 3 s, close 4401 on failure), refuse roles other than `dashboard` with HTTP 403 at the handshake, register a sink with `FrameRelay` only while `ws_hub.is_subscribed(session_id, "camera")` is true, unregister on unsubscribe, session end, close or send error, send binary JPEG at most 15 fps. Mount it only in local mode from the app lifespan.
    - _Requirements: 4.1, 4.2, 4.5, 4.8, 17.1_
  - [ ] 2.6 (Tue 24 Nov) Write unit tests with `FakeFrameSource` and a fake session dependency: enable and disable release the handle, idempotent start/stop, busy, permission denied, unplug then reopen, shutdown without leaked handle, status events carry `module="gesture"`, relay drops frames for a slow sink, no encode with zero sinks, route accepts `dashboard` with subscription, returns 403 for `overlay` and `demo`, closes 4401 without `hello`.
    - _Requirements: 2.1, 2.3, 2.4, 3.3, 3.4, 4.1, 4.2, 4.3, 4.4, 4.5_

- [ ] 3. Hand tracker (Mon 23 Nov)
  - [ ] 3.1 Implement `HandTracker.process` in `hand_tracker.py`: MediaPipe Hands (imported lazily), `max_num_hands=1`, first hand only, empty `HandResult` for no hand or confidence below `MIN_DETECTION_CONFIDENCE`, per-frame exception caught and counted, `tracker_failed` after repeated failures.
    - _Requirements: 2.7, 5.1, 5.2, 5.3, 5.4, 5.6_
  - [ ] 3.2 Implement `draw_overlay` for the relay copy only (never mutates the recognition frame).
    - _Requirements: 4.6_
  - [ ] 3.3 Write unit tests with a mocked MediaPipe: no hand, two hands (first only), low confidence, exception path, landmark value ranges.
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.6_

- [ ] 4. Cursor mapping and OS control (Mon 23 Nov)
  - [ ] 4.1 Implement pure mapping and smoothing functions in `cursor_controller.py`: mirroring, active-region inset (default 0.10), scaling into the clamp box [2, w-3] x [2, h-3] (so corners are never targeted), dead-zone, EMA, clamp, scroll bound.
    - _Requirements: 7.2, 7.3, 7.4, 7.5, 7.6, 7.9_
  - [ ] 4.2 Implement `OsMouse` (PyAutoGUI, imported lazily after the `core/dpi.py` awareness check, `PAUSE = 0`, fail-safe left enabled, `FailSafeException` and other errors caught, logged locally and returned as `False`) and `CursorController` (`map_and_smooth`, `apply_move`, `apply_scroll`, `try_click`). Report `dpi_unaware` and disable OS control if the process is not per-monitor DPI aware. The awareness call itself belongs to the scaffold (`core/dpi.py`, process start).
    - _Requirements: 3.7, 7.1, 7.6, 7.7, 7.8, 9.3_
  - [ ] 4.3 Write unit tests with a fake `OsMouse`: mapping corner and centre cases (the four extremes give (2,2), (w-3,2), (2,h-3), (w-3,h-3)), mirroring, edges reachable, dead-zone, EMA, `FailSafeException` handled, no `pyautogui` import at module import time.
    - _Requirements: 7.1, 7.2, 7.3, 7.5, 7.6, 7.7_

- [ ] 5. Arming, locks, e-stop and desktop pause (Mon 23 Nov)
  - [ ] 5.1 Implement `ControlGate` (`may_move`, `may_click`): cached armed, e-stop and desktop-pause flags updated thread-safely by bus callbacks, `ClickLock.locked` read directly before each OS click. It never writes settings or `ClickLock`.
    - _Requirements: 10.1, 10.2, 10.4, 11.1, 11.2_
  - [ ] 5.2 Wire the bus subscriptions, using only plan §7.10 constants: `EVT_SETTINGS_CHANGED` (`camera_enabled`, `gesture_control_armed`; false clears the pending pinch), `EVT_CLICK_LOCK_CHANGED` (telemetry `locked`), `EVT_ESTOP` (engaged: `locked`/`estop`, clear pending state, no OS actions, no re-arm on reset), `EVT_DESKTOP_ACTION` (payload `{active: bool, task_id: str|None}`; `active` starts the desktop pause, release on `false`, on e-stop and, as watchdog, after `DESKTOP_ACTION_MAX_MS` = 15000 with `degraded`/`desktop_lock_timeout`). Read the initial values once with `Settings.get("gesture_control_armed")` and `Settings.get("camera_enabled")` (X12), armed default false until the read succeeds.
    - _Requirements: 10.1, 10.5, 11.2, 11.3, 11.4, 12.1, 12.2, 12.3, 12.4, 12.5, 12.6_
  - [ ] 5.3 Write unit tests: unarmed no OS action, armed with `ClickLock` for each reason (move allowed, click denied), desktop pause blocks all OS actions, watchdog, e-stop clears state, reset does not re-arm, the next frame sees an event-delivered change, no topic other than the §7.10 constants is used.
    - _Requirements: 10.2, 10.3, 11.1, 11.3, 11.4, 12.2, 12.4_

- [ ] 6. Gesture recognizer (Tue 24 Nov)
  - [ ] 6.1 Implement the posture classifier (extended-finger test relative to the wrist, hand-size-normalised pinch distance with hysteresis) for `move`, `click`, `scroll`, `pause`, independent of the handedness label.
    - _Requirements: 5.5, 6.1, 6.2, 6.3, 6.4_
  - [ ] 6.2 Implement the recognizer state machine in `gesture_recognizer.py`: one posture per frame, `click` over `move`, `POSTURE_HOLD_FRAMES` for posture changes (immediate on no hand), scroll delta from vertical motion.
    - _Requirements: 6.6, 8.8, 16.2_
  - [ ] 6.3 Implement pinch handling: single decision at onset, confidence >= 0.8, 400 ms debounce between accepted clicks, rejected pinches stay rejected until release, no delayed click after a lock is released.
    - _Requirements: 9.1, 9.2, 9.6, 9.7_
  - [ ] 6.4 Implement dwell and pointing episodes: anchor, 40 px radius, 600 ms, confidence >= 0.7, one `event_id` per episode, refresh every 500 ms with the same `event_id` and `timestamp`, episode length 3000 ms inclusive, re-anchor at the first frame past the limit, new episode (new `event_id`) after another 600 ms dwell, reset conditions, `dwell_ms` updated on refresh.
    - _Requirements: 6.5, 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 16.3_
  - [ ] 6.5 Implement confidence computation (formulas in the design) and clamp to [0,1].
    - _Requirements: 6.7_
  - [ ] 6.6 Write unit tests for every transition, pinch hysteresis band jitter, debounce boundary (399/400/401 ms), dwell boundary (599/600/601 ms), drift of 40 and 41 px, refresh identity, episode age boundaries (2999/3000/3001 ms with a 1 ms fake clock), new `event_id` only after another 600 ms dwell (599 ms none, 600 ms new id), interruption mid-episode, hand lost mid-pinch and mid-dwell.
    - _Requirements: 6.5, 8.1, 8.3, 8.4, 8.5, 8.6, 9.1, 9.2, 15.7, 16.2, 16.3_

- [ ] 7. Publishing and pipeline wiring (Tue 24 Nov)
  - [ ] 7.1 Implement `GesturePublisher`: build `GestureEvent` for `activate` and for performed `click` only, enforce the four invariants (type subset, `hand_landmarks` and `session_id` None, ranges and clamp box, click only after performed OS click), publish on `EVT_GESTURE` through the event bus. `ws_hub` forwards it as `gesture_event`; no consumer is required (Fusion arrives in P7).
    - _Requirements: 1.1, 1.2, 1.4, 1.5, 1.8, 8.2, 8.7, 9.4, 9.5_
  - [ ] 7.2 Implement throttled `cursor_state` telemetry `{x, y, state, armed, locked, fps}` on `EVT_CURSOR_STATE` (at most 15 Hz, drop extras, `state` from the interim closed set of design decision G5 (the frontend treats unknown tokens as plain text), `armed` and `locked` from the same frame decision) and rolling fps.
    - _Requirements: 1.3, 11.5, 13.1_
  - [ ] 7.3 Wire the pipeline (`VisionService`): capture slot, tracker, recognizer, cursor controller, gate, publisher, telemetry; unarmed path still publishes `activate` and telemetry; per-frame timing with `degraded` / `over_budget` handling.
    - _Requirements: 1.1, 1.2, 10.3, 12.5, 13.1, 13.5, 13.6_
  - [ ] 7.4 Integrate with the app lifespan, local mode only: construct and start `VisionService` and mount the camera route when `WHISPHAND_MODE=local` and follow `camera_enabled`; in demo mode import nothing from `backend/vision/`. The `gesture`, camera and vision `ModuleStatus` values are published on `EVT_MODULE_STATUS`; the status aggregator and `ws_hub` send the full `system_status` and serve `GET /api/status`. In demo mode the `demo-mode` spec's mode guard makes the aggregator report gesture `off`/`demo`. Add the structural test that the demo application graph leaves `backend.vision` out of `sys.modules`. Do not add routes (besides `/ws/camera`) or message types.
    - _Requirements: 2.2, 2.3, 2.4, 3.1, 17.1, 17.2, 17.3, 17.5_

- [ ] 8. Dev harness and fixtures (Tue 24 Nov)
  - [ ] 8.1 Implement `backend/devtools/gesture_cli.py` per the design: `camera-check`, `live` (dry-run by default, `--arm`, `--preview`), `replay`, `record`. No network. Release the camera on exit and interrupt. Add a short usage note to `docs/kiro-usage.md`.
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5_
  - [ ] 8.2 Record fixtures with the harness into `backend/tests/fixtures/frames/`: open-hand move, pointing dwell, pinch hold, scroll, fist, no hand, two hands, low light. Hand only, no face. Save frames (`.npy`, downscaled), derived landmark sequence and expected event list per fixture.
    - _Requirements: 15.1_

- [ ] 9. Property-based tests (Hypothesis)
  - [ ] 9.1 (Mon 23 Nov) Write property tests for Properties 1 to 4 (mapping bounds in the clamp box, mirroring and edge reachability, smoothing bounds, dead-zone) in `backend/tests/test_properties.py`.
    - _Requirements: 7.2, 7.3, 7.4, 7.5, 7.6, 15.5_
  - [ ] 9.2 (Tue 24 Nov) Write property tests for Properties 5 to 9, 15, 16 and 18 (one click per pinch, debounce and confidence gate, dwell threshold, episode identity and rate, confidence range, telemetry rate, bounded hand-off, episode length and renewal).
    - _Requirements: 1.3, 6.5, 6.7, 8.1, 8.3, 8.4, 8.5, 9.1, 9.2, 13.2, 13.3, 15.5, 15.7_
  - [ ] 9.3 (Tue 24 Nov) Write property tests for Properties 11 to 14 and 17 (no OS action without permission, click decision final per pinch, pointing independent of arming, handedness and mirror invariance, e-stop disarms).
    - _Requirements: 5.5, 8.7, 8.8, 9.3, 9.5, 9.7, 10.2, 10.5, 11.1, 11.3, 11.4, 12.2, 15.5_

- [ ] 10. Acceptance tests (Tue 24 Nov)
  - [ ] 10.1 AT-02 (vision half): feed 10,000 `move` samples (property test plus one fixed long run) with a fake Fusion subscriber and a fake Gemini client. Assert only `activate`/`click` types are ever published on `EVT_GESTURE`, zero `MultimodalInput`, zero Gemini calls (Property 10). Add the structural import test for `backend/vision/` (no orchestrator, llm, mcp_server, google-genai, HTTP or WebSocket client libraries; FastAPI server types only in `camera_route.py`).
    - _Requirements: 1.1, 1.2, 1.6, 1.7, 4.8, 15.2_
  - [ ] 10.2 AT-14: with `ClickLock` held (each reason) a pinch performs no OS click and publishes no `click`, movement still works, releasing the lock mid-pinch gives no click, the next pinch clicks once and publishes once.
    - _Requirements: 9.5, 9.7, 11.1, 15.3_
  - [ ] 10.3 AT-09 (gesture part): `EVT_ESTOP` engaged stops all OS actions from the next frame, clears pending state, shows `locked` / `estop`, and reset does not re-arm.
    - _Requirements: 11.3, 11.4, 15.4_
  - [ ] 10.4 Fixture replay integration test: every fixture through tracker/recognizer into fake `OsMouse` and in-memory bus; assert the expected event sequence, offline and deterministic.
    - _Requirements: 15.1, 15.6, 16.1_

- [ ] 11. Checkpoint (Tue 24 Nov)
  - [ ] 11.1 Run the full suite with mocks (no network), run `validate_spec_format` on this spec, run the manual harness check on the demo machine (camera-check, live dry-run, live armed) and record measured ms per frame and fps in `docs/kiro-usage.md` (target < 33 ms). Verify Demo A by hand in local mode: cursor, pinch click and scroll with gesture control armed, without Fusion. Capture Hypothesis output as Kiro evidence under `docs/kiro-evidence/`. Confirm that design decision G5 (interim `cursor_state.state` and `ModuleStatus.detail` tokens) is recorded in design "Interim design decisions" and that `frontend-experience` treats unknown tokens as plain text.
    - _Requirements: 13.1, 15.5, 15.6_

## Notes

- Specs only: no implementation exists yet. Every task builds on the plan contracts; change the plan first if a contract must change.
- CI never opens a camera, never moves the real mouse, never calls Gemini and never uses the network.
- Tunable values that the plan does not define start from the values in design "Tunables and calibration" and are fixed by calibration in task 1.1.
- P7 (Fusion) later subscribes to `EVT_GESTURE`; nothing in this spec changes then.
