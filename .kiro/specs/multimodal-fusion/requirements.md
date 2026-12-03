# Requirements Document

## Introduction

Multimodal Fusion is the deterministic synchronizer between hand gestures and voice commands. It is the only consumer of gesture and voice events once `INPUT_PATH=fusion`. It emits one `MultimodalInput` (mode `combined` or `voice_only`) per accepted utterance and nothing else. Fusion contains no LLM, makes no network calls, never resolves a screen target, and is pure Python with no hardware dependency, so it runs in both runtime modes (`local` and `demo`, plan §2.4, §7.11). In demo mode it pairs simulated pointing events with typed voice events.

Authoritative source: `docs/architecture-plan.md` (v2.1). This spec references the plan for models and restates only the subset it needs. If this spec disagrees with the plan, the plan wins. Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST.

Plan sections used: §2.2 (input handling rules, pointing episodes), §2.3 (correlation rule), §2.4 (runtime modes, input router, `INPUT_PATH`), §3.3 (Fusion module), §7.1 (identifiers), §7.2 (data models), §7.4 (voice events reach Fusion only through `voice_gateway`/`input_router`; per-session partitions), §7.8 (boundary rules 1, 2, 10), §7.10 (event bus topics), §7.11 (modes and configuration), §8.3 (emergency stop clears fusion buffers), §8.4 (single active task), §8.7 (demo isolation), §11.3 (AT-01, AT-02, AT-03, AT-16, AT-17), §12 (phases P3 and P7).

Scope: `backend/fusion/models.py` (created in P1, verified here), `backend/fusion/input_resolver.py` (P3 part), `backend/fusion/event_sync.py` (P7 part).

Delivery in two phases (plan §12.1, §12.2):

- **P3 part, Mon 16 Nov 2026, alongside `ai-orchestrator`.** The pure helpers in `input_resolver.py`: validation, deictic classification (`is_deictic`, `DEICTIC_PATTERNS`), `distance_s`, eligibility, `pick_closest`, `build_input` and `correlation_id` creation, with unit and property tests. `core/input_router.py` (owned by `ai-orchestrator`, `INPUT_PATH=direct`) needs `build_input` first.
- **P7 part, Wed 25 Nov 2026. Prerequisites: P3, P5, P6.** The stateful `EventSync` in `event_sync.py`, per-session partitions, bus wiring, metrics, e-stop clear, deictic hold timer scheduling, `ModuleStatus`, and the switch of the `INPUT_PATH` default from `direct` to `fusion` in both modes (including the demo adapter publishing simulated pointing on `EVT_GESTURE` first).

Restated plan subset:

- Correlation (§2.3): `distance_s = 0` if `started_at ≤ g.timestamp ≤ timestamp`, else `min(|g.timestamp − started_at|, |g.timestamp − timestamp|)`. Fuse iff `distance_s * 1000 ≤ CORRELATION_WINDOW_MS` (2000, inclusive). The closest eligible gesture wins. A fused gesture is consumed.
- Pointing episodes (§2.2): one pointing episode keeps one `event_id`, refreshed every 500 ms for at most 3000 ms. Continued pointing after that starts a new episode (new `event_id`). Fusion ignores re-emissions of a consumed `event_id`, so a second command needs a new episode.
- `MultimodalInput` (§7.2): `correlation_id`, `timestamp`, `mode: "combined"|"voice_only"`, `session_id: str|None` (copied from `voice.session_id`, internal only), `voice`, `gesture: GestureEvent|None`, `screen_target_request: ScreenTargetRequest|None`, `target_unresolved: bool`, `screen_target` (always None from Fusion), `fused_intent` (always None from Fusion).
- `GestureEvent.session_id` and `VoiceEvent.session_id` (§7.2): server-side annotations, never accepted from or sent to a client. Real gestures in local mode carry `None`; the demo adapter sets it on simulated pointing events.
- `ScreenTargetRequest` (§7.2): `x`, `y`, `source_event_id`, `source: "point"|"click"`, `captured_at`.
- `correlation_id` (§7.1): uuid4 hex, created by Fusion per `MultimodalInput`, equals `task_id`.
- Event bus topics (§7.10, the only ones Fusion uses): subscribes `EVT_GESTURE`, `EVT_VOICE`, `EVT_FUSION_CLEAR`, `EVT_ESTOP`; publishes `EVT_MULTIMODAL_INPUT`, `EVT_FUSION_HOLD` (`{state: "started"|"emitted"}`) and `EVT_MODULE_STATUS`.

Definitions used below:

- `FUSION_GESTURE_TYPES` = `{"activate", "click"}` (config key in plan §7.11).
- `GESTURE_BUFFER_MAX` = 8 (per partition; config key in plan §7.11).
- `DEICTIC_PATTERNS`: configurable list (config key in plan §7.11) of case-insensitive patterns, each a verb followed by this/that/these/those/it. The default list is defined in the design of this spec.
- Eligible gesture: a buffered gesture whose `distance_s * 1000 ≤ CORRELATION_WINDOW_MS` for the utterance.
- **Partition**: the state kept for one partition key: gesture buffer, consumed-id memory, held utterance, and partition counters. In `demo` mode the key is the event's `session_id`. In `local` mode there is one partition, key `None` (Requirement 11). In Requirements 3 to 9, "the buffer", "the held utterance" and "the consumed-id memory" mean those of the partition of the event being processed.
- `PARTITION_IDLE_MS` = 15000 (config key in plan §7.11) and the partition cap = `DEMO_MAX_SESSIONS` (plan §7.11, default 200).
- Owner key (plan X17): in `local` mode `VoiceEvent.session_id` and `GestureEvent.session_id` are `None` and the partition key is `None`; only `demo` mode stamps real session ids.

## Requirements

### Requirement 1: Event Intake and Validation

**User Story:** As the orchestrator, I want Fusion to accept only meaningful, well-formed gesture and final voice events, so that cursor traffic and partial transcripts can never create tasks.

#### Acceptance Criteria

1. THE Fusion module SHALL receive gesture events from the in-process event bus topic `EVT_GESTURE` and SHALL NOT expose or consume any WebSocket or REST endpoint for gestures.
2. THE Fusion module SHALL accept a `GestureEvent` only when its `type` is in `FUSION_GESTURE_TYPES` (`activate`, `click`).
3. WHEN a `GestureEvent` has any other `type` (including `move`, `scroll`, `pause`, or an unknown string), THE Fusion module SHALL discard it without buffering, SHALL emit no `MultimodalInput`, and SHALL increment the ignored-gesture metric.
4. WHEN 10,000 `move` events are delivered to Fusion, THE Fusion module SHALL emit zero `MultimodalInput` objects, hold zero buffered gestures, and count 10,000 ignored gestures.
5. THE Fusion module SHALL receive voice events from the event bus topic `EVT_VOICE` (published by `input_router` when `INPUT_PATH=fusion`) and SHALL accept only events with `is_final = true`.
6. WHEN a `VoiceEvent` has `is_final = false`, THE Fusion module SHALL discard it without buffering or holding, and SHALL emit nothing.
7. WHEN a `GestureEvent` of an accepted type has `position = None`, a non-finite or non-numeric `timestamp`, an empty `event_id`, a `confidence` outside [0, 1], or a non-None `hand_landmarks`, THE Fusion module SHALL discard it as malformed and increment the ignored-gesture metric.
8. WHEN a `VoiceEvent` has an empty or whitespace-only `transcript`, an empty `utterance_id`, a non-finite `started_at` or `timestamp`, `started_at > timestamp`, or a `source` outside `speech_local|speech_cloud|typed`, THE Fusion module SHALL discard it as malformed and increment the rejected-voice metric.
9. THE Fusion module SHALL never raise an exception to the event bus for any malformed input.
10. THE Fusion module SHALL treat `source = "typed"` voice events exactly like `speech_local` and `speech_cloud` events.
11. WHEN a gesture or voice event has a `session_id` that is neither `None` nor a string, THE Fusion module SHALL discard it as malformed and count it with the matching metric.

### Requirement 2: MultimodalInput Output Contract

**User Story:** As the orchestrator, I want every emitted input to follow the plan's `MultimodalInput` contract, so that I can resolve the target and interpret the command without guessing.

#### Acceptance Criteria

1. THE Fusion module SHALL emit `MultimodalInput` objects only with `mode` equal to `combined` or `voice_only`.
2. THE Fusion module SHALL NOT emit a `gesture_only` input, SHALL NOT contain a standalone-gesture debounce, and SHALL NOT use a `"pending"` `ScreenTarget` method anywhere.
3. WHEN Fusion fuses a gesture with an utterance, THE emitted input SHALL have `mode = "combined"`, `gesture` set to the fused gesture, `voice` set to the utterance, and `target_unresolved = false`.
4. WHEN Fusion fuses a gesture, THE emitted input SHALL set `screen_target_request` with `x` and `y` equal to the gesture `position`, `source_event_id` equal to the gesture `event_id`, `source = "point"` for `activate` or `"click"` for `click`, and `captured_at` equal to the gesture `timestamp`.
5. WHEN a voice event is emitted without a gesture, THE emitted input SHALL have `mode = "voice_only"`, `gesture = None`, and `screen_target_request = None`.
6. THE Fusion module SHALL always emit `screen_target = None` and `fused_intent = None`.
7. THE Fusion module SHALL set `target_unresolved = true` only on a `voice_only` input whose deictic hold expired without a gesture, and `false` on every other input. (Under `INPUT_PATH=direct`, `input_router` may also call `build_input` with `target_unresolved = true` for deictic text with nothing selected, see Requirement 12.)
8. THE Fusion module SHALL create `correlation_id` as `uuid.uuid4().hex` per emitted input, and the value SHALL be the `task_id` used downstream.
9. THE Fusion module SHALL set `MultimodalInput.timestamp` to the emission time read from the injected clock (or the `now` argument of `build_input`).
10. THE Fusion module SHALL emit exactly one `MultimodalInput` and create exactly one `correlation_id` per accepted final voice event, regardless of how many gestures are buffered.
11. THE Fusion module SHALL copy `VoiceEvent.session_id` to `MultimodalInput.session_id` on every emitted input, and SHALL NOT take it from the gesture.

### Requirement 3: Deterministic Correlation

**User Story:** As a user performing Demo C, I want "point at an email" and "reply to this" to be recognized as one action when they happen close together, so that the assistant acts on what I pointed at.

#### Acceptance Criteria

1. THE Fusion module SHALL compute `distance_s` as 0 when `started_at ≤ g.timestamp ≤ timestamp` of the utterance, and otherwise as `min(|g.timestamp − started_at|, |g.timestamp − timestamp|)`.
2. THE Fusion module SHALL convert seconds to milliseconds explicitly (`distance_s * 1000`) before comparing with `CORRELATION_WINDOW_MS`.
3. THE Fusion module SHALL fuse a gesture and an utterance if and only if `distance_s * 1000 ≤ CORRELATION_WINDOW_MS`, with `CORRELATION_WINDOW_MS = 2000`.
4. THE boundary SHALL be inclusive: a distance of 2000 ms fuses and a distance of 2001 ms does not, for gesture-first and voice-first orderings.
5. WHEN several buffered gestures are eligible, THE Fusion module SHALL fuse the one with the smallest `distance_s`.
6. WHEN several eligible gestures have equal `distance_s`, THE Fusion module SHALL choose the one with the greater `timestamp`, then the one buffered last.
7. WHEN a gesture is fused, THE Fusion module SHALL remove it from the buffer so it can pair with no other utterance.
8. WHEN an utterance interval contains a gesture timestamp (`started_at ≤ g.timestamp ≤ timestamp`), THE gesture SHALL be eligible regardless of how long the utterance lasted.
9. THE correlation SHALL use no LLM, no network call, no randomness, and no wall-clock read; the only inputs are event timestamps and the injected clock for hold deadlines.
10. THE Fusion module SHALL document and rely on this assumption: in `local` mode the Vision timestamps (backend) and the browser-captured voice timestamps (`started_at`, `timestamp`) come from one machine clock, and in `demo` mode typed and simulated pointing events are stamped by the backend, which removes clock skew. Fusion SHALL apply no clock offset.

### Requirement 4: Immediate Voice-Only Emission

**User Story:** As a user giving a command that needs no pointing, I want it to run immediately, so that I am never made to wait for a gesture that is not coming.

#### Acceptance Criteria

1. WHEN a valid final voice event arrives, no eligible gesture is buffered, and the transcript matches no deictic pattern, THE Fusion module SHALL emit a `voice_only` input synchronously within the same call.
2. WHEN a voice event is emitted under criterion 4.1 using a fake clock, THE emission time minus the arrival time SHALL be at most 100 ms (target: 0 ms of fake-clock time).
3. THE Fusion module SHALL NOT hold or delay any non-deictic utterance for any reason, including typed utterances (AT-16).
4. WHEN a non-deictic utterance has an eligible buffered gesture, THE Fusion module SHALL emit a `combined` input immediately instead.
5. WHEN a `voice_only` input has been emitted for an utterance, THE Fusion module SHALL NOT later fuse any gesture with that utterance.

### Requirement 5: Deictic Hold

**User Story:** As a user who says "reply to this" slightly before I finish pointing, I want Fusion to wait briefly for my gesture, so that the command gets its target.

#### Acceptance Criteria

1. THE Fusion module SHALL read `DEICTIC_PATTERNS` from configuration with a default list of verb plus this/that/these/those/it patterns, and SHALL match them against the normalized transcript (lowercased, punctuation removed, whitespace collapsed).
2. THE default patterns SHALL match "reply to this", "summarize that email", "what is this", "open this", and "read that", and SHALL NOT match "open gmail" or "draft an email that says hello" (see the example table in the design).
3. WHEN a final voice event matches a deictic pattern and no eligible gesture is buffered in its partition, THE Fusion module SHALL hold the utterance for at most `CORRELATION_WINDOW_MS` measured on the injected clock from the arrival of the voice event, and SHALL increment the holds metric.
4. WHEN an eligible gesture of the same partition arrives while the utterance is held, THE Fusion module SHALL emit one `combined` input immediately and release the hold.
5. WHEN the hold deadline passes with no eligible gesture, THE Fusion module SHALL emit one `voice_only` input with `target_unresolved = true` and release the hold.
6. THE hold deadline SHALL be inclusive: a gesture that arrives at exactly the deadline and is eligible SHALL still fuse; a gesture arriving after the deadline SHALL NOT fuse.
7. WHEN a gesture arrives during a hold but is not eligible (its `distance_s * 1000` exceeds the window), THE Fusion module SHALL buffer the gesture and keep the hold running.
8. WHEN a deictic utterance has an eligible buffered gesture on arrival, THE Fusion module SHALL emit `combined` immediately without holding.
9. WHEN a new final voice event arrives in a partition whose utterance is held, THE Fusion module SHALL first emit the held utterance as `voice_only` with `target_unresolved = true`, then process the new event.
10. THE Fusion module SHALL hold at most one utterance at a time per partition.

### Requirement 6: Gesture Buffer and Pointing Episodes

**User Story:** As a maintainer, I want the gesture buffer bounded and self-cleaning, so that unpaired gestures never cause tasks, noise, or memory growth, and so that one pointing episode serves one command.

#### Acceptance Criteria

1. THE Fusion module SHALL keep accepted gestures in a buffer of at most `GESTURE_BUFFER_MAX` (8) entries per partition.
2. WHEN a gesture is inserted, THE Fusion module SHALL evict every buffered gesture of that partition whose `timestamp` is older than `CORRELATION_WINDOW_MS` before the newest event time seen by that partition.
3. WHEN the buffer is full and a new gesture is inserted, THE Fusion module SHALL evict the gesture with the oldest `timestamp` and count it as expired.
4. THE Fusion module SHALL evaluate pairing for a voice event before evicting gestures relative to that voice event, and SHALL measure that eviction from the utterance `started_at`, so that gestures inside a long utterance interval are not evicted before pairing.
5. WHEN a gesture expires or is evicted without being fused, THE Fusion module SHALL discard it silently: no `MultimodalInput`, no `activity` message, no task.
6. WHEN an `activate` event arrives with an `event_id` already in the buffer (a re-emission within the same pointing episode, plan §2.2), THE Fusion module SHALL update the buffered entry's `timestamp` to the greater of the two values and SHALL NOT add a second entry.
7. WHEN a gesture event arrives with the `event_id` of a gesture already consumed by a fusion, THE Fusion module SHALL ignore it and count it as ignored; Fusion SHALL remember at most the last `GESTURE_BUFFER_MAX` consumed ids per partition.
8. THE buffer SHALL never contain two entries with the same `event_id`.
9. THE Fusion module SHALL keep no buffer for voice events; final voice events are processed on arrival, and only one utterance may be held per partition.
10. WHEN a gesture with a new `event_id` arrives after an earlier episode was consumed (a new pointing episode, plan §2.2), THE Fusion module SHALL buffer it normally so that it can pair with the next command.
11. WHEN a second utterance arrives during the same episode as an already consumed gesture and no new `event_id` has arrived, THE Fusion module SHALL treat it as having no eligible gesture: non-deictic emits `voice_only`, deictic is held and ends `target_unresolved`.

### Requirement 7: Emergency Stop and Single-Task Policy

**User Story:** As a user who presses the emergency stop, I want Fusion to forget everything pending, so that nothing fires after the stop.

#### Acceptance Criteria

1. WHEN `EVT_ESTOP` with `engaged = true` or `EVT_FUSION_CLEAR` arrives on the event bus, THE Fusion module SHALL clear the gesture buffer, the consumed-id memory, and any held utterance of every partition.
2. WHEN a held utterance is cleared by emergency stop, THE Fusion module SHALL NOT emit it.
3. THE Fusion module SHALL keep a count of cleared gestures and held utterances for the metrics.
4. WHILE a task is active, THE Fusion module SHALL continue to emit `MultimodalInput` objects; the Orchestrator enforces the single-task rule and drops extra inputs.
5. THE Fusion module SHALL NOT read orchestrator, task, or security state.
6. WHEN events arrive after an emergency stop, THE Fusion module SHALL process them normally; blocking tools while the stop is engaged is the responsibility of Security, and typed input is refused with 423 before it reaches Fusion.
7. WHEN `EVT_ESTOP` with `engaged = false` arrives, THE Fusion module SHALL change no state.
8. THE Fusion module SHALL NOT subscribe to or consume `EVT_TASK_CANCEL`; the buffers and held utterances are cleared on emergency stop only through `EVT_FUSION_CLEAR` and `EVT_ESTOP`, and a task cancel leaves Fusion state unchanged.

### Requirement 8: Module Boundaries and Determinism

**User Story:** As an architect, I want Fusion to stay small and predictable, so that it is easy to test and cannot become a second pipeline.

#### Acceptance Criteria

1. THE `backend/fusion/` package SHALL import only `fusion` modules, the Python standard library, Pydantic, `core.event_bus` and `core.types`. `input_resolver.py` SHALL import only `fusion.models`, the standard library and Pydantic.
2. THE `backend/fusion/` package SHALL NOT import `orchestrator`, `execution`, `mcp_server`, `llm`, `security`, `vision`, `voice`, `demo`, `google.genai`, any network library, or any hardware package (`cv2`, `mediapipe`, `pyautogui`, `pywinauto`, `playwright`, `PIL`).
3. THE `ParsedIntent` annotation on `MultimodalInput.fused_intent` SHALL be a type-only reference to `voice/command_schema.py` that is not evaluated at runtime.
4. THE Fusion module SHALL take its clock through an injected `Clock` and SHALL NOT call `time.time()` or `time.monotonic()` inside decision logic.
5. GIVEN the same sequence of events and clock values, THE Fusion module SHALL produce the same sequence of decisions (emit or not, mode, fused gesture, `target_unresolved`), ignoring `correlation_id`.
6. THE Fusion module SHALL serialize event handling so that calls from the capture thread and the async loop cannot interleave inside a decision, and SHALL publish the resulting bus messages after the decision, in decision order.
7. THE Fusion module SHALL write no transcript text to disk or logs; logs may carry ids, modes, and counts only, and SHALL NOT carry `session_id` values.
8. THE `backend/fusion/` package SHALL be importable and fully functional with no hardware package installed, so that it runs in the Cloud Run image (AT-17).

### Requirement 9: Metrics

**User Story:** As a developer, I want counters for what Fusion drops and holds, so that I can see pairing problems in demos.

#### Acceptance Criteria

1. THE Fusion module SHALL maintain integer counters for ignored gestures (with a reason: `type`, `malformed`, `duplicate_consumed`), expired gestures (with a reason: `window`, `overflow`, `estop`, `evicted`), rejected voice events (with a reason: `partial`, `malformed`), holds started, and partitions evicted.
2. THE counters SHALL be readable through a snapshot method that returns plain integers, together with a `partitions_active` gauge.
3. THE counters SHALL only increase, except through a test-only reset; the `partitions_active` gauge is excluded from this rule.
4. THE counters SHALL contain no transcript text, no coordinates, and no `session_id` values.
5. THE Fusion module SHALL keep counters aggregated across partitions; partition-local counts SHALL be folded into the aggregate when a partition is evicted or cleared, so that counter memory does not grow with the number of sessions.

### Requirement 10: Verifiable Acceptance Tests

**User Story:** As a reviewer, I want plan acceptance tests AT-01, AT-02, and AT-03 to be directly runnable against Fusion, so that I can see the Demo C pairing is correct.

#### Acceptance Criteria

1. AT-01: a fake-clock unit test SHALL show that a final non-deictic voice event with no buffered gesture emits `voice_only` with emission time minus arrival time at most 100 ms.
2. AT-02 (Fusion half): a property test SHALL deliver 10,000 `move` events (mixed with `scroll` and `pause`) and assert zero `MultimodalInput` outputs, an empty buffer, and an ignored count equal to the number delivered. A structural test SHALL assert that `backend/fusion/` contains no Gemini or LLM import.
3. AT-03: boundary tests SHALL cover gaps of 1999 ms, 2000 ms, and 2001 ms for gesture-first (gesture before the utterance) and voice-first (deictic utterance held, then gesture), plus utterance-interval cases (gesture inside the interval, and 1999/2000/2001 ms outside either end).
4. AT-03: each fused pair SHALL yield exactly one `MultimodalInput`, exactly one `correlation_id`, and a consumed gesture.
5. A dedicated property test SHALL verify the seconds-to-milliseconds conversion against an independent integer-microsecond oracle.
6. Hypothesis properties SHALL cover: within window always fuses; outside never fuses; a gesture is consumed once; voice-only never waits for a non-deictic input; determinism; output mode consistency; and `gesture_only` is never emitted.
7. THE tests SHALL run with no network, no camera, no Gemini, and no real clock.
8. Floating-point behaviour at the 2000 ms boundary SHALL be tested with exactly representable timestamps, and any observed boundary rounding problem SHALL be reported as a plan gap and not silently adjusted.
9. AT-16 (Fusion interplay): a test with `INPUT_PATH=fusion` SHALL show that a typed non-deictic text published on `EVT_VOICE` emits `voice_only` in the same call with no gesture wait, and that typed deictic text is held up to 2000 ms and then ends `voice_only` with `target_unresolved = true`.
10. Partition tests SHALL show that a gesture of session A never pairs with a voice event of session B, that e-stop clears all partitions, that idle partitions are evicted, and that the number of partitions never exceeds the cap.
11. A pointing-episode test SHALL show that a re-emission of a consumed `event_id` is ignored and that a new `event_id` pairs with the next command.
12. Bus tests SHALL show that `EVT_FUSION_HOLD` `started` is published when a hold begins, `emitted` is published for every emitted input immediately after the corresponding `EVT_MULTIMODAL_INPUT` (never before it), and no topic outside plan §7.10 is used. Under `INPUT_PATH=direct` a router-double test SHALL show that `input_router` publishes `emitted` itself, after the input, and that `EventSync` publishes nothing.

### Requirement 11: Per-Session Partitions

**User Story:** As the owner of the public demo, I want Fusion to keep each session's gestures and held utterances apart, so that one visitor's pointing can never complete another visitor's command and memory cannot grow without bound.

#### Acceptance Criteria

1. THE Fusion module SHALL keep the gesture buffer, the consumed-id memory, the held utterance, and the partition-local counters per partition key.
2. IN `demo` mode THE partition key SHALL be the event's `session_id`; IN `local` mode THE partition key SHALL always be `None` (one partition), whatever `session_id` the event carries. In `local` mode the events carry `session_id = None` (plan X17), so the key is `None` in practice as well.
3. THE Fusion module SHALL NOT pair a gesture with a voice event of a different partition, and a deictic hold SHALL be released only by a gesture of the same partition.
4. WHEN `EVT_ESTOP` (engaged) or `EVT_FUSION_CLEAR` arrives, THE Fusion module SHALL empty all partitions (Requirement 7.1).
5. THE Fusion module SHALL evict a partition that has no held utterance and has been idle for at least `PARTITION_IDLE_MS` on the injected clock, counting its remaining buffered gestures as expired (`evicted`) and folding its counters into the aggregate. The single `None` partition of `local` mode SHALL NOT be evicted.
6. THE number of partitions SHALL never exceed the cap (`DEMO_MAX_SESSIONS` in `demo` mode, 1 in `local` mode). WHEN a new partition is needed at the cap, THE Fusion module SHALL evict the least recently active partition without a held utterance; IF every partition holds an utterance, THE Fusion module SHALL release the oldest hold as `voice_only` with `target_unresolved = true` and then evict that partition.
7. THE Fusion module SHALL set `MultimodalInput.session_id` from the voice event of the partition (Requirement 2.11) so that downstream per-session routing is preserved.
8. THE Fusion module SHALL keep no per-session counter labels, logs or metric keys that contain `session_id`.
9. THE Fusion module SHALL work with partition key `None` for events whose `session_id` is `None` in `demo` mode, and such events SHALL pair only with other `None`-keyed events.

### Requirement 12: Runtime Modes and Input Path

**User Story:** As a developer, I want Fusion to behave identically in both runtime modes and to take over typed and voice input at P7 without changing the Orchestrator contract, so that the demo keeps working while hardware features arrive.

#### Acceptance Criteria

1. THE Fusion module SHALL run in both `local` and `demo` mode, SHALL be pure Python, and SHALL import no hardware module.
2. WHILE `INPUT_PATH=direct` (P3 to P6, and whenever configured), THE `EventSync` SHALL NOT be in the path: it SHALL NOT subscribe to `EVT_GESTURE` or `EVT_VOICE`, SHALL NOT publish `EVT_MULTIMODAL_INPUT`, and SHALL report `ModuleStatus` `off` with detail `input_path_direct`.
3. WHILE `INPUT_PATH=direct`, THE interim behaviour SHALL be owned by `core/input_router.py` (spec `ai-orchestrator`): it builds the input with `input_resolver.build_input` as `voice_only`; for deictic text with nothing selected it sets `target_unresolved = true` immediately (no gesture to wait for); in demo mode an optional `selected_email_id` makes the adapter create a simulated `activate` gesture and build a `combined` input.
4. WHILE `INPUT_PATH=fusion`, THE `input_router` SHALL publish `EVT_VOICE` (preceded by the implicit `wake` signal in local mode) and THE `EventSync` SHALL decide, including the 2000 ms deictic hold. Typed local text and `POST /api/task` text SHALL behave like speech.
5. WHILE `INPUT_PATH=fusion` in `demo` mode, THE demo adapter SHALL publish the simulated `activate` gesture (with `session_id` set) on `EVT_GESTURE` before the typed voice event on `EVT_VOICE`, and Fusion SHALL pair them through the normal rules.
6. THE default of `INPUT_PATH` SHALL change from `direct` to `fusion` in both modes only after the P7 tests of this spec pass (task 8.1).
7. THE Orchestrator SHALL receive the identical `MultimodalInput` contract on either path.
8. WHILE `INPUT_PATH=direct`, THE `input_router` SHALL publish `EVT_FUSION_HOLD {state: "emitted"}` itself, right after it publishes `EVT_MULTIMODAL_INPUT` (plan §7.10), because `EventSync` is not in the path. From P7 (`INPUT_PATH=fusion`) only Fusion publishes it.

### Requirement 13: Phased Delivery

**User Story:** As the orchestrator spec owner, I want the pure helpers available in P3, so that the direct input path can be built before the hardware-dependent modules exist.

#### Acceptance Criteria

1. THE P3 part (Mon 16 Nov 2026) SHALL deliver `validate_gesture`, `validate_voice`, `is_deictic`, `DEICTIC_PATTERNS`, `distance_s`, `is_eligible`, `pick_closest` and `build_input(voice, gesture|None, now, target_unresolved) -> MultimodalInput` (plan X9; including `correlation_id` creation and the `session_id` copy) as stateless functions in `input_resolver.py` with their unit and property tests, before the P7 part exists. THE `input_router` SHALL call `build_input`, and the Part A tests SHALL cover: voice-only, combined with a given gesture, `target_unresolved` for deictic text with no gesture, `correlation_id` uniqueness, and the `session_id` copy.
2. THE `input_resolver.py` functions SHALL be pure: no state, no clock read (time enters only as the `now` argument), no event bus access, no network.
3. THE P7 part (Wed 25 Nov 2026, prerequisites P3, P5, P6) SHALL deliver `event_sync.py`, partitions, bus wiring, metrics, e-stop clear, hold timer scheduling, `ModuleStatus`, and the `INPUT_PATH` default switch.
4. THE models in `backend/fusion/models.py` SHALL be created in P1 as data-only code; THIS spec SHALL verify them against plan §7.2 (including `session_id` on `GestureEvent`, `VoiceEvent`, `MultimodalInput`) and SHALL NOT define them.
5. THE acceptance tests AT-01 (full fake-clock test on `EventSync`), AT-02 (Fusion half) and AT-03 SHALL be completed in the P7 part; the AT-01 behaviour under `INPUT_PATH=direct` (non-deictic text yields a `voice_only` input immediately) SHALL be tested in the P3 part through `build_input` and a router double; the AT-16 interplay SHALL be exercised in both parts (direct in P3 through `build_input`, fusion in P7).

### Requirement 14: Event Bus Contract and Module Status

**User Story:** As a maintainer, I want Fusion to use only the plan's closed topic set, so that presence, the orchestrator and the status aggregator can rely on it.

#### Acceptance Criteria

1. WHILE `INPUT_PATH=fusion`, THE Fusion module SHALL subscribe to `EVT_GESTURE`, `EVT_VOICE`, `EVT_FUSION_CLEAR` and `EVT_ESTOP`, and to no other topic.
2. THE Fusion module SHALL publish `MultimodalInput` objects on `EVT_MULTIMODAL_INPUT`, `{state: "started"|"emitted"}` on `EVT_FUSION_HOLD`, and its `ModuleStatus` on `EVT_MODULE_STATUS`, and on no other topic.
3. WHEN a deictic hold begins, THE Fusion module SHALL publish `EVT_FUSION_HOLD {state: "started"}`.
4. WHENEVER the Fusion module emits a `MultimodalInput` (immediately, on pairing, or on hold expiry), IT SHALL publish `EVT_MULTIMODAL_INPUT` first and then `EVT_FUSION_HOLD {state: "emitted"}` right after it (plan §7.10).
5. THE Fusion module SHALL NOT publish `EVT_FUSION_HOLD` or any other message for a cleared hold (Requirement 7.2).
6. THE Fusion module SHALL publish `ModuleStatus` `starting` while subscribing, `ready` once wired, `degraded` with a detail when handler exceptions have been caught, `off` when `INPUT_PATH=direct` or after shutdown (interim, plan gap G5).
7. THE `EVT_FUSION_HOLD` payload SHALL contain only `state`; Fusion SHALL NOT add `session_id` or transcript text to it.
8. THE Fusion module SHALL publish nothing for a rejected or ignored event.
