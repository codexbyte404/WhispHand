# Design Document

## Overview

Fusion turns two event streams into one `MultimodalInput` stream. It is a pure, deterministic state machine. Per partition (one per `session_id` in demo mode, one `None` partition in local mode) it keeps three pieces of state: a bounded gesture buffer, at most one held utterance, and a small memory of consumed gesture ids. All time decisions use event timestamps and an injected clock. Fusion is pure Python with no hardware dependency, so it runs in both runtime modes (plan §2.4, §7.11).

Authoritative source is `docs/architecture-plan.md` (v2.1). Models are defined in plan §7.2 and created data-only in P1. This document does not redefine them; it lists the fields Fusion reads and writes.

Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST.

### Two delivery phases

| | P3 part (Mon 16 Nov 2026, with `ai-orchestrator`) | P7 part (Wed 25 Nov 2026; prerequisites P3, P5, P6) |
|---|---|---|
| Files | `input_resolver.py` (+ verify `models.py`) | `event_sync.py`, bus wiring |
| Content | `validate_gesture`, `validate_voice`, `is_deictic`, `DEICTIC_PATTERNS`, `distance_s`, `is_eligible`, `pick_closest`, `build_input`, `correlation_id` creation | `EventSync`, partitions, deictic hold and timer scheduling, metrics, e-stop clear, `ModuleStatus`, switch `INPUT_PATH` default `direct` → `fusion` in both modes |
| Consumer | `core/input_router.py` with `INPUT_PATH=direct` calls `build_input` | Orchestrator receives `EVT_MULTIMODAL_INPUT` from Fusion |
| Tests | Unit and property tests of the pure helpers | AT-01, AT-02 (Fusion half), AT-03, AT-16 interplay, partition and episode tests |

Why the split: `core/input_router.py` (owned by `ai-orchestrator`, created in P3) needs `build_input` so the demo works before hardware modules exist (plan D16, §12.1).

### Input paths

```mermaid
flowchart LR
    subgraph direct["INPUT_PATH=direct (P3 to P6) - EventSync NOT in the path"]
        R1[input_router] -- "build_input" --> IR1[input_resolver]
        R1 -- "EVT_MULTIMODAL_INPUT" --> O1[Orchestrator]
    end
    subgraph fusion["INPUT_PATH=fusion (default from P7, both modes)"]
        R2[input_router] -- "EVT_VOICE" --> ES[EventSync]
        V[vision / demo adapter] -- "EVT_GESTURE" --> ES
        ES -- "EVT_MULTIMODAL_INPUT" --> O2[Orchestrator]
    end
```

Under `INPUT_PATH=direct` the interim behaviour is owned by `input_router`, not by Fusion: it builds a `voice_only` input; for deictic text with nothing selected it sets `target_unresolved = true` immediately (no gesture exists to wait for); in demo mode an optional `selected_email_id` makes the adapter create a simulated `activate` gesture and `build_input` produces `combined`. `input_router` also publishes `EVT_FUSION_HOLD {state: "emitted"}` right after `EVT_MULTIMODAL_INPUT`, because Fusion is not in the path. `EventSync` does not subscribe, does not publish and reports `ModuleStatus` `off` with detail `input_path_direct`. Under `INPUT_PATH=fusion` the router publishes `EVT_VOICE` (preceded by the implicit `wake` in local mode) and Fusion decides, including the 2000 ms deictic hold. Typed local text and `POST /api/task` text behave like speech. The Orchestrator receives the identical `MultimodalInput` contract on both paths.

## Architecture

```mermaid
flowchart LR
    V[Vision, local] -- "EVT_GESTURE: activate, click only" --> BUS[(Event bus)]
    AD[Demo adapter, demo] -- "EVT_GESTURE: simulated activate, session_id set" --> BUS
    IRT[input_router] -- "EVT_VOICE: final only" --> BUS
    SEC[Security] -- "EVT_ESTOP, EVT_FUSION_CLEAR" --> BUS
    BUS --> ES[EventSync: partitions]
    ES --> IR[input_resolver]
    IR --> M[models]
    ES -- "EVT_FUSION_HOLD, EVT_MULTIMODAL_INPUT, EVT_MODULE_STATUS" --> BUS
    BUS --> ORCH[Orchestrator]
    BUS --> PRES[PresenceController]
```

Layering (plan §7.8, rules 1, 2, 10): Vision publishes only `activate` and `click`. Fusion is the only consumer of gesture and voice events (once `INPUT_PATH=fusion`) and never calls an LLM. Fusion imports only `fusion.*`, the standard library, Pydantic, `core.event_bus` and `core.types`. `input_resolver.py` imports only `fusion.models`, the standard library and Pydantic. It never imports orchestrator, execution, MCP, LLM, security, vision, voice, demo, or any hardware package.

Responsibilities by file:

| File | Phase | Responsibility |
|---|---|---|
| `models.py` | P1 (verified here) | Pydantic models from plan §7.2: `GestureEvent`, `VoiceEvent`, `ScreenTargetRequest`, `EmailRef`, `ScreenTarget`, `MultimodalInput`, each carrying the §7.2 fields including `session_id`. `ParsedIntent` is imported under `TYPE_CHECKING` only. This spec defines no model. |
| `input_resolver.py` | P3 | Pure functions: validation, deictic classification, distance computation, selection of the closest eligible gesture, construction of `MultimodalInput` (including `correlation_id` and the `session_id` copy). No state, no clock read, no bus. |
| `event_sync.py` | P7 | Stateful `EventSync`: partitions, buffer, hold, consumed-id memory, metrics, e-stop clear, partition eviction, bus wiring, hold timer scheduling, `ModuleStatus`. Holds the injected `Clock`. |

Clock assumption (documented, plan §2.3 uses event timestamps from two sources): in `local` mode the Vision timestamps (backend) and the browser-captured voice timestamps (`started_at`, `timestamp`) come from one machine clock, so Fusion applies no offset. In `demo` mode typed and simulated pointing events are stamped by the backend, which removes skew. Remote browsers are never a timestamp source for pairing.

## Components and Interfaces

### Constants (defaults; overridable through configuration)

```
CORRELATION_WINDOW_MS = 2000          # plan §2.3
FUSION_GESTURE_TYPES  = {"activate", "click"}
GESTURE_BUFFER_MAX    = 8             # per partition
PARTITION_IDLE_MS     = 15000         # plan §7.11
PARTITION_CAP         = DEMO_MAX_SESSIONS (demo, plan §7.11 default 200) | 1 (local)
DEICTIC_PATTERNS      = [ ...see default list below... ]
```

### input_resolver functions (P3, shape only)

```
validate_gesture(raw) -> GestureEvent | Rejected(reason)       # reason: type | malformed
validate_voice(raw)   -> VoiceEvent   | Rejected(reason)       # reason: partial | malformed
is_deictic(transcript, patterns) -> bool
distance_s(g, v) -> float
is_eligible(g, v, window_ms) -> bool
pick_closest(buffer, v, window_ms) -> GestureEvent | None
build_input(voice, gesture|None, now, target_unresolved, new_id=uuid4_hex) -> MultimodalInput   # plan X9
```

`build_input` sets `session_id = v.session_id`, `correlation_id = new_id()`, `timestamp = now`, and `screen_target = fused_intent = None`. `new_id` is an optional injection point for tests; the default is `uuid.uuid4().hex`. The four positional arguments are the plan X9 signature; `new_id` is an optional extra with a default and does not change the contract. `input_router` (P3) is the first caller (`INPUT_PATH=direct`); it may call `validate_voice` before `build_input`.

### EventSync interface (P7, shape only)

```
EventSync(clock, publish, patterns=DEICTIC_PATTERNS, window_ms=2000, buffer_max=8,
          partition_by_session: bool, partition_cap: int, idle_ms=15000)
  on_gesture(raw)  -> None        # EVT_GESTURE subscriber
  on_voice(raw)    -> None        # EVT_VOICE subscriber
  on_clear()       -> None        # EVT_FUSION_CLEAR subscriber, and EVT_ESTOP with engaged=true
  poll()           -> None        # releases expired holds, evicts idle partitions, using clock.now()
  next_deadline()  -> float|None  # earliest hold deadline over all partitions
  metrics()        -> dict[str,int]
Clock: now() -> float             # seconds
publish(topic, payload) -> None   # event bus publish, called after the decision, outside the lock
```

`partition_by_session` is `True` in demo mode and `False` in local mode (the key is then always `None`). Both flags come from `config.py` through constructor arguments. `poll()` and `next_deadline()` let the runtime arm one loop timer for the earliest hold deadline; tests drive a fake clock and call `poll()` directly. Every public method takes one internal lock; decisions produce an ordered list of bus messages that are published after the lock is released, in decision order, so the capture thread and the async loop cannot interleave inside a decision and publishing cannot re-enter Fusion under the lock.

### Partition state (internal)

```
Partition(key)
  buffer: ordered map event_id -> (GestureEvent, seq)      # max 8
  consumed_ids: deque(maxlen=8)
  held: (VoiceEvent, deadline)|None
  newest_event_ts: float|None
  last_active: float                                       # clock time of last event in this partition
  counters: partition-local, folded into the aggregate on eviction or clear
partitions: dict[key -> Partition]                         # len <= PARTITION_CAP
aggregate counters: ignored_gestures{type,malformed,duplicate_consumed},
                    expired_gestures{window,overflow,estop,evicted},
                    rejected_voice{partial,malformed}, holds, partitions_evicted
gauge: partitions_active
```

Key derivation: `key = event.session_id if partition_by_session else None`. A voice event and a gesture pair only when keys are equal. Local mode (plan X17): `VoiceEvent.session_id` and `GestureEvent.session_id` are `None`, so the key is `None`; the code still forces the key to `None` when `partition_by_session` is false. Demo mode uses real session ids. `MultimodalInput.session_id` copies `voice.session_id`.

### Correlation (pseudocode)

```
distance_s(g, v):
    if v.started_at <= g.timestamp <= v.timestamp: return 0
    return min(abs(g.timestamp - v.started_at), abs(g.timestamp - v.timestamp))

is_eligible(g, v): distance_s(g, v) * 1000 <= CORRELATION_WINDOW_MS     # inclusive

pick_closest(buf, v):
    cands = [g for g in buf if is_eligible(g, v)]
    sort key = (distance_s asc, g.timestamp desc, buffered_seq desc)
    return first or None
```

### Event handling (pseudocode, P7)

```
on_gesture(raw):
    g = validate_gesture(raw)                       # type, position, ids, landmarks, session_id type
    if rejected: count ignored(reason); return
    p = partition_for(g.session_id)                 # may create, may evict (see below)
    p.last_active = clock.now()
    if g.event_id in p.consumed_ids: count ignored(duplicate_consumed); return   # same episode re-emission
    reference = max(p.newest_event_ts, g.timestamp); p.newest_event_ts = reference
    if g.event_id in p.buffer: p.buffer[g.event_id].timestamp = max(old, g.timestamp)   # re-emission
    else: p.buffer.add(g)
    evict(p, older than reference - window)  -> count expired(window)
    while len(p.buffer) > 8: drop oldest -> count expired(overflow)
    if p.held is not None and is_eligible(g, p.held.voice) and clock.now() <= p.held.deadline:
        fuse(p, p.held.voice, g); p.held = None

on_voice(raw):
    v = validate_voice(raw)                         # is_final, transcript, ordering, session_id type
    if rejected: count rejected_voice(reason); return
    p = partition_for(v.session_id)
    p.last_active = clock.now()
    if p.held is not None: release_hold_unresolved(p)   # emit held as voice_only, target_unresolved
    g = pick_closest(p.buffer, v)
    if g is not None: fuse(p, v, g); evict(p, relative to v.started_at); return
    if is_deictic(v.transcript): p.held = Held(v, deadline = clock.now() + window); count holds; publish(EVT_FUSION_HOLD started); return
    emit(build_input(v, None, clock.now(), target_unresolved=False))
    evict(p, relative to v.started_at)

poll():
    for p in partitions: if p.held is not None and clock.now() > p.held.deadline: release_hold_unresolved(p)
    sweep_idle()

fuse(p, v, g): remove g from p.buffer; p.consumed_ids.append(g.event_id); emit(build_input(v, g, ...))
release_hold_unresolved(p): emit(build_input(p.held.voice, None, now, target_unresolved=True)); p.held = None
emit(m): publish(EVT_MULTIMODAL_INPUT, m); publish(EVT_FUSION_HOLD {state:"emitted"})    # plan §7.10: emitted right after the input

on_clear(): for every partition: count expired(estop) per buffered gesture, count cleared hold; empty buffer, consumed_ids, held; no emission, no EVT_FUSION_HOLD; fold counters; drop all non-None partitions (keep the single None partition, emptied)
```

Order inside `on_gesture`: the hold check runs after the buffer insert and the eligibility test uses the utterance interval, so a gesture whose timestamp lies before the utterance (late delivery) can still release a hold when eligible. The deadline test is inclusive (`now <= deadline`), and `poll()` releases only when `now > deadline`, so a gesture arriving exactly at the deadline fuses.

### Partition lifecycle and bounds

```
partition_for(session_id):
    key = session_id if partition_by_session else None
    if key in partitions: return it
    if len(partitions) >= PARTITION_CAP:
        victim = least recently active partition with held is None
        if none: victim = partition with the oldest hold; release_hold_unresolved(victim)   # nothing is lost silently
        evict(victim)                                    # buffered gestures counted expired(evicted)
    create and return Partition(key)

sweep_idle():          # on every public call and in poll()
    for p in partitions where key is not None and p.held is None and clock.now() - p.last_active >= PARTITION_IDLE_MS:
        evict(p)       # counters folded, partitions_evicted += 1
```

`PARTITION_IDLE_MS = 15000` exceeds the pointing episode length (3000 ms, plan §2.2) plus the correlation window, so consumed ids outlive every re-emission of their episode. The price is stated: an utterance that ends more than 15 s after the last event of its partition cannot fuse with an evicted gesture. The memory bound is `PARTITION_CAP × (8 gestures + 8 ids + 1 held)`.

### Default `DEICTIC_PATTERNS` (configurable, case-insensitive, matched on the normalized transcript)

```
\b(reply|respond|answer)\s+to\s+(this|that|these|those|it)\b
\b(open|read|summari[sz]e|explain|show|select|click|check|look\s+at)\s+(this|that|these|those|it)\b
\b(what|who)\s+(is|are|s)\s+(this|that|these|those)\b
```

Normalization: lowercase, replace punctuation with spaces, collapse whitespace (so "what's this" becomes "what s this"). A verb must sit directly before the demonstrative, so a relative-clause "that" after a noun does not match.

### Example utterances

| Utterance | Deictic? | No gesture buffered | Eligible gesture buffered or arrives within hold |
|---|---|---|---|
| "reply to this" | yes | Held up to 2000 ms; on expiry `voice_only`, `target_unresolved=true` | `combined` (immediately if buffered; on arrival if held) |
| "open gmail" | no | `voice_only` immediately, `target_unresolved=false` | `combined` if a gesture is buffered at arrival; a later gesture never fuses |
| "draft an email that says hello" | no | `voice_only` immediately | `combined` if a gesture is buffered at arrival |
| "what is this" | yes | Held; on expiry `voice_only`, `target_unresolved=true` | `combined` |
| "summarize that email" | yes | Held; on expiry `voice_only`, `target_unresolved=true` | `combined` |

### Event bus contract (plan §7.10, closed set)

| Direction | Topic | Payload | Rule |
|---|---|---|---|
| subscribe | `EVT_GESTURE` | `GestureEvent` | `activate`, `click` accepted; others counted and dropped |
| subscribe | `EVT_VOICE` | `VoiceEvent` | final only; published by `input_router` when `INPUT_PATH=fusion` |
| subscribe | `EVT_FUSION_CLEAR` | none | clears all partitions |
| subscribe | `EVT_ESTOP` | `{engaged, source, since}` | `engaged=true` clears all partitions; `false` is ignored |

Fusion does not subscribe to `EVT_TASK_CANCEL`. A task cancel leaves Fusion state unchanged; e-stop clears buffers through `EVT_FUSION_CLEAR` and `EVT_ESTOP` only.
| publish | `EVT_MULTIMODAL_INPUT` | `MultimodalInput` | exactly one per accepted final voice event |
| publish | `EVT_FUSION_HOLD` | `{state: "started"\|"emitted"}` | `started` when a deictic hold begins; `emitted` for every emitted input (immediately, on pairing, on hold expiry), published right after `EVT_MULTIMODAL_INPUT`; nothing for cleared holds |
| publish | `EVT_MODULE_STATUS` | `{module: "fusion", ModuleStatus}` | `starting` → `ready`; `degraded` with detail after caught handler exceptions; `off` (`input_path_direct`) when not in the path |

Presence consumes `EVT_FUSION_HOLD` (`fusion_hold_started`, `fusion_emitted`); under `INPUT_PATH=direct` `EventSync` is not in the path, so `input_router` (owned by `ai-orchestrator`) publishes `{state: "emitted"}` itself, right after it publishes `EVT_MULTIMODAL_INPUT` (plan §7.10). From P7 Fusion publishes it, in the same order.

### Pointing episodes (plan §2.2)

One episode keeps one `event_id`, refreshed every 500 ms for at most 3000 ms. While the event is buffered, a re-emission only updates its timestamp. After it was fused, the id sits in the consumed-id memory, so later re-emissions of the same episode are ignored (`duplicate_consumed`) and cannot pair with a second command. A second command during the same episode finds no gesture: non-deictic emits `voice_only`, deictic is held and ends `target_unresolved`. After another 600 ms dwell Vision starts a new episode with a new `event_id`; it is buffered normally and pairs with the next command.

## Data Models

Plan §7.2 is the single source. Fields that Fusion reads and writes:

```
GestureEvent (read)
  event_id: str
  type: "move"|"click"|"scroll"|"pause"|"activate"     # only activate, click accepted
  position: (int,int)|None                              # required for accepted types
  confidence: float [0,1]
  timestamp: float                                      # unix s
  dwell_ms: int|None                                    # not used by Fusion
  hand_landmarks: list|None                             # must be None
  session_id: str|None                                  # partition key in demo mode; None for real gestures

VoiceEvent (read)
  utterance_id: str; transcript: str; confidence: float
  is_final: bool                                        # must be true
  started_at: float; timestamp: float                   # unix s, started_at <= timestamp
  source: "speech_local"|"speech_cloud"|"typed"
  session_id: str|None                                  # partition key in demo mode; copied to MultimodalInput

ScreenTargetRequest (written when a gesture is fused)
  x: int; y: int; source_event_id: str
  source: "point"|"click"; captured_at: float

MultimodalInput (written)
  correlation_id: str                 # uuid4 hex, == task_id
  timestamp: float                    # emission time from the clock
  mode: "combined"|"voice_only"
  session_id: str|None                # copied from voice.session_id. Internal only, never sent to a client
  voice: VoiceEvent
  gesture: GestureEvent|None
  screen_target_request: ScreenTargetRequest|None
  target_unresolved: bool
  screen_target: None                 # always None from Fusion
  fused_intent: None                  # always None from Fusion
```

Mapping: `activate` → `source = "point"`, `click` → `source = "click"`, `x, y = gesture.position`, `source_event_id = gesture.event_id`, `captured_at = gesture.timestamp`.

Models exist from P1 (data-only). Task 1 verifies them against plan §7.2; if a field is missing the plan is changed first, never this spec.

Emission-mode truth table:

| Eligible gesture at decision (same partition) | Deictic | Result |
|---|---|---|
| yes | any | `combined` |
| no | no | `voice_only`, `target_unresolved=false` |
| no | yes | hold; on gesture within deadline `combined`; on expiry `voice_only`, `target_unresolved=true` |

## Correctness Properties

### Property 1: Only activate and click enter the buffer
For any gesture event whose `type` is not in `FUSION_GESTURE_TYPES`, Fusion emits nothing, buffers nothing, and increments the ignored counter by one.
**Validates: Requirements 1.2, 1.3, 1.4**

### Property 2: Partial voice never enters Fusion
For any `VoiceEvent` with `is_final = false`, Fusion emits nothing, holds nothing, and increments `rejected_voice{partial}`.
**Validates: Requirements 1.5, 1.6**

### Property 3: Malformed input is rejected without raising
For any generated malformed gesture or voice payload (including a non-string, non-None `session_id`), the handler returns without raising, emits nothing, publishes nothing, and increments the matching counter.
**Validates: Requirements 1.7, 1.8, 1.9, 1.11, 14.8**

### Property 4: No gesture_only emission
For any event sequence, every emitted `MultimodalInput.mode` is `combined` or `voice_only`, and every emission has a non-None `voice`.
**Validates: Requirements 2.1, 2.2**

### Property 5: Output mode consistency
For any emitted input: `combined` implies `gesture` is set, `screen_target_request` matches the gesture, and `target_unresolved = false`; `voice_only` implies `gesture = None` and `screen_target_request = None`; `screen_target` and `fused_intent` are always None; `target_unresolved = true` implies `voice_only`; `session_id` equals `voice.session_id`.
**Validates: Requirements 2.3, 2.4, 2.5, 2.6, 2.7, 2.11**

### Property 6: One output and one correlation id per utterance
For any sequence, each accepted final voice event produces exactly one `MultimodalInput` (once any hold has ended), and all emitted `correlation_id` values are distinct 32-character hex strings.
**Validates: Requirements 2.8, 2.10**

### Property 7: Within the window always fuses
For any buffered gesture and any utterance of the same partition with `distance_s * 1000 ≤ 2000`, the utterance (arriving while the gesture is buffered, or while it is held) emits `combined` with that gesture, when it is the closest eligible gesture.
**Validates: Requirements 3.1, 3.3, 3.4, 3.8, 5.4**

### Property 8: Outside the window never fuses
For any gesture and utterance with `distance_s * 1000 > 2000`, no `combined` input contains that pair.
**Validates: Requirements 3.3, 3.4, 5.6, 5.7**

### Property 9: Seconds-to-milliseconds conversion
For gesture and utterance timestamps generated as integer microseconds, the fuse decision equals the integer oracle `distance_us ≤ 2_000_000`, so a seconds-vs-milliseconds regression fails. This property also holds for the pure `is_eligible` helper alone (P3 part).
**Validates: Requirements 3.2, 10.5**

### Property 10: Closest eligible gesture wins
For any set of eligible gestures, the fused gesture has the minimum `distance_s`; ties go to the greater timestamp, then the later buffered gesture.
**Validates: Requirements 3.5, 3.6**

### Property 11: A gesture is consumed once
For any sequence, no gesture `event_id` appears in more than one emitted `combined` input, and a late re-emission of a consumed id is ignored.
**Validates: Requirements 3.7, 6.7, 6.8**

### Property 12: Voice-only never waits for non-deictic input
For any non-deictic final voice event (speech or typed) with no eligible buffered gesture, the `voice_only` input is emitted during the call that delivered it, and no later gesture changes that outcome.
**Validates: Requirements 4.1, 4.2, 4.3, 4.5**

### Property 13: Deictic hold bounds
For any deictic utterance with no eligible buffered gesture, exactly one input is emitted; it is `combined` if an eligible gesture of the same partition arrives with `clock ≤ deadline`, otherwise `voice_only` with `target_unresolved = true` when `clock > deadline` is observed; and a hold never outlives `CORRELATION_WINDOW_MS` of clock time without `poll()` releasing it.
**Validates: Requirements 5.3, 5.4, 5.5, 5.6, 5.8**

### Property 14: One hold at a time per partition
For any sequence with two deictic utterances in one partition, the first is emitted as `voice_only` with `target_unresolved = true` no later than the arrival of the second.
**Validates: Requirements 5.9, 5.10**

### Property 15: Buffer is bounded and time-evicted
For any gesture sequence, `len(buffer) ≤ 8` per partition at all times, and after every gesture insert no buffered gesture of that partition is older than the window relative to its newest event time.
**Validates: Requirements 6.1, 6.2, 6.3, 6.4**

### Property 16: Unpaired gestures expire silently
For any sequence of gestures with no utterance, the number of emitted inputs, `EVT_FUSION_HOLD` messages and activity messages is zero.
**Validates: Requirements 6.5**

### Property 17: Re-emission does not duplicate
For any `activate` event delivered k times with the same `event_id`, the buffer contains one entry whose timestamp equals the largest delivered timestamp.
**Validates: Requirements 6.6, 6.8**

### Property 18: Emergency stop clears everything
After `EVT_ESTOP` (engaged) or `EVT_FUSION_CLEAR`, the buffer, consumed-id memory and held utterance of every partition are empty, no held utterance is emitted, no `EVT_FUSION_HOLD` is published, and a later utterance cannot fuse with a pre-stop gesture. `EVT_ESTOP` with `engaged = false` changes nothing.
**Validates: Requirements 7.1, 7.2, 7.7, 11.4, 14.5**

### Property 19: Determinism
For any event and clock sequence, running it twice yields identical decisions (emit or not, mode, fused `event_id`, `target_unresolved`, `session_id`, order), ignoring `correlation_id` and `MultimodalInput.timestamp` values that come from the same fake clock.
**Validates: Requirements 3.9, 8.5**

### Property 20: Metrics are monotonic and aggregated
For any event sequence, every counter is non-decreasing (including across partition eviction), counters equal the number of corresponding observed events, and no counter key contains a session id or transcript text.
**Validates: Requirements 9.1, 9.2, 9.3, 9.4, 9.5**

### Property 21: Import boundary
For the `backend/fusion/` source tree, no module imports `orchestrator`, `execution`, `mcp_server`, `llm`, `security`, `vision`, `voice`, `demo`, `google.genai`, a network library or a hardware package; `input_resolver.py` imports only `fusion.models`, the standard library and Pydantic.
**Validates: Requirements 8.1, 8.2, 8.3, 8.8**

### Property 22: Session isolation
For any interleaving of gestures and voice events of two or more sessions in demo mode, every `combined` input pairs a gesture and a voice event of the same `session_id`; a held utterance is released only by a gesture of its own session; and `MultimodalInput.session_id` equals the voice event's `session_id`.
**Validates: Requirements 2.11, 11.1, 11.2, 11.3, 11.7, 11.9**

### Property 23: Partitions are bounded
For any sequence of events over any number of distinct session ids, the number of partitions never exceeds the cap, idle partitions without a hold are evicted after `PARTITION_IDLE_MS`, no held utterance is silently lost at the cap (it is emitted as `voice_only` with `target_unresolved = true`), and local mode always has exactly one `None` partition.
**Validates: Requirements 11.5, 11.6, 9.5**

### Property 24: Pointing episode
For any event sequence, once a gesture `event_id` is fused, every later re-emission of that id is ignored and a second utterance cannot fuse with it, while a gesture with a new `event_id` can fuse with the next utterance.
**Validates: Requirements 6.7, 6.10, 6.11**

### Property 25: Bus publications
For any event sequence under `INPUT_PATH=fusion`, every `EVT_MULTIMODAL_INPUT` is immediately followed by exactly one `EVT_FUSION_HOLD {emitted}`, no `EVT_TASK_CANCEL` subscription exists, every `{started}` corresponds to a held utterance, and only topics from plan §7.10 are used. Under `INPUT_PATH=direct` `EventSync` publishes and subscribes to nothing.
**Validates: Requirements 7.8, 12.2, 12.8, 14.1, 14.2, 14.3, 14.4, 14.7**

### Property 26: Pure helper contract
For any inputs, `build_input` is a pure function of its arguments: it copies `voice.session_id`, sets `screen_target` and `fused_intent` to None, creates a 32-character hex `correlation_id`, reads no clock and touches no bus.
**Validates: Requirements 2.8, 2.9, 2.11, 13.1, 13.2**

## Error Handling

| Condition | Behaviour | Surface |
|---|---|---|
| Gesture type outside `FUSION_GESTURE_TYPES` | Discard; `ignored_gestures{type}` | Metric only |
| Gesture malformed (no position, bad timestamp, landmarks present, confidence out of range, empty id, bad `session_id`) | Discard; `ignored_gestures{malformed}` | Metric only |
| Gesture re-emission of a consumed id | Discard; `ignored_gestures{duplicate_consumed}` | Metric only |
| Voice partial | Discard; `rejected_voice{partial}` | Metric only |
| Voice malformed (empty transcript, bad timestamps, `started_at > timestamp`, unknown source, bad `session_id`) | Discard; `rejected_voice{malformed}` | Metric only |
| Handler exception | Caught at the handler boundary, counted as malformed, logged with ids only, `ModuleStatus` `degraded` | Log, status, no raise |
| Hold expiry | `voice_only` with `target_unresolved = true`; the Orchestrator asks the user to point again | Via `MultimodalInput` |
| Emergency stop or `EVT_FUSION_CLEAR` | All partitions cleared without emission | Metric `expired_gestures{estop}` |
| Active task | Fusion still emits; Orchestrator drops with `busy` | Orchestrator |
| Partition cap reached | Least recently active partition without a hold is evicted; if all hold, the oldest hold is released as unresolved first | Metrics `expired_gestures{evicted}`, `partitions_evicted` |
| `INPUT_PATH=direct` | `EventSync` is not wired; `input_router` builds inputs | `ModuleStatus` `off` |

Edge cases:

| Case | Behaviour |
|---|---|
| Multiple gestures in window | The closest by utterance-interval distance fuses; the others stay buffered until they expire. A second utterance can use them. |
| Voice before gesture, non-deictic | `voice_only` immediately. The later gesture never fuses and expires silently. |
| Voice before gesture, deictic | Held up to 2000 ms; a gesture eligible by the interval rule fuses. |
| Two utterances, one gesture | The first utterance consumes the gesture. The second sees none: non-deictic emits `voice_only`; deictic is held and ends `target_unresolved`. |
| Two sessions, one gesture each | Each gesture can pair only with its own session's utterance. |
| Typed source | Same rules as speech. A typed event has `started_at == timestamp`, so only a gesture within 2000 ms of that instant fuses. Non-deictic typed text never waits. |
| Demo selected email, non-deictic text ("open gmail" + selected row) | Adapter gesture is buffered first, so the input is `combined` (consistent with the direct path). |
| `POST /api/task` with deictic text, no selection | Held up to 2000 ms (inside the handler's 3 s wait for the `MultimodalInput`), then `voice_only` with `target_unresolved = true`. |
| Malformed events | Rejected and counted; never raise. |
| Gesture timestamp in the future relative to the clock | Accepted; eligibility uses event timestamps only. |
| Long utterance (6 s) with gesture at 3 s | Distance 0; fuses (interval rule), provided the partition was not evicted (idle limit 15 s). |
| Gesture arrives after hold expiry | Buffered; expires silently if unpaired. |
| `activate` re-emission, same `event_id` | Timestamp updated, no second entry (buffered) or ignored (consumed). |
| Exactly 8 buffered, 9th arrives | Oldest evicted, counted `expired_gestures{overflow}`. |
| Voice event in local mode | `session_id` is `None` (plan X17); single `None` partition; `None` copied to the output. |

### Plan gaps and conflicts (reported, not fixed here)

Resolved in plan v2.1 and removed from this list: the Fusion config keys (`FUSION_GESTURE_TYPES`, `GESTURE_BUFFER_MAX`, `PARTITION_IDLE_MS`, `DEICTIC_PATTERNS`, plan §7.11), the local owner key (X17), the `EVT_FUSION_HOLD` producer under `direct` and its ordering (§7.10), and the `submit_typed` wording (§2.4). Remaining items keep their original numbers. G5, G6, G7 and G11 are design decisions of this spec that the plan does not contradict (the plan owner may adopt them); G8 and G10 remain genuinely open.

- **G5.** The plan gives no `ModuleStatus` semantics for Fusion. Interim rule (gap G5): `starting`, `ready`, `degraded` (caught handler exceptions), `off` (`input_path_direct` or shutdown).
- **G6.** The plan defines no metric mechanism or names; names here are local to this spec.
- **G7.** The plan §2.2 says "deictic wording" but defines no patterns; the default list here is this spec's.
- **G8.** Floating point: unix-second floats near 1.7e9 have about 0.24 µs resolution, so `distance_s * 1000 ≤ 2000` can misjudge a gap that is exactly 2000 ms with non-representable timestamps. The plan formula is implemented unchanged; tests use representable values and any problem is reported.
- **G10.** Plan §7.8 allows Fusion imports of "models, stdlib, event bus" while `MultimodalInput.fused_intent` references `ParsedIntent` from `voice/command_schema.py`. Resolved with a type-only import; the plan owner should confirm.
- **G11.** The plan does not say what happens to a second utterance that arrives during a hold. Interim rule (gap G11): the first is flushed as `voice_only` with `target_unresolved = true` before the second is processed.

## Testing Strategy

Tools: pytest and Hypothesis with a fake `Clock` and a fake bus. No network, camera, Gemini, or real clock. Test files: `backend/tests/test_fusion.py`, `backend/tests/test_properties.py`.

Timestamp strategy: boundary tests use an integer-valued base such as `1_000_000.0` and offsets of exactly `2.0` seconds so that 2000 ms is exact; 1999 and 2001 use `1.999` and `2.001`. Property tests generate integer microsecond timestamps and compare against an integer oracle, excluding values within 1 µs of the boundary except in the dedicated exact-boundary test.

### Phase P3 tests (pure helpers, Mon 16 Nov 2026)

| Test | Covers |
|---|---|
| `validate_gesture`/`validate_voice` accept and reject tables, never raise | 1.2, 1.3, 1.5 to 1.9, 1.11 |
| `distance_s`, `is_eligible` at 1999/2000/2001 ms; integer-microsecond oracle (Property 9) | 3.1 to 3.4, 10.5 |
| `pick_closest` tie-breaks (Property 10) | 3.5, 3.6 |
| `is_deictic` example table (five rows) | 5.1, 5.2 |
| `build_input`: modes, `screen_target_request`, `session_id` copy, uuid4 hex, purity (Properties 5, 26) | 2.3 to 2.9, 2.11, 13.2 |
| `build_input` cases the router depends on: voice-only; combined with a given gesture; `target_unresolved=True` for deictic text with no gesture; `correlation_id` uniqueness over many calls; `session_id` copied from the voice event | 2.3, 2.5, 2.7, 2.8, 2.11, 13.1 |
| Contract check used by `input_router`: typed voice event through `build_input` gives `voice_only`; deictic typed text with `target_unresolved=True`; demo `combined` with a simulated gesture | 12.3, 13.1 |
| AT-01 behaviour under `direct` (router double + `build_input`): non-deictic text yields a `voice_only` input immediately, no wait; the router double publishes `emitted` after the input | 4.1, 12.3, 12.8, 13.5 | AT-01 (direct), AT-16 |

### Phase P7 tests (EventSync, Wed 25 Nov 2026)

| Test | Covers | Plan |
|---|---|---|
| Voice-only `open gmail`, fake clock, no gesture, on `EventSync` (full AT-01): `emit_time − arrival ≤ 100 ms` | 4.1, 4.2, 10.1 | AT-01 |
| 10,000 `move`/`scroll`/`pause` events: 0 outputs, empty buffer, ignored = 10,000 | 1.3, 1.4, 10.2 | AT-02 |
| Structural import scan of `backend/fusion/` (no LLM, no network, no hardware) | 8.1, 8.2, 8.8, 10.2 | AT-02, AT-17 |
| Gesture-first gaps 1999, 2000, 2001 ms | 3.3, 3.4, 10.3 | AT-03 |
| Voice-first (deictic hold) gaps 1999, 2000, 2001 ms, with gesture arrival at deadline | 5.4, 5.6, 10.3 | AT-03 |
| Utterance-interval: inside, 1999/2000/2001 outside `started_at`, 1999/2000/2001 outside `timestamp` | 3.1, 3.8, 10.3 | AT-03 |
| One `MultimodalInput`, one `correlation_id`, gesture consumed after each fused pair | 2.8, 2.10, 3.7, 10.4 | AT-03 |
| Typed non-deictic: immediate; typed deictic: held ≤ 2000 ms then unresolved | 4.3, 10.9, 12.4 | AT-16 |
| Demo adapter fake: simulated `activate` (session set) on `EVT_GESTURE`, then typed voice: `combined` | 12.5 | AT-16 |
| Edge-case table rows, including second deictic during a hold | 5.9, 6.x, 7.x | — |
| Pointing episode: re-emission of consumed id ignored; new id pairs with next command | 6.7, 6.10, 6.11, 10.11 | plan §2.2 |
| Two sessions interleaved: no cross-pairing; hold released only by own session; `session_id` copied | 11.1 to 11.3, 11.7, 10.10 | AT-20 (Fusion part) |
| Idle eviction after 15000 ms; cap enforced; hold at cap released not lost; local single partition | 11.5, 11.6, 10.10 | AT-20 (Fusion part) |
| Estop and `EVT_FUSION_CLEAR` clear all partitions; `engaged=false` ignored | 7.1, 7.2, 7.7, 11.4 | AT-09 (Fusion part) |
| Bus: subscriptions (no `EVT_TASK_CANCEL`), publications, `emitted` published right after `EVT_MULTIMODAL_INPUT`, `started` on hold, nothing on clear, nothing from `EventSync` under `direct` while the router double publishes `emitted` after the input | 7.8, 12.2, 12.8, 14.1 to 14.8, 10.12 | plan §7.10 |
| `INPUT_PATH` default is `fusion` after task 8.1, in both modes | 12.6 | — |

### Hypothesis properties
Properties 7, 8, 9, 10, 11, 12, 13, 15, 17, 19, 22, 23, 24 as `@given` tests over generated event sequences (gesture and voice events with integer-microsecond timestamps, arbitrary arrival order, several session ids, fake clock advances). Properties 1 to 6, 14, 16, 18, 20, 25 are covered by the same sequence generator with different assertions. Properties 21 and 26 are structural and unit tests.

### Sequence: Demo C, gesture first (local)

```mermaid
sequenceDiagram
    participant V as Vision
    participant B as Event bus
    participant F as EventSync
    participant O as Orchestrator
    V->>B: EVT_GESTURE activate (t=100.0)
    B->>F: on_gesture
    F->>F: validate, buffer (1 entry)
    B->>F: EVT_VOICE final "reply to this" (started 100.4, ts 101.4)
    F->>F: distance 0.4 s, eligible, pick closest
    F->>F: consume gesture, create correlation_id
    F->>B: EVT_MULTIMODAL_INPUT combined + screen_target_request
    F->>B: EVT_FUSION_HOLD emitted
    B->>O: MultimodalInput
```

### Sequence: demo mode, simulated pointing then typed text

```mermaid
sequenceDiagram
    participant J as Judge page
    participant R as input_router
    participant A as Demo adapter
    participant B as Event bus
    participant F as EventSync
    participant O as Orchestrator
    J->>R: POST /api/task {text, selected_email_id}
    R->>A: simulated pointing for the mock row
    A->>B: EVT_GESTURE activate (session_id = S)
    R->>B: EVT_VOICE typed "reply to this" (session_id = S)
    B->>F: partition S: gesture buffered, then voice pairs
    F->>B: EVT_MULTIMODAL_INPUT combined (session_id = S)
    B->>O: MultimodalInput
```

### Sequence: voice-only is immediate

```mermaid
sequenceDiagram
    participant R as input_router
    participant F as EventSync
    participant O as Orchestrator
    R->>F: EVT_VOICE final "open gmail"
    F->>F: validate, no eligible gesture, not deictic
    F->>O: MultimodalInput voice_only (same call, 0 ms fake clock)
```

### Sequence: deictic hold, voice first

```mermaid
sequenceDiagram
    participant R as input_router
    participant V as Vision
    participant F as EventSync
    participant B as Event bus
    participant O as Orchestrator
    R->>F: EVT_VOICE final "reply to this" (t=200.0)
    F->>B: EVT_FUSION_HOLD started
    F->>F: deictic, no gesture, hold until 202.0
    alt gesture arrives at or before 202.0 and is eligible
        V->>F: EVT_GESTURE activate (t=201.2)
        F->>O: MultimodalInput combined
    else deadline passes
        F->>F: poll() at clock > 202.0
        F->>O: MultimodalInput voice_only, target_unresolved=true
    end
```

### Sequence: emergency stop

```mermaid
sequenceDiagram
    participant S as Security
    participant B as Event bus
    participant F as EventSync
    S->>B: EVT_ESTOP (engaged) / EVT_FUSION_CLEAR
    B->>F: on_clear
    F->>F: clear every partition: buffer, consumed ids, held utterance
    Note over F: nothing is emitted or published for cleared items
```
