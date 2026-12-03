# Implementation Plan

## Overview

Two phases (plan §12.1, §12.2). Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST.

- **Part A, P3, Mon 16 Nov 2026 (day 5), alongside `ai-orchestrator`.** The pure helpers in `input_resolver.py` with their unit and property tests: validation, deictic classification, distance/eligibility/`pick_closest`, `build_input`, `correlation_id` creation. `core/input_router.py` (`INPUT_PATH=direct`) needs `build_input`. Prerequisite: P1 (models and config).
- **Part B, P7, Wed 25 Nov 2026 (day 14).** `event_sync.py` (stateful `EventSync` with per-session partitions), bus wiring, metrics, e-stop clear, deictic hold timer scheduling, `ModuleStatus`, and the switch of the `INPUT_PATH` default from `direct` to `fusion` in both modes (including the demo adapter publishing simulated pointing on `EVT_GESTURE` first). Prerequisites: P3 (Part A, input router, orchestrator), P5 (voice, presence), P6 (gesture). P2 supplies `EVT_ESTOP` and `EVT_FUSION_CLEAR`.

Fusion is pure Python, uses no hardware and runs in both `local` and `demo` mode. Under `INPUT_PATH=direct` (P3 to P6) `EventSync` is not in the path; the interim behaviour is owned by `input_router`.

Acceptance tests covered (plan §11.3): AT-01, AT-02 (Fusion half), AT-03 in Part B. AT-16 interplay in both parts (direct in Part A, fusion in Part B). Contributes the Fusion part of AT-09 (e-stop clears fusion buffers), AT-17 (no hardware import) and AT-20 (session isolation).

Owned files: `backend/fusion/input_resolver.py` (Part A), `backend/fusion/event_sync.py` (Part B), tests in `backend/tests/test_fusion.py` and `backend/tests/test_properties.py`. `backend/fusion/models.py` is created data-only in P1 and only verified here.

Authoritative references: `docs/architecture-plan.md` §2.2, §2.3, §2.4, §3.3, §7.1, §7.2, §7.4, §7.10, §7.11, §8.3, §8.7, §11.3, §12. Field names are checked against §7.2 before each task closes. Fusion contains no LLM and makes no network calls.

## Task Dependency Graph

```mermaid
flowchart TD
    T1[1 Verify P1 models, constants] --> T2[2 input_resolver pure helpers]
    T2 --> T3[3 Part A tests and input_router contract]
    T3 --> T4[4 EventSync core and partitions]
    T4 --> T5[5 Bus wiring, timer, status]
    T4 --> T6[6 Part B unit and acceptance tests]
    T4 --> T7[7 Part B property tests]
    T5 --> T6
    T5 --> T7
    T6 --> T8[8 INPUT_PATH switch and demo adapter check]
    T7 --> T8
    T8 --> T9[9 Verification and evidence]
```

```json
{
  "waves": [
    { "wave": 1, "label": "Part A (P3, Mon 16 Nov): verify models and constants", "tasks": ["1.1", "1.2"], "depends_on": [] },
    { "wave": 2, "label": "Part A (P3): input_resolver pure helpers", "tasks": ["2.1", "2.2", "2.3", "2.4"], "depends_on": ["1.1", "1.2"] },
    { "wave": 3, "label": "Part A (P3): helper tests and input_router contract", "tasks": ["3.1", "3.2", "3.3"], "depends_on": ["2.1", "2.2", "2.3", "2.4"] },
    { "wave": 4, "label": "Part B (P7, Wed 25 Nov): EventSync core and partitions", "tasks": ["4.1", "4.2", "4.3", "4.4", "4.5", "4.6", "4.7"], "depends_on": ["3.1", "3.2", "3.3"] },
    { "wave": 5, "label": "Part B (P7): wiring, timer, status", "tasks": ["5.1", "5.2", "5.3", "5.4"], "depends_on": ["4.1", "4.2", "4.3", "4.4", "4.5", "4.6", "4.7"] },
    { "wave": 6, "label": "Part B (P7): tests", "tasks": ["6.1", "6.2", "6.3", "6.4", "6.5", "6.6", "6.7", "7.1", "7.2", "7.3"], "depends_on": ["5.1", "5.2", "5.3", "5.4"] },
    { "wave": 7, "label": "Part B (P7): INPUT_PATH switch", "tasks": ["8.1", "8.2", "8.3"], "depends_on": ["6.1", "6.2", "6.3", "6.4", "6.5", "6.6", "6.7", "7.1", "7.2", "7.3"] },
    { "wave": 8, "label": "Verification", "tasks": ["9.1", "9.2", "9.3"], "depends_on": ["8.1", "8.2", "8.3"] }
  ]
}
```

## Tasks

### Part A: pure helpers (P3, Mon 16 Nov 2026)

- [ ] 1. Verify P1 models and define constants
  - [ ] 1.1 Verify the models in `backend/fusion/models.py` against plan §7.2 (no definition work)
    - P1 created `GestureEvent`, `VoiceEvent`, `ScreenTargetRequest`, `EmailRef`, `ScreenTarget`, `MultimodalInput` as data-only Pydantic v2 models. Check every field name and type against §7.2, including `session_id: str|None` on `GestureEvent`, `VoiceEvent` and `MultimodalInput`, `MultimodalInput.mode` as `Literal["combined","voice_only"]`, and `ScreenTarget.method` as `Literal["dom","a11y","vision"]`.
    - Confirm `ParsedIntent` is imported under `TYPE_CHECKING` only. Report a gap and change the plan first if a field is missing; do not edit the models here.
    - _Requirements: 2.1, 2.2, 2.6, 2.11, 8.3, 13.4_
  - [ ] 1.2 Define pure constants in `backend/fusion/input_resolver.py`
    - `CORRELATION_WINDOW_MS = 2000`, `FUSION_GESTURE_TYPES = {"activate","click"}` and the default `DEICTIC_PATTERNS` from the design. Allow override through function arguments fed from `config.py`.
    - Do not define `STANDALONE_DEBOUNCE_MS` or `SCREEN_TARGET_PENDING_METHOD`.
    - _Requirements: 1.2, 3.3, 5.1_

- [ ] 2. input_resolver (pure functions, `backend/fusion/input_resolver.py`)
  - [ ] 2.1 Implement `validate_gesture` and `validate_voice`
    - Gesture rules: type in `FUSION_GESTURE_TYPES`, non-None integer `position`, finite `timestamp`, non-empty `event_id`, `confidence` in [0,1], `hand_landmarks is None`, `session_id` is `None` or `str`.
    - Voice rules: `is_final`, non-empty stripped `transcript`, non-empty `utterance_id`, finite `started_at <= timestamp`, valid `source`, `session_id` is `None` or `str`.
    - Return a rejection reason that maps to a metric label. Never raise.
    - _Requirements: 1.2, 1.3, 1.5, 1.6, 1.7, 1.8, 1.9, 1.10, 1.11_
  - [ ] 2.2 Implement `distance_s`, `is_eligible`, `pick_closest`
    - Follow plan §2.3 exactly with an explicit `* 1000` conversion and an inclusive comparison.
    - Tie-break: smaller distance, then greater gesture timestamp, then later buffered.
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.8, 13.1_
  - [ ] 2.3 Implement `is_deictic` with normalization
    - Lowercase, replace punctuation with spaces, collapse whitespace, match `DEICTIC_PATTERNS`.
    - Verify the five example utterances in the design table.
    - _Requirements: 5.1, 5.2, 13.1_
  - [ ] 2.4 Implement `build_input`
    - `build_input(voice, gesture|None, now, target_unresolved, new_id=uuid4_hex) -> MultimodalInput` (plan X9; pure, in `input_resolver.py`, delivered in P3 on Mon 16 Nov; called by `input_router`): set `mode`, `voice`, `gesture`, `screen_target_request` (x, y, source_event_id, source `point`/`click`, captured_at), `target_unresolved`, `session_id = v.session_id`, `correlation_id = new_id()`, `timestamp = now`. Leave `screen_target` and `fused_intent` None.
    - No clock read, no bus access, no state.
    - _Requirements: 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.11, 13.1, 13.2_

- [ ] 3. Part A tests and hand-off to `input_router`
  - [ ] 3.1 Unit tests for the pure helpers (`backend/tests/test_fusion.py`)
    - Validation accept/reject tables; `distance_s`/`is_eligible` at 1999/2000/2001 ms with exactly representable timestamps; `pick_closest` tie-breaks; the five-row deictic table; `build_input` fields for `combined` and `voice_only`, `session_id` copy, uuid4 hex.
    - _Requirements: 1.7, 1.8, 1.11, 2.3, 2.4, 2.5, 2.11, 3.1, 3.3, 3.4, 3.6, 5.2, 10.8_
  - [ ] 3.2 Property tests for the pure helpers (`backend/tests/test_properties.py`)
    - Seconds-to-milliseconds conversion against an integer-microsecond oracle on `is_eligible`; closest eligible wins; output mode consistency of `build_input`; purity of `build_input` (Property 26); malformed inputs never raise.
    - _Requirements: 2.8, 2.9, 3.2, 3.5, 10.5, 13.2_
  - [ ] 3.3 Contract check for `core/input_router.py` (`INPUT_PATH=direct`)
    - Part A `build_input` tests the router depends on: voice-only; combined with a given gesture; `target_unresolved = true` for deictic text with no gesture; `correlation_id` uniqueness over many calls; `session_id` copied from the voice event.
    - AT-01 behaviour under the direct path, through `build_input` and a router double: non-deictic text produces a `voice_only` input immediately, with no wait; the router double publishes `EVT_FUSION_HOLD {emitted}` after the input. The full fake-clock AT-01 on `EventSync` stays in task 6.1 (Part B).
    - Test that a typed `VoiceEvent` (`started_at == timestamp`) through `build_input` yields `voice_only`; deictic typed text with nothing selected yields `voice_only` with `target_unresolved = true` when the router passes `True`; a simulated `activate` gesture with `session_id` yields `combined`. Coordinate the call signature with `ai-orchestrator`. This is the Part A half of AT-16.
    - _Requirements: 2.3, 2.5, 2.7, 2.8, 2.11, 4.1, 12.3, 12.7, 12.8, 13.1, 13.5_

### Part B: EventSync and the switch (P7, Wed 25 Nov 2026; prerequisites P3, P5, P6)

- [ ] 4. EventSync core (`backend/fusion/event_sync.py`)
  - [ ] 4.1 Implement partitions and the gesture buffer
    - `Partition` with ordered buffer keyed by `event_id` (max 8), `deque(maxlen=8)` of consumed ids, `held`, `newest_event_ts`, `last_active`. Key = `session_id` when `partition_by_session` (demo), else `None`. Evict by window relative to the newest event time of the partition. Overflow evicts the oldest timestamp. Re-emission of a buffered id updates the timestamp; re-emission of a consumed id is ignored.
    - _Requirements: 6.1, 6.2, 6.3, 6.5, 6.6, 6.7, 6.8, 6.10, 6.11, 11.1, 11.2, 11.9_
  - [ ] 4.2 Implement `on_gesture` and `on_voice`
    - Voice: pair before eviction, evict relative to `started_at` afterwards, emit `combined` or `voice_only` synchronously, hold deictic utterances without an eligible gesture. A new final voice event in a partition flushes that partition's held utterance as unresolved first.
    - Gesture: release a hold when the gesture is of the same partition, eligible, and `clock.now() <= deadline`. Never pair across partitions.
    - One internal lock around every public method; bus messages are collected and published after the lock is released, in decision order.
    - _Requirements: 2.10, 2.11, 3.7, 4.1, 4.3, 4.4, 4.5, 5.3, 5.4, 5.7, 5.8, 5.9, 5.10, 6.4, 6.9, 8.6, 11.3, 11.7_
  - [ ] 4.3 Implement `poll` and `next_deadline`
    - `poll` releases expired holds (`now > deadline`) over all partitions as `voice_only` with `target_unresolved = true`, then sweeps idle partitions. `next_deadline` returns the earliest deadline or None.
    - _Requirements: 5.5, 5.6, 11.5_
  - [ ] 4.4 Implement the clear handler
    - On `EVT_ESTOP` with `engaged = true` or `EVT_FUSION_CLEAR`: empty buffer, consumed ids and held utterance of every partition without emitting or publishing `EVT_FUSION_HOLD`; count cleared gestures as `expired_gestures{estop}`; drop non-`None` partitions. `engaged = false` changes nothing.
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 11.4, 14.5_
  - [ ] 4.5 Implement metrics
    - Aggregate counters for ignored gestures, expired gestures (`window`, `overflow`, `estop`, `evicted`), rejected voice, holds, `partitions_evicted`; `partitions_active` gauge. `metrics()` returns plain integers. Partition-local counts fold into the aggregate on eviction or clear. No transcript text, coordinates or session ids in labels or logs.
    - _Requirements: 8.7, 9.1, 9.2, 9.3, 9.4, 9.5, 11.8_
  - [ ] 4.6 Implement partition eviction and the cap
    - `PARTITION_IDLE_MS = 15000` idle eviction (not for the single local `None` partition, not while a hold exists). Cap = `DEMO_MAX_SESSIONS` in demo mode, 1 in local mode. At the cap evict the least recently active partition without a hold; if all hold, release the oldest hold as unresolved, then evict.
    - _Requirements: 11.5, 11.6, 9.5_
  - [ ] 4.7 Implement the handler exception boundary
    - Catch every handler exception, count it as malformed, log ids only, mark status `degraded`, never raise to the bus.
    - _Requirements: 1.9, 8.7, 14.6_

- [ ] 5. Bus wiring, timer and status
  - [ ] 5.1 Subscribe and publish through the closed topic set (plan §7.10)
    - Subscribe `EVT_GESTURE`, `EVT_VOICE`, `EVT_FUSION_CLEAR`, `EVT_ESTOP`. Publish `EVT_MULTIMODAL_INPUT`, `EVT_FUSION_HOLD` (`started` when a hold begins; `emitted` right after `EVT_MULTIMODAL_INPUT` for every emitted input: immediately, on pairing and on hold expiry) and `EVT_MODULE_STATUS`. No other topic. Do not subscribe to `EVT_TASK_CANCEL`. No WebSocket or REST handler for gestures.
    - _Requirements: 1.1, 1.5, 14.1, 14.2, 14.3, 14.4, 14.7, 14.8_
  - [ ] 5.2 Honour `INPUT_PATH`
    - When `INPUT_PATH=direct`, do not subscribe or publish and report `ModuleStatus` `off` with detail `input_path_direct`. When `fusion`, wire as in 5.1. Under `direct`, `input_router` (owned by `ai-orchestrator`) publishes `EVT_FUSION_HOLD {emitted}` itself, right after the input (plan §7.10); `EventSync` publishes nothing.
    - _Requirements: 12.2, 12.4, 12.8, 14.6_
  - [ ] 5.3 Schedule the hold timer
    - Arm one loop timer at `next_deadline()` and re-arm after every event and every `poll()`; the timer calls `poll()`. Tests drive a fake clock and call `poll()` directly.
    - _Requirements: 5.5, 8.4_
  - [ ] 5.4 Add the structural boundary test
    - Assert `backend/fusion/` imports nothing from `orchestrator`, `execution`, `mcp_server`, `llm`, `security`, `vision`, `voice`, `demo`, `google.genai`, no network library and no hardware package (`cv2`, `mediapipe`, `pyautogui`, `pywinauto`, `playwright`, `PIL`); `input_resolver.py` imports only `fusion.models`, stdlib and Pydantic.
    - _Requirements: 8.1, 8.2, 8.3, 8.8_

- [ ] 6. Unit and acceptance tests (`backend/tests/test_fusion.py`)
  - [ ] 6.1 AT-01: fake-clock voice-only test on `EventSync` (the direct-path half is in Part A, task 3.3)
    - Non-deictic final voice, no gesture: one `voice_only` emitted synchronously, `emit_time − arrival ≤ 100 ms`, `target_unresolved = false`.
    - _Requirements: 4.1, 4.2, 10.1_
  - [ ] 6.2 AT-02 (Fusion half): 10,000 `move` events
    - Zero outputs, empty buffer, ignored count 10,000. Include `scroll` and `pause`.
    - _Requirements: 1.3, 1.4, 10.2_
  - [ ] 6.3 AT-03: boundary tests
    - Gesture-first and voice-first (hold) at 1999, 2000, 2001 ms; utterance-interval inside and outside both ends; exactly one `MultimodalInput` and one `correlation_id` per pair; gesture consumed; hold deadline inclusive; representable timestamps.
    - _Requirements: 3.3, 3.4, 3.7, 3.8, 5.4, 5.6, 10.3, 10.4, 10.8_
  - [ ] 6.4 Example, edge-case and episode tests
    - Five-row example table; multiple gestures in window; voice before gesture; two utterances and one gesture; typed source; malformed events; partial voice; non-FUSION gesture types; buffer overflow; re-emission of a buffered id; re-emission of a consumed id is ignored; a new `event_id` pairs with the next command; second command in the same episode gets no gesture; second deictic during a hold; e-stop during a hold.
    - _Requirements: 1.5, 1.6, 1.7, 1.8, 1.10, 5.9, 6.3, 6.6, 6.7, 6.10, 6.11, 7.1, 7.2, 10.11_
  - [ ] 6.5 AT-16 interplay (fusion path)
    - With `INPUT_PATH=fusion`: typed non-deictic text on `EVT_VOICE` emits `voice_only` in the same call with no gesture wait; typed deictic text is held up to 2000 ms and ends `voice_only` with `target_unresolved = true`; an adapter-style simulated `activate` (with `session_id`) followed by typed text pairs as `combined`.
    - _Requirements: 4.3, 10.9, 12.4, 12.5_
  - [ ] 6.6 Partition tests
    - Two sessions interleaved: no cross-pairing, hold released only by own session, `MultimodalInput.session_id` equals the voice `session_id`; e-stop and `EVT_FUSION_CLEAR` empty all partitions; idle eviction after 15000 ms; the cap is never exceeded; a hold at the cap is released as unresolved, not lost; local mode keeps one `None` partition whatever `session_id` the events carry; metrics stay aggregated.
    - _Requirements: 7.1, 9.5, 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 11.9, 10.10_
  - [ ] 6.7 Bus tests
    - `EVT_FUSION_HOLD {started}` on hold; `{emitted}` published right after every `EVT_MULTIMODAL_INPUT` (ordering asserted: input first, then `emitted`; immediate, paired and hold-expiry cases); nothing for cleared holds or rejected events; only plan §7.10 topics, no `EVT_TASK_CANCEL` subscription; `ModuleStatus` transitions; under `INPUT_PATH=direct` nothing from `EventSync`, while a router double publishes `emitted` after the input.
    - _Requirements: 7.8, 10.12, 12.2, 12.8, 14.1, 14.2, 14.3, 14.4, 14.5, 14.6, 14.7, 14.8_

- [ ] 7. Property tests (`backend/tests/test_properties.py`)
  - [ ] 7.1 Window and conversion properties
    - Within window always fuses; outside never fuses; closest eligible wins; gesture consumed once; pointing episode (Property 24).
    - _Requirements: 3.3, 3.5, 3.7, 6.7, 6.10, 6.11, 10.5, 10.6_
  - [ ] 7.2 Behaviour properties
    - Voice-only never waits for non-deictic input (speech and typed); determinism for repeated sequences; output mode consistency; `gesture_only` never emitted; buffer bounded; unpaired gestures silent; metrics monotonic; e-stop clears everything; bus publications (Property 25).
    - _Requirements: 2.1, 2.2, 4.3, 6.1, 6.5, 7.1, 8.5, 9.3, 10.6, 14.4_
  - [ ] 7.3 Partition properties
    - Session isolation over arbitrary interleavings (Property 22); partitions bounded and idle-evicted, no hold silently lost at the cap (Property 23).
    - _Requirements: 11.1, 11.3, 11.5, 11.6, 10.10_

- [ ] 8. Switch `INPUT_PATH` to `fusion`
  - [ ] 8.1 Change the `INPUT_PATH` default from `direct` to `fusion` in both modes
    - One-line default change in `config.py` (owned by `project-scaffold`, plan §7.11), made only after tasks 6 and 7 pass. `direct` remains selectable.
    - _Requirements: 12.6, 12.7_
  - [ ] 8.2 Verify the demo adapter path through Fusion
    - The demo adapter (owned by `demo-mode`) publishes the simulated `activate` gesture on `EVT_GESTURE`, with `session_id` set and a backend timestamp, before `input_router` publishes the typed `EVT_VOICE`. Run an integration test with the real adapter and Fusion, two sessions in parallel, and report any difference from the direct-path result.
    - _Requirements: 3.10, 11.2, 12.5_
  - [ ] 8.3 Verify the local typed path and presence signals
    - With `INPUT_PATH=fusion` in local mode, typed dashboard text and `POST /api/task` text behave like speech; the implicit `wake` precedes `EVT_VOICE`; presence receives `EVT_FUSION_HOLD` `started` and `emitted` from Fusion and no longer from `input_router`, with `emitted` after the input.
    - _Requirements: 12.4, 14.3, 14.4_

- [ ] 9. Verification
  - [ ] 9.1 Run the full backend test suite with no network, camera, or Gemini; confirm green.
    - _Requirements: 10.7_
  - [ ] 9.2 Verify field names against plan §7.2 and confirm the TypeScript mirror in `frontend/src/types/index.ts` is produced by the `project-scaffold` contract-type sync (no edits by this spec; report a gap if the mirror is missing or differs).
    - _Requirements: 2.1, 2.6, 2.11, 13.4_
  - [ ] 9.3 Capture Kiro evidence in `docs/kiro-evidence/`: Hypothesis output showing the generated boundary cases, partition isolation, and the AT-01/02/03 results.
    - _Requirements: 10.6_

## Notes

Definition of done:
- Part A: the pure helpers are merged on Mon 16 Nov 2026 and `input_router` uses `build_input`.
- Part B: `MultimodalInput` emitted only as `combined` or `voice_only`, with `screen_target` and `fused_intent` always None, and `session_id` copied from the voice event.
- No `gesture_only`, no standalone debounce, no `"pending"` method anywhere in `backend/fusion/`.
- Correlation follows plan §2.3 with an inclusive 2000 ms boundary and explicit seconds-to-milliseconds conversion.
- Gesture buffer, consumed ids and hold are per `session_id` partition; partitions are bounded and idle-evicted.
- AT-01, AT-02 (Fusion half), AT-03 and the Fusion parts of AT-09, AT-16, AT-17, AT-20 pass in CI with mocked sources.
- `INPUT_PATH` defaults to `fusion` in both modes; Fusion imports only models, stdlib, Pydantic, `core.event_bus` and `core.types`.

Schedule risk: Part B (Wed 25 Nov) depends on P5 and P6 for real inputs, but its code depends only on P1 models, the event bus and Part A. If P5 or P6 slips, build and test Part B with fakes and keep `INPUT_PATH=direct` until the real producers exist; the demo (P3 to P4) never depends on Part B.

Risks:
- Plan R2 (pairing misses on slow speech finalization) is handled by the interval rule. Log timestamps during demos.
- The 2000 ms boundary depends on float seconds. Tests use representable values; report any observed rounding error as a plan gap.
- Local-mode clock assumption: gesture and voice timestamps come from one machine clock. Demo mode stamps typed and simulated events on the backend.
