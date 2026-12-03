# Design Document

## Overview

The voice engine is a capture-only module that exists only in `local` mode. The browser recognises speech on-device, filters it locally (wake word, stop and dismissal phrases, confidence), and sends only wake-gated final commands to the backend as `voice_event`. The backend `voice_gateway` checks role, wake session, consent, speech mode, mic setting and e-stop, then makes one call into `core/input_router`: `submit_voice(event)` for speech (plan §2.4). Typed text never passes through the gateway: it enters only through `POST /api/task` (plan §7.12 X19). The router applies `INPUT_PATH` (`direct` until P7, `fusion` after) and publishes into the pipeline. The gateway publishes no pipeline topic. Interpretation happens later, in the orchestrator's single Gemini call (plan §2, §3.2, D3).

Contracts used (plan §7.2 `VoiceEvent`, `ParsedIntent`, `ModuleStatus`; §7.3 `/api/settings`; §7.4 `voice_event`, `voice_status`, `control`; §7.9 settings and consent; §7.10 bus topics; §7.11 `WAKE_IDLE_MS`; §7.12 X9, X17, X19, X22; §8.1-8.3, §8.5, §8.7) are referenced, not redefined, except for the subsets restated below.

Schedule: phase P5, Fri 20 - Sun 22 Nov 2026, shared with `frontend-experience`. This spec: Fri 20 Nov (availability hook, wake word, stop and dismissal phrases) and Sat 21 Nov (`useVoice`, `voice_gateway`, typed fallback, consent flow). Prerequisites P1, P2, P3 (`core/input_router.py`). Deadline Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST.

Design decisions:
1. Wake, stop and dismissal matching run in the browser. Non-wake speech never leaves the page (policy: Speech).
2. The backend is the authority on the wake session timeout (`WAKE_IDLE_MS`, 8000 ms inclusive) and on every drop rule. The frontend mirrors state only for UI.
3. `processLocally` is passed explicitly. A local failure is a failure, never a fallback.
4. The gateway has no knowledge of intents, tasks, confirmations, `INPUT_PATH` or Fusion. Its only downstream call is the input router.
5. Hooks are store-agnostic. They return state; `frontend-experience` binds them to `appStore`. Hooks, `VoiceHarness` and the backend gateway live in the local code bases only; the demo page has no voice code.
6. Decision (partials): partial transcripts are sent to the backend, and relayed to the UI, only after a wake. Pre-wake speech is discarded in the browser.
7. Decision (cloud speech): both `speech_mode = cloud_allowed` and consent `cloud_speech` are required, enforced server side in the gateway and in `POST /api/settings`.
8. Typed text does not enter through the gateway. The dashboard typed box and the harness call `POST /api/task {text}` (`frontend-experience` 18.6). The gateway drops any `voice_event` with `source == "typed"` with a reason-only notice. `typed` stays in the `VoiceEvent.source` enum because `input_router.submit_typed` creates the event. The implicit `wake` and the `MAX_INPUT_CHARS` limit belong to `input_router` (plan §7.10, X19).
9. Decision (typed "stop"): plan §8.3 describes stop phrases as speech matching. A typed "stop" is a normal command, not a cancel. The Cancel button and `Ctrl+Alt+X` remain the typed-mode controls.
10. Decision (clock): voice timestamps follow Requirement 9.9; no offset is applied here.
11. Decision (owner key): in local mode the gateway stamps `session_id = None` (plan X17).

## Architecture

```mermaid
flowchart LR
    Mic[Microphone] --> SR[SpeechRecognition<br/>processLocally=true]
    SR --> UV[useVoice]
    UV --> WW[useWakeWord<br/>wake, stop, dismiss matching]
    WW -- discard non-wake --> X[(dropped locally)]
    WW -- stop phrase --> CTL[control cancel_task / estop]
    WW -- dismissal phrase --> CD[control dismiss]
    WW -- wake --> CW[control wake]
    WW -- final command --> VE[voice_event]
    UV --> VS[voice_status]
    CTL --> WS[/ws/events/]
    CD --> WS
    CW --> WS
    VE --> WS
    VS --> WS
    WS --> SEC[Security: role and mode check, control routing]
    SEC -- wake, dismiss, voice_event, voice_status --> GW[voice_gateway]
    SEC -- cancel_task --> TC[EVT_TASK_CANCEL]
    SEC -- estop --> ES[EmergencyStop.engage]
    GW -- speech final --> RV[input_router.submit_voice]
    RV --> IP{INPUT_PATH}
    IP -- direct --> MI[EVT_MULTIMODAL_INPUT]
    IP -- fusion --> EV[EVT_VOICE to Fusion]
    GW -- control.wake, idle timeout, control.dismiss --> VC[EVT_VOICE_CONTROL to presence]
    GW -- ModuleStatus --> MS[EVT_MODULE_STATUS]
    GW -- partial echo --> UI[UI via ws_hub.send_to_session]
    GW -. reads .-> ST[(EVT_SETTINGS_CHANGED, EVT_ESTOP, consent)]
```

```mermaid
stateDiagram-v2
    [*] --> off
    off --> checking: mic_enabled and voice on
    checking --> unavailable: unsupported_browser / local_unavailable
    checking --> installable: local_downloadable
    installable --> checking: install() by user click
    checking --> wake_listening: local_ready
    wake_listening --> command_listening: control.wake
    command_listening --> wake_listening: WAKE_IDLE_MS idle / dismiss
    wake_listening --> unavailable: permission denied / restart limit
    unavailable --> off: user turns voice off
    wake_listening --> off: mic_enabled false
    command_listening --> off: mic_enabled false
```

```mermaid
sequenceDiagram
    participant U as User
    participant B as Browser (useVoice/useWakeWord)
    participant G as voice_gateway
    participant R as input_router
    participant P as presence
    U->>B: "Hey Whisp, reply to this"
    B->>G: control.wake
    G->>P: EVT_VOICE_CONTROL wake
    B->>G: voice_event(final, remainder "reply to this", speech_local)
    G->>G: role, schema, e-stop, mic, consent, wake checks
    G->>R: submit_voice(event) (single hop)
    R-->>G: SubmitResult{accepted, reason?}
    R->>R: INPUT_PATH direct or fusion
```

Typed text is not part of these flows. The dashboard typed box calls `POST /api/task`, which calls `input_router.submit_typed` (plan X19). A `voice_event` with `source = typed` reaching the gateway is dropped with a reason-only notice.

Dependency order: P1 (event bus, WS hub), P2 (sessions, consent, e-stop, `ClickLock`, settings) and P3 (`input_router`) before this spec.

Runtime modes: in `demo` mode the gateway is never constructed or registered, and no hook is served. The voice `ModuleStatus` is `off` / `demo` (reported by the status aggregator, not by a running gateway). Typed text, in both modes, enters only through `POST /api/task` to `submit_typed`.

## Components and Interfaces

### Frontend (`frontend/src/hooks/`, React dashboard code base)

**`useSpeechAvailability(lang)`** returns `{ state, install, recheck, error }`.

```
state: "local_ready" | "local_downloadable" | "local_unavailable" | "unsupported_browser"
mapping (SpeechRecognition.available({langs:[lang], processLocally:true})):
  API missing                      -> unsupported_browser
  "available"                      -> local_ready
  "downloadable" | "downloading"   -> local_downloadable
  "unavailable"                    -> local_unavailable
install(): only from a user event handler; SpeechRecognition.install({langs, processLocally:true}); then recheck()
```

**`useWakeWord(config)`** is a pure matcher plus a small session mirror.

```
normalize(text) -> lowercase, strip punctuation, collapse whitespace
classify(text, sessionActive) ->
  {kind:"stop_cancel"}  | {kind:"stop_estop"}       # whole utterance equality, optional wake prefix removed
  {kind:"dismiss"}                                   # whole utterance equality ("dismiss", "go away"), optional wake prefix removed
  {kind:"wake", remainder: str}                      # alias at start; remainder may be ""
  {kind:"command", text}                             # only when sessionActive
  {kind:"discard"}
config: aliases (default includes "hey whisp","hey wisp"), cancelPhrases ["stop","cancel","never mind"],
        estopPhrases ["emergency stop"], dismissPhrases ["dismiss","go away"]
```
Stop and dismissal matching run before and independent of the session state. Typed text never reaches the hook.

**`useVoice(options)`** orchestrates recognition and messaging.

```
inputs : availability.state, settings{mic_enabled, wake_word_enabled, speech_mode}, consent{cloud_speech}, lang, send(type,payload)
outputs: { status, speechMode, partial, finalCommand, hint, limitation, start/stop (push-to-talk),
           requestCloud(), tabHiddenWarning }
```

Recognition factory (single place that sets flags):

```
createRecognition(mode):
  r = new SpeechRecognition(); r.lang = lang; r.interimResults = true
  mode == "local": r.processLocally = true;  r.continuous = true
  mode == "cloud": r.processLocally = false; r.continuous = false   # only if canUseCloud()
canUseCloud() = settings.speech_mode == "cloud_allowed" && consent.cloud_speech && userStartedPushToTalk
```

`settings` and `consent` come from `GET /api/status` (`speech_mode`, `consent`) and `/api/settings`, kept fresh by `system_status`; the frontend re-reads before every push-to-talk start.

Result handling (per event): assign `utterance_id` on first interim, record `started_at` (browser clock, Requirement 9.9); on final set `timestamp`; run `classify`; stop and dismissal phrases dedupe per `utterance_id`. Control messages sent: `wake`, `dismiss`, `cancel_task`, `estop`, `ui_lock`, `ui_unlock`. Never `subscribe`.

Confidence and empty rules run before emission. The hook has no typed path: it never sends `source:"typed"` and never includes `session_id`.

Restart policy: `delay = min(base * 2^n, cap)` with `n` = consecutive failures; reset on a successful result; stop after `maxFailures`. `base`, `cap`, `maxFailures`, `LOW_CONFIDENCE_THRESHOLD` are named constants in a frontend config file (values chosen at implementation; they are frontend-local and not plan items). Typed length is validated by the router behind `POST /api/task`.

Visibility: `document.visibilitychange` sets `tabHiddenWarning` and on return verifies the recognition instance is running.

**Hook boundaries**: no import of the confirm API, `google`, or any LLM client.

**Consent flow**: the explicit cloud-speech consent dialog (`ConsentDialog.tsx`, `frontend-experience`) sends `control.ui_lock {reason:"consent_dialog"}` on open and `control.ui_unlock` on close or unload, so `ClickLock` suppresses gesture clicks. `useVoice` only reads the resulting state. The harness contains a minimal switch that does the same.

### Dev page (`frontend/src/dev/VoiceHarness.tsx`)
Shows availability state, install button, mic/wake toggles, push-to-talk, a typed input that calls `POST /api/task`, live partial/final, last `voice_status`, and a minimal consent switch that sends `ui_lock` while open. Not routed in production. The `VoiceCard` and `ConsentDialog` belong to `frontend-experience`.

### Backend (`backend/voice/`, local mode only except `command_schema.py`)

**`command_schema.py`** (data only, no I/O, imported by the orchestrator in both modes).

```
ParsedIntent: intent: Literal["compose_email","reply_email","open_app","search_browser","unknown"],
  application: str|None, actions: list[str], parameters: dict,
  requires_confirmation: bool, raw_transcript: str
IntentCatalogEntry: name: str, description: str, expected_parameters: dict[str,str]
INTENT_CATALOG: dict[name, IntentCatalogEntry]  # exactly the five names above
```
`ParsedIntent` is produced by the orchestrator, not by this module. `expected_parameters` content is aligned with `ai-orchestrator`'s `grammar.py` (reference only).

**`voice_gateway.py`**

```
VoiceGateway(settings, consent, estop, router, bus, hub, security_control, clock, wake_idle_ms=WAKE_IDLE_MS)
  router: submit_voice(event) -> SubmitResult{accepted, reason?}   # core/input_router (X9); the gateway never calls submit_typed (X19)
  bus: publish(EVT_VOICE_CONTROL | EVT_MODULE_STATUS | EVT_ACTIVITY); subscribe(EVT_SETTINGS_CHANGED, EVT_ESTOP)
  hub: send_to_session(session_id, type, payload, correlation_id=None)   # plan X22, owned by project-scaffold; used for the partial echo
  security_control(action, session)     # forwards cancel_task / estop / ui_lock / ui_unlock to Security; gateway never publishes EVT_TASK_CANCEL
  on_control(action, session)           # "wake" | "dismiss" handled here; any other action forwarded unchanged
  on_voice_event(ev, session) -> Decision("routed"|"relayed"|"dropped", reason?)
  on_voice_status(payload, session)     # dashboard role only; updates ModuleStatus
  on_settings_changed(key, value)       # mic_enabled, wake_word_enabled, speech_mode
  on_estop(engaged, ...)
  wake_active() -> bool                 # now - last_activity <= wake_idle_ms (inclusive, injected clock)
  tick()                                # emits wake_timeout when an active session just expired
```

Decision order for `on_voice_event` (first match wins):

```
if session.role != "dashboard":                              drop "role"        # overlay, demo and anything else
if invalid schema or transcript.strip()=="":                 drop "invalid"
if ev.source == "typed":                                     drop "typed_not_routed"   # X19: typed enters only via POST /api/task
if estop.engaged:                                            drop "estop"
if not settings.mic_enabled:                                 drop "mic_off"
if ev.source == "speech_cloud" and not (settings.speech_mode == "cloud_allowed" and consent.cloud_speech):
                                                             drop "no_consent"
if not wake_active():                                        drop "no_wake"
ev.session_id = None                  # local mode (X17); any client value discarded
if not ev.is_final:                   hub.send_to_session(session.id, "voice_event", payload(ev), correlation_id=None); relayed
else:
    result = router.submit_voice(ev)
    if result.accepted: routed (extends wake idle timer)
    else:               dropped with reason result.reason (reason-only EVT_ACTIVITY, no retry)
```
The gateway does not route typed events and publishes no `wake` for them. Drop notices are `EVT_ACTIVITY {kind:"voice", level:"info", message:"voice input dropped", data:{reason}}` with the reason only, never the transcript.

`on_control` rules: `wake` is ignored (reason-only activity) when e-stop is engaged or `mic_enabled` is false, or the role is not `dashboard`; otherwise it opens or extends the session and publishes `wake`. `dismiss` ends the session (if any) and publishes `dismiss`. `tick()` publishes `wake_timeout` when `now - last_activity > wake_idle_ms` for an open session, once.

`on_settings_changed`: `mic_enabled` false or `wake_word_enabled` false ends an open session (publishes `dismiss`); `speech_mode` change is read at decision time, no state is cached. `on_estop(engaged=true)` clears the session silently (presence reacts to `EVT_ESTOP` itself).

ModuleStatus mapping (published on `EVT_MODULE_STATUS` as `{module:"voice", ModuleStatus}`): `off`→`off`; `wake_listening`/`command_listening`→`ready`; `unavailable`→`degraded` with `detail=reason`; no status yet→`off`. In demo mode the aggregator reports `off` / `demo` without a gateway.

Topics published by the gateway, complete list: `EVT_VOICE_CONTROL`, `EVT_MODULE_STATUS`, `EVT_ACTIVITY`. Topics subscribed: `EVT_SETTINGS_CHANGED`, `EVT_ESTOP`.

## Data Models

Restated verbatim from plan §7.2 / §7.4 (the plan is authoritative):

```
VoiceEvent
  utterance_id: str; transcript: str; confidence: float; is_final: bool
  started_at: float          # first interim result time
  timestamp: float           # final result time
  source: "speech_local"|"speech_cloud"|"typed"
  session_id: str|None       # SERVER-SIDE, set by voice_gateway from the authenticated session. Never from a client.

voice_status payload: {state: "off"|"wake_listening"|"command_listening"|"unavailable",
                       speech_mode: "local"|"cloud"|"unavailable", reason?}
control payload:      {action: "wake"|"dismiss"|"cancel_task"|"estop"|"ui_lock"|"ui_unlock"|"subscribe", reason?, topics?}
EVT_VOICE_CONTROL:    {signal: "wake"|"wake_timeout"|"dismiss"}
ModuleStatus: state: "off"|"starting"|"ready"|"degraded"|"error"|"locked"; detail: str|None; since: float
```

Frontend-only types: `SpeechAvailability` (four states above), `WakeClassification` (above). Wake session (gateway, in memory): `{last_activity_ms}`; active iff `now - last_activity_ms <= WAKE_IDLE_MS`.

Envelope for all messages: `{v:1, type, id, ts, correlation_id:null, payload}` (plan §7.4). `voice_event` S→C echo is the partial relay only.

## Correctness Properties

### Property 1: Non-wake text is never emitted
For any transcript that does not start with a wake alias and is not a stop or dismissal phrase, with no active session, `classify` returns `discard` and `useVoice` sends no `voice_event` and no partial.
**Validates: Requirements 7.2, 9.6, 14.6**

### Property 2: Same-utterance wake strips the phrase
For any alias `a` and non-empty remainder `r`, `classify(a + sep + r)` yields `wake` with remainder equal to normalised `r`, and the emitted `transcript` contains no alias prefix.
**Validates: Requirements 7.3, 7.4**

### Property 3: Local recognition always uses processLocally
Every `SpeechRecognition` instance created in local mode has `processLocally === true`.
**Validates: Requirements 3.1, 14.1**

### Property 4: No start when local is unavailable
For availability in {`local_unavailable`, `unsupported_browser`} with no cloud mode, `start()` is never called.
**Validates: Requirements 3.4, 5.1, 5.5, 14.2**

### Property 5: No cloud recognition without consent or after local failure
No instance with `processLocally === false` is created unless `speech_mode = cloud_allowed`, `cloud_speech` is true, and push-to-talk was started. A local error never creates one.
**Validates: Requirements 3.2, 3.3, 6.1, 6.4, 13.5, 13.7, 14.3**

### Property 6: Gateway routes nothing without a wake session and nothing typed
For any speech `VoiceEvent` with no active wake session, and for any `VoiceEvent` with `source = typed`, the router is not called.
**Validates: Requirements 10.1, 12.4, 14.6**

### Property 7: Cloud events are dropped unless both conditions hold
For any `speech_cloud` event with `cloud_speech` false or `speech_mode != cloud_allowed`, the router is not called.
**Validates: Requirements 6.7, 10.2, 14.4**

### Property 8: Only valid finals reach the router, unchanged, in one hop
Every router call is for a final event that passed role, schema, e-stop, mic, consent and wake checks, is made exactly once, and carries the input unchanged except `session_id = None`. Speech goes to `submit_voice`; the gateway never calls `submit_typed`. Partials only reach `hub.send_to_session`. The gateway publishes no `EVT_VOICE` or `EVT_MULTIMODAL_INPUT`.
**Validates: Requirements 1.1, 1.5, 1.7, 9.5, 9.7, 9.10, 10.6, 10.10, 12.5, 14.5**

### Property 9: E-stop and mic-off drop rules
With e-stop engaged all `voice_event`s are dropped. With `mic_enabled` false all `voice_event`s are dropped. Stop-phrase `control` messages are still honoured by their owners.
**Validates: Requirements 8.6, 10.3, 10.4**

### Property 10: Wake session timeout is bounded
A session is active iff `now - last_activity <= WAKE_IDLE_MS` (inclusive) and no dismiss, e-stop, `mic_enabled=false` or `wake_word_enabled=false` occurred. Expiry publishes `wake_timeout` once; dismiss publishes `dismiss`.
**Validates: Requirements 7.3, 7.7, 10.7, 10.11, 14.10**

### Property 11: Stop and dismissal phrases map exactly
Whole-utterance equality maps to `cancel_task`, `estop` or `dismiss`, produces no `voice_event`, and a phrase inside a longer sentence maps to no control.
**Validates: Requirements 8.2, 8.3, 8.4, 8.5, 8.9**

### Property 12: Voice cannot approve
No module under the voice owner paths imports or calls the confirm API or `ConfirmationRegistry`.
**Validates: Requirements 8.7, 8.8, 14.7**

### Property 13: Transcripts are never logged or persisted
For any transcript, running the gateway produces no log record, activity message or write containing it.
**Validates: Requirements 10.9, 13.11**

### Property 14: Restart backoff is monotone and capped
Delay sequences are non-decreasing, never exceed the cap, reset after success, and stop after `maxFailures`.
**Validates: Requirements 13.6**

### Property 15: Catalog is exact
The catalog keys equal the five intents, and `ParsedIntent.intent` rejects any other value (including `click`, `scroll`).
**Validates: Requirements 2.2, 2.3, 2.4**

### Property 16: Role and mode isolation
Voice messages from `overlay` or `demo` roles are rejected; in demo mode the gateway is never constructed.
**Validates: Requirements 9.8, 10.5, 12.6, 15.1, 15.3, 14.9**

### Property 17: Closed topic set
Over any event sequence the gateway publishes only `EVT_VOICE_CONTROL`, `EVT_MODULE_STATUS` and `EVT_ACTIVITY`, and a typed event causes no gateway publish on `EVT_VOICE_CONTROL` (the router publishes the implicit `wake`). `wake` is published only for `control.wake`.
**Validates: Requirements 7.10, 10.12, 14.5, 14.7**

## Error Handling

| Condition | Behaviour | Status sent |
|---|---|---|
| `unsupported_browser` | Voice off, message "needs Chrome 139 or later", typed offered | `unavailable / unavailable` |
| `local_unavailable` | Voice off, explain, typed offered, ask before cloud | `unavailable / unavailable` |
| `local_downloadable` | Show install control, wait for user click | `off` until installed |
| Install fails | Keep state per recheck, show reason | unchanged |
| `not-allowed`, `service-not-allowed` | Stop, instructions, no retry | `unavailable` + reason |
| `audio-capture` (mic busy) | Report, backoff retry | `unavailable` + reason after limit |
| `language-not-supported`, local `network` | Fail, no cloud fallback | `unavailable` + reason |
| `no-speech`, `aborted`, unexpected `end` | Restart with backoff | unchanged until limit |
| Empty transcript | Emit nothing | none |
| Confidence below threshold | Discard, hint | none |
| Tab hidden while listening | Warning, re-verify on return (R3) | none |
| Gateway drop | Reason only in `EVT_ACTIVITY`, no transcript | none |
| Gateway invalid payload | Drop, activity with reason | none |
| Role not `dashboard` | Drop; Security rejects the message first | none |
| `voice_event` with `source = typed` | Drop, reason-only `EVT_ACTIVITY` (typed text uses `POST /api/task`) | none |
| `submit_voice` returns `accepted=false` | Reason-only `EVT_ACTIVITY`, no retry | none |
| WebSocket closed | Stop emitting, keep recognition off until reconnect | `off` after reconnect |
| Demo mode | No gateway, no hooks; voice `off` / `demo` | n/a |

Safe direction: when unsure, voice does less (off, discard, drop).

## Testing Strategy

```mermaid
flowchart TD
    A[Vitest: mocked SpeechRecognition] --> A1[useSpeechAvailability mapping + install]
    A --> A2[useVoice flags, restart, errors, typed]
    A --> A3[useWakeWord + seeded generative test]
    B[pytest: voice_gateway with fakes] --> B1[drop matrix + roles + settings reactions]
    B --> B2[AT-01 voice input side: one router call]
    B --> B3[Hypothesis properties]
    C[Structural tests] --> C1[no forbidden imports / routes / topics / logging / demo path]
    A1 & A2 & A3 & B1 & B2 & B3 & C1 --> D[AT-08 + AT-01 voice input side]
```

Frontend (Vitest, jsdom, no real speech, no network):
- Mock `SpeechRecognition` records constructor calls, `processLocally`, `continuous`, `start()` calls; `available`/`install` are controllable.
- AT-08 frontend half: default `processLocally === true`; zero `start()` for `local_unavailable`/`unsupported_browser`; no `processLocally=false` instance without `cloud_allowed` + `cloud_speech`; local error never creates a cloud instance.
- Wake, stop and dismissal phrases, same-utterance strip, empty, low-confidence, permission denied, mic busy, tab hidden, backoff (fake timers), language change; the hook never sends a `typed` event.
- Property test for non-wake text: a seeded random generator (no new dependency) produces strings that do not start with an alias; asserts zero emitted events.

Backend (pytest, pytest-asyncio, Hypothesis; injected fake clock, fake router, fake bus, fake hub):
- AT-08 backend half: `speech_cloud` dropped without consent, dropped with consent but `speech_mode=local_only`, routed with both plus wake.
- AT-01 voice input side: one final speech event, wake active → fake router receives exactly one `submit_voice` with an equal event (plus `session_id = None`); the bus recorder shows no `EVT_VOICE`/`EVT_MULTIMODAL_INPUT`; no other collaborator is called; a `SubmitResult{accepted:false}` gives a reason-only notice and no retry. Typed: a `source = typed` event is dropped with a reason-only notice, neither `submit_voice` nor `submit_typed` is called, and the gateway publishes nothing on `EVT_VOICE_CONTROL`.
- Drop matrix per rule and order; wake boundaries at `WAKE_IDLE_MS` - 1/`WAKE_IDLE_MS`/+1 ms; `wake_timeout` once; dismiss; overlay and demo roles rejected for `voice_event`, `voice_status`, `wake`, `dismiss`; invalid payloads; typed events (final and partial) dropped; speech event accepted and routed; settings reactions (`mic_enabled`, `wake_word_enabled`, e-stop).
- Hypothesis: speech events without session and all typed events never reach the router; any routed event equals the input except `session_id`.
- `caplog` test: no transcript in any log record or activity payload.
- Structural: AST scan of `backend/voice/` for forbidden imports, route registrations, published topics, and logging calls; source scan of the three hooks for confirm API usage; check that no demo-mode import path reaches `voice_gateway`.
- Catalog: five exact keys, `click`/`scroll` rejected, TypeScript mirror matches the field list.

CI uses mocks only: no microphone, no network, no Gemini. A manual live check on Chrome >= 139 (language pack install, wake, "stop", "dismiss") is listed in the demo script.

## Plan gaps

None open. Settled items (implicit wake publisher, owner key, typed entry path and limit, router contract, `EVT_TASK_CANCEL` producer, settings and e-stop signals, hub send helper) are plan decisions (§7.10, §7.12 X9, X17, X19, X22).
