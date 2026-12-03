# Requirements Document

## Introduction

The voice engine captures speech in the dashboard Chrome tab and delivers it to the single input router (`core/input_router.py`) as final voice events. Typed text does not pass through this module: it enters only through `POST /api/task` (plan §7.12 X19). The router applies `INPUT_PATH` (`direct` until P7, `fusion` afterwards). The voice engine is a capture module only. It does no intent parsing and makes no LLM call. The single Gemini interpretation call lives in the AI Orchestrator (`docs/architecture-plan.md` v2.1, §2.4, §3.2, D3, C1).

Authoritative sources: `docs/architecture-plan.md` (v2.1) §2.4, §3.2, §4, §6, §7.2-7.4, §7.9-7.11, §8.2-8.5, §8.7, §11.3, §12, and `docs/privacy-and-egress-policy.md`. The plan wins on any conflict. This spec restates only the subset it needs. Items the plan does not define are listed under "Plan gaps" in `design.md` (currently none open) and marked `Interim rule (gap G#)` where used.

This spec owns:
- Frontend (React dashboard code base): `frontend/src/hooks/useSpeechAvailability.ts`, `useVoice.ts`, `useWakeWord.ts`, and the dev page `frontend/src/dev/VoiceHarness.tsx`.
- Backend: `backend/voice/voice_gateway.py` and `backend/voice/command_schema.py`.

The `VoiceCard` UI, `ConsentDialog.tsx`, and the `appStore` voice slice belong to `frontend-experience`. Sessions, consent store, e-stop, `ClickLock` and the `/api/settings` rules belong to `security-permissions`. `core/input_router.py` belongs to `ai-orchestrator` (created in P3). `PresenceController` belongs to `frontend-experience`. `VoiceEvent` is defined in plan §7.2 (model file `fusion/models.py`).

Phase: **P5**, shared with `frontend-experience`, **Fri 20 - Sun 22 Nov 2026** (plan §12.2). This spec's days: **Fri 20 Nov** (`useSpeechAvailability`, `useWakeWord`, wake and stop phrases) and **Sat 21 Nov** (`useVoice`, `voice_gateway`, typed fallback, consent flow). Sun 22 Nov belongs to `frontend-experience`. Prerequisites: **P1** (scaffold, event bus, WS hub), **P2** (sessions, consent, e-stop, `ClickLock`, `/api/settings`) and **P3** (`core/input_router.py` exists). Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST.

Runtime modes (plan §2.4, §7.11): voice (microphone, wake word, speech) exists only in `local` mode. In `demo` mode the voice module is not loaded and only typed text exists (through `POST /api/task`, which does not use this module). The same holds in `local` mode: typed text always enters through `POST /api/task`.

Acceptance coverage: plan **AT-08** (frontend and backend halves) and the voice input side of **AT-01** (a final voice event reaches the input router in a single hop; the 100 ms emission test itself belongs to `multimodal-fusion`).

## Glossary

- **Local recognition**: Chrome >= 139 `SpeechRecognition` with `processLocally = true`.
- **Availability state**: one of `local_ready`, `local_downloadable`, `local_unavailable`, `unsupported_browser`.
- **Wake session**: backend-tracked window opened by `control.wake`. Idle timeout is config `WAKE_IDLE_MS` (default 8000 ms, inclusive).
- **Wake alias**: a configurable phrase that counts as "Hey Whisp" (for example "hey whisp", "hey wisp").
- **Stop phrase**: "stop", "cancel", "never mind" (cancel task) or "emergency stop" (e-stop).
- **Dismissal phrase**: "dismiss" or "go away" (dismiss the Whisp ghost and end the wake session).
- **Input router**: `core/input_router.py`, exposing `submit_voice(event)` for speech and `submit_typed(text, session, selected_email_id=None)` for typed text (plan §2.4). `voice_gateway` calls only `submit_voice`; `submit_typed` is called by `POST /api/task` (plan §7.12 X19).
- **Implicit wake**: the `wake` signal on `EVT_VOICE_CONTROL` for a typed command. It is published only by `core/input_router` in local mode (plan §7.10), never by `voice_gateway`.
- **SubmitResult**: the router return type `{accepted: bool, reason?: str}` of `submit_voice` (plan §7.12 X9).

## Requirements

### Requirement 1: Voice produces only final voice events for the input router

**User Story:** As a developer, I want voice to be capture-only, so that the system has one pipeline and one interpretation call.

#### Acceptance Criteria

1.1 THE voice module SHALL deliver recognised commands only as `voice_event` messages that `voice_gateway` hands to `core/input_router` through `submit_voice(event)`, for `speech_local` and `speech_cloud` events. THE gateway SHALL NOT call `submit_typed`.
1.2 THE voice module SHALL NOT contain an intent parser, an intent provider, a Gemini provider, a transcript cache, or any import of `google-genai`.
1.3 THE backend SHALL NOT expose `POST /api/voice/intent` or any other voice route. Typed commands from the dashboard reach the backend only through `POST /api/task`, which calls `input_router.submit_typed` (plan §7.12 X19; the dashboard typed box is specified in `frontend-experience` 18.6).
1.4 THE voice module SHALL NOT call the Orchestrator, `McpServer`, or `SafetyGate`, and SHALL NOT import `orchestrator/*`, `llm/*` or `fusion/*` (except the `VoiceEvent` model from `fusion/models.py`).
1.5 WHEN a valid final speech `voice_event` is accepted, THE `voice_gateway` SHALL make exactly one call to the input router (`submit_voice`), with no buffering, waiting, or intermediate component. WHEN `submit_voice` returns `SubmitResult.accepted = false`, THE gateway SHALL publish a reason-only `EVT_ACTIVITY` notice and SHALL NOT retry.
1.6 THE voice module SHALL NOT use `continuous=false` hold-to-speak as its only mode.
1.7 THE `voice_gateway` SHALL NOT publish `EVT_VOICE`, `EVT_MULTIMODAL_INPUT` or any other pipeline topic. The input router alone applies `INPUT_PATH` and publishes into the pipeline.

### Requirement 2: Command schema and intent catalog (data only)

**User Story:** As the orchestrator, I want a stable `ParsedIntent` model and intent catalog, so that interpretation output validates against one schema.

#### Acceptance Criteria

2.1 THE `command_schema.py` SHALL define `ParsedIntent` with exactly the fields in plan §7.2: `intent`, `application`, `actions`, `parameters`, `requires_confirmation`, `raw_transcript`.
2.2 THE `ParsedIntent.intent` field SHALL accept only `compose_email`, `reply_email`, `open_app`, `search_browser`, `unknown`.
2.3 THE intent catalog SHALL contain exactly those five entries. It SHALL NOT contain `click` or `scroll` (the cursor is gesture-only).
2.4 EACH catalog entry SHALL carry `name`, `description`, and `expected_parameters`.
2.5 THE catalog SHALL be data only. The per-intent step grammar is owned by `ai-orchestrator` (`grammar.py`) and is referenced, not defined, here.
2.6 THE `ParsedIntent.actions` and `requires_confirmation` fields SHALL be treated as informational. THE `SafetyGate` decides approval.
2.7 THE TypeScript mirror of `ParsedIntent` SHALL exist in `frontend/src/types/index.ts` and match the Pydantic model.
2.8 THE `ParsedIntent` SHALL be produced only by the orchestrator (`InterpretationResult.intent`; `MultimodalInput.fused_intent` is set by the orchestrator after interpretation). THE voice module SHALL NOT construct a `ParsedIntent` instance outside tests.
2.9 THE `command_schema.py` SHALL import no hardware, speech, network or framework-runtime module, because the orchestrator imports it in both runtime modes.

### Requirement 3: On-device recognition by default (C8)

**User Story:** As a privacy-conscious user, I want speech processed on my computer, so that my audio never leaves it by default.

#### Acceptance Criteria

3.1 THE `useVoice` hook SHALL create `SpeechRecognition` instances with `processLocally = true` by default.
3.2 THE `useVoice` hook SHALL set `processLocally = false` only in cloud mode (Requirement 6) after its preconditions are met.
3.3 WHEN `processLocally` is required and recognition fails to start or errors, THE `useVoice` hook SHALL report failure and SHALL NOT retry with `processLocally = false`.
3.4 WHILE the availability state is not `local_ready` and cloud mode is not active, THE `useVoice` hook SHALL NOT call `start()` on any recognition instance.
3.5 THE `useVoice` hook SHALL use `continuous = true` and `interimResults = true` for local wake listening.
3.6 THE `useVoice` hook SHALL release the microphone when voice is turned off, `mic_enabled` becomes false, or the hook unmounts.

### Requirement 4: Availability check and language-pack install

**User Story:** As a user, I want to know whether on-device speech works and install the language pack if needed, so that voice can run locally.

#### Acceptance Criteria

4.1 THE `useSpeechAvailability` hook SHALL report one of `local_ready`, `local_downloadable`, `local_unavailable`, `unsupported_browser`.
4.2 IF `SpeechRecognition` or `SpeechRecognition.available` is absent (for example Chrome < 139), THEN THE hook SHALL report `unsupported_browser`.
4.3 WHEN `SpeechRecognition.available` resolves for the selected language with local processing, THE hook SHALL map the result to `local_ready` (available), `local_downloadable` (downloadable or downloading), or `local_unavailable` (unavailable).
4.4 WHILE the state is `local_downloadable`, THE hook SHALL expose an `install()` action that calls `SpeechRecognition.install()` for the selected language, and SHALL call it only from a user interaction.
4.5 WHEN `install()` succeeds, THE hook SHALL re-check availability. WHEN it fails or is rejected, THE hook SHALL keep the state `local_downloadable` or move to `local_unavailable` according to the re-check, and expose the failure.
4.6 THE hook SHALL NOT call `install()` automatically on mount.
4.7 WHEN the language setting changes, THE hook SHALL re-run the availability check for the new language.

### Requirement 5: Behaviour when local recognition is unavailable

**User Story:** As a user, I want a clear explanation and a typed alternative when on-device speech is unavailable, so that I am never silently switched to cloud.

#### Acceptance Criteria

5.1 IF the availability state is `local_unavailable` or `unsupported_browser`, THEN THE `useVoice` hook SHALL keep voice mode off and send `voice_status{state:"unavailable", speech_mode:"unavailable", reason}`.
5.2 IF voice mode is off for this reason, THEN THE hook SHALL expose a human-readable limitation message that names the cause.
5.3 IF voice mode is off for this reason, THEN THE UI surface (`VoiceHarness` here, `VoiceCard` in `frontend-experience`) SHALL offer typed commands.
5.4 THE hook SHALL ask the user for permission before any cloud recognition and SHALL start no cloud recognition before the user chooses it.
5.5 THE hook SHALL NOT open the microphone while the state is `unsupported_browser` or `local_unavailable` and cloud mode is not active.

### Requirement 6: Cloud recognition only with consent; push-to-talk only

**User Story:** As a user, I want cloud speech to require my explicit consent and to run only while I press a button, so that audio never streams continuously to a cloud service.

#### Acceptance Criteria

6.1 THE `useVoice` hook SHALL start cloud recognition only if the backend `speech_mode` is `cloud_allowed` AND consent flag `cloud_speech` is true, as read from `GET /api/status` (fields `speech_mode` and `consent`). Both conditions are required.
6.2 THE consent flag `cloud_speech` SHALL be granted only through `POST /api/settings/consent` by a dashboard-role session. THE `speech_mode` value SHALL be changed only through `POST /api/settings` by a dashboard-role session.
6.3 WHILE the cloud-speech consent dialog is open, THE frontend SHALL send `control.ui_lock` with reason `consent_dialog` so that `ClickLock` is held, and SHALL send `control.ui_unlock` when the dialog closes or the page unloads.
6.4 WHILE in cloud mode, THE `useVoice` hook SHALL NOT run wake-word listening. Recognition SHALL run only while the user holds or has toggled a push-to-talk control.
6.5 WHEN the user starts push-to-talk, THE hook SHALL send `control.wake` before recognition begins. WHEN push-to-talk ends, THE hook SHALL stop recognition and release the microphone.
6.6 WHEN consent is revoked or `speech_mode` returns to `local_only`, THE hook SHALL stop any cloud recognition immediately and return to local behaviour.
6.7 THE `voice_gateway` SHALL drop every `voice_event` with `source = speech_cloud` unless BOTH `speech_mode = cloud_allowed` AND `cloud_speech` consent is true. This is enforced server side regardless of what the client does. (The 403 `forbidden` refusal of `speech_mode="cloud_allowed"` without `cloud_speech` consent is implemented by `security-permissions` on `POST /api/settings`, plan §7.3; the gateway check is the second line.)
6.8 THE hook SHALL set `source = speech_cloud` on events from cloud recognition and `source = speech_local` on events from local recognition.

### Requirement 7: Wake word "Hey Whisp"

**User Story:** As a user, I want only speech that follows "Hey Whisp" to be acted on, so that ambient conversation is never captured or sent.

#### Acceptance Criteria

7.1 THE `useWakeWord` hook SHALL match the wake phrase in the browser against a configurable alias list that includes "hey whisp" and "hey wisp". Matching SHALL ignore case, punctuation, and extra whitespace.
7.2 WHEN no wake session is active and the transcript does not contain a wake alias at its start, THE frontend SHALL discard the transcript locally. It SHALL NOT send it to the backend as a `voice_event`, and SHALL NOT store or log it.
7.3 WHEN a wake alias is detected, THE frontend SHALL send `control.wake`. THE `voice_gateway` SHALL then open or extend the wake session with idle timeout `WAKE_IDLE_MS` (default 8000 ms, inclusive: the session is active while `now - last_activity <= WAKE_IDLE_MS`) and SHALL publish `EVT_VOICE_CONTROL {signal: "wake"}`.
7.4 WHEN a wake alias is followed by more text in the same utterance (for example "Hey Whisp, reply to this"), THE frontend SHALL strip the wake phrase and emit the remainder as the final command transcript.
7.5 IF the utterance contains only the wake phrase, THEN THE frontend SHALL open the session and emit no `voice_event`.
7.6 WHILE a wake session is active, THE frontend SHALL emit subsequent final utterances as commands without requiring the wake phrase again.
7.7 WHEN the idle timeout elapses, THE gateway SHALL end the session and publish `EVT_VOICE_CONTROL {signal: "wake_timeout"}`. WHEN `control.dismiss` is received, THE gateway SHALL end the session and publish `EVT_VOICE_CONTROL {signal: "dismiss"}`. Later speech SHALL be discarded again.
7.8 WHEN `wake_word_enabled` is false, THE hook SHALL NOT run wake listening, and voice SHALL be available only through push-to-talk and typed commands.
7.9 THE wake alias list SHALL be matched only on-device. Wake-word listening SHALL NOT use cloud recognition.
7.10 A typed command SHALL NOT require `control.wake` or an open wake session, because it does not pass through this module (it enters through `POST /api/task`). THE implicit `wake` for a typed command is published only by `core/input_router` (local mode, plan §7.10). THE `voice_gateway` SHALL NOT publish a `wake` for a typed event and SHALL NOT route one (Requirement 10.1). The gateway publishes `wake` only for a real `control.wake` message.
7.11 THE gateway SHALL NOT use `WAKE_IDLE_MS` or any wake-session state in demo mode (the module is not loaded there, Requirement 15).

### Requirement 8: Local stop and dismissal phrases; voice cannot approve

**User Story:** As a user, I want to stop tasks and dismiss Whisp by voice reliably, and I want voice never to approve an action, so that safety does not depend on a model or on speech.

#### Acceptance Criteria

8.1 THE `useWakeWord` hook SHALL match stop and dismissal phrases locally in the browser, independent of any LLM and of the wake session state.
8.2 WHEN the whole utterance (after optional wake-phrase removal, normalised) equals "stop", "cancel", or "never mind", THE frontend SHALL send `control` with `action = "cancel_task"`.
8.3 WHEN the whole utterance equals "emergency stop", THE frontend SHALL send `control` with `action = "estop"`.
8.4 A stop or dismissal phrase SHALL produce a `control` message only. It SHALL NOT produce a `voice_event` and its transcript SHALL NOT be sent.
8.5 A stop or dismissal phrase that is part of a longer sentence SHALL NOT trigger a control action.
8.6 WHILE e-stop is engaged, THE frontend SHALL continue to match and send stop phrases.
8.7 THE voice module SHALL NOT approve or reject any confirmation. "yes", "confirm" and similar words SHALL have no effect on any confirmation.
8.8 THE voice module SHALL NOT import or call the confirmation API (`POST /api/task/confirm`) or the `ConfirmationRegistry`.
8.9 WHEN the whole utterance (after optional wake-phrase removal, normalised) equals "dismiss" or "go away", THE frontend SHALL send `control` with `action = "dismiss"` (plan §7.4).
8.10 Control routing SHALL follow plan §7.10 after Security's role check: `wake` and `dismiss` are handled by `voice_gateway`; `cancel_task` is published by Security as `EVT_TASK_CANCEL {task_id: null, all: false, reason: "cancel"}`; `estop` calls `EmergencyStop.engage`; `ui_lock`/`ui_unlock` go to `ClickLock`. THE `voice_gateway` SHALL handle only `wake` and `dismiss` and SHALL forward any other action it receives to Security's control handler unchanged. It SHALL NOT publish `EVT_TASK_CANCEL` itself.

### Requirement 9: VoiceEvent contract and partial results

**User Story:** As the pipeline, I want each voice event to carry exact timing, so that correlation uses the utterance interval.

#### Acceptance Criteria

9.1 THE frontend SHALL build each `VoiceEvent` it sends with exactly: `utterance_id`, `transcript`, `confidence`, `is_final`, `started_at`, `timestamp`, `source` (plan §7.2). It SHALL NOT send `session_id`.
9.2 THE `utterance_id` SHALL be unique per utterance and shared by that utterance's partial and final events.
9.3 THE `started_at` SHALL be the time of the first interim result of the utterance, in unix seconds. THE `timestamp` SHALL be the time of the final result, in unix seconds.
9.4 THE `source` SHALL be one of `speech_local`, `speech_cloud`, `typed`.
9.5 THE frontend SHALL send events toward the pipeline only as finals (`is_final = true`). Partials (`is_final = false`) SHALL be used for the UI only and SHALL never be passed to the input router.
9.6 Decision (partials): THE frontend SHALL send a partial to the backend only while a wake session is active or after a wake alias was detected in that utterance, so that discarded speech is never transmitted.
9.7 WHEN `voice_gateway` receives a partial that passes the drop rules, THE gateway SHALL relay it to the UI as a `voice_event` echo and SHALL NOT pass it to the input router.
9.8 THE `voice_event` and `voice_status` messages SHALL be accepted only from a `dashboard`-role session. THE `overlay` and `demo` roles SHALL be rejected.
9.9 Clock assumption: voice timestamps (`started_at`, `timestamp`) come from the browser clock, which is on the same machine as the backend in local mode. This assumption is stated and owned by `multimodal-fusion` (Requirement 3, criterion 10, and the clock skew note in its design Overview). THE voice engine SHALL apply no clock offset.
9.10 In local mode THE `voice_gateway` SHALL stamp `session_id = None` on every `VoiceEvent` it forwards (plan §7.12 X17; only demo mode uses real session ids, and voice does not exist in demo mode). THE authenticated session is used only for the role check. Any client-supplied `session_id` SHALL be discarded and never trusted. `session_id` SHALL NOT be sent to any client (plan §7.2, §7.4).

### Requirement 10: Voice gateway drop rules, bus topics and privacy

**User Story:** As a user, I want the backend to refuse voice input that violates my settings, and to keep no record of what I said.

#### Acceptance Criteria

10.1 THE `voice_gateway` SHALL drop any `voice_event` with `source = typed` (plan §7.12 X19), publishing a reason-only `EVT_ACTIVITY` notice and no transcript. The `typed` value stays in the `VoiceEvent.source` enum because `core/input_router` creates typed events. THE gateway SHALL also drop a speech `voice_event` when no wake session is active.
10.2 THE `voice_gateway` SHALL drop a `voice_event` with `source = speech_cloud` unless `speech_mode = cloud_allowed` and `cloud_speech` consent is true (Requirement 6.7).
10.3 THE `voice_gateway` SHALL drop a `voice_event` when `mic_enabled` is false.
10.4 WHILE e-stop is engaged, THE `voice_gateway` SHALL drop all `voice_event`s. Stop-phrase `control` messages SHALL still be honoured by their owners.
10.5 THE `voice_gateway` SHALL drop a `voice_event` from any session whose role is not `dashboard`.
10.6 THE `voice_gateway` SHALL drop a `voice_event` that fails schema validation (missing or mistyped field, confidence outside [0, 1], `started_at` greater than `timestamp`), or whose transcript is empty after trimming. `MAX_INPUT_CHARS` for typed text is enforced by `input_router.submit_typed` on the `POST /api/task` path (plan §7.12 X19), not by the gateway.
10.7 WHEN `control.wake` arrives from a dashboard session while e-stop is not engaged and `mic_enabled` is true, THE gateway SHALL open or extend the wake session with idle timeout `WAKE_IDLE_MS`. WHEN `control.dismiss` arrives or the timeout elapses, THE gateway SHALL end it (Requirement 7.7).
10.8 WHEN `control.estop` or `control.cancel_task` reaches the gateway, THE gateway SHALL NOT require a wake session and SHALL forward the control to Security (Requirement 8.10).
10.9 THE `voice_gateway` SHALL NOT log, persist, or write to the audit log any transcript text. Drop notices SHALL contain the reason only.
10.10 THE `voice_gateway` SHALL NOT modify an accepted event before handing it to the router, except for stamping `session_id = None` (Requirement 9.10).
10.11 THE `voice_gateway` SHALL subscribe to `EVT_SETTINGS_CHANGED` (`mic_enabled`, `wake_word_enabled`, `speech_mode`) and to `EVT_ESTOP`. WHEN `mic_enabled` or `wake_word_enabled` becomes false, or e-stop engages, THE gateway SHALL end any active wake session (publishing `EVT_VOICE_CONTROL {signal: "dismiss"}` unless e-stop already drives presence).
10.12 THE `voice_gateway` SHALL publish only these bus topics: `EVT_VOICE_CONTROL` (`wake` only for a real `control.wake`, `wake_timeout` on idle timeout, `dismiss` on `control.dismiss` or when settings end the session), `EVT_MODULE_STATUS` (module `voice`) and `EVT_ACTIVITY` (kind `voice`, reason only). It SHALL publish no other topic.
10.13 THE `voice_gateway` SHALL send the partial echo to the originating session only by calling `ws_hub.send_to_session(session_id, type, payload, correlation_id=None)` with `type = "voice_event"` (plan §7.12 X22). The `project-scaffold` spec owns the method; this spec only calls it. The gateway SHALL NOT publish the echo on the bus.

### Requirement 11: Voice status and microphone toggle

**User Story:** As a user, I want to see the voice state and turn the microphone off, so that I control when the app listens.

#### Acceptance Criteria

11.1 THE frontend SHALL send `voice_status` with `state` in `off | wake_listening | command_listening | unavailable` and `speech_mode` in `local | cloud | unavailable`, plus an optional `reason` (plan §7.4).
11.2 THE frontend SHALL send `voice_status` on every change of state or speech mode.
11.3 THE `voice_gateway` SHALL derive a voice `ModuleStatus` (`state`, `detail`, `since`) from `voice_status` and publish `{module: "voice", ModuleStatus}` on `EVT_MODULE_STATUS`, which the status aggregator turns into `system_status`.
11.4 WHEN `mic_enabled` is false (from `/api/settings`), THE `useVoice` hook SHALL stop recognition, release the microphone, and send `voice_status{state:"off"}`.
11.5 WHEN `mic_enabled` becomes true and local recognition is ready, THE hook SHALL resume wake listening (if `wake_word_enabled`).
11.6 THE voice module SHALL NOT change `mic_enabled` or any other setting. Only the settings route (dashboard role) changes them.

### Requirement 12: Typed commands

**User Story:** As a user without usable speech, I want to type a command, so that I can still use the assistant.

#### Acceptance Criteria

12.1 THE `useVoice` hook SHALL NOT send typed text. Typed commands are sent by the dashboard typed box (`frontend-experience` 18.6) and by `VoiceHarness` through `POST /api/task {text}` only (plan §7.12 X19). THE hook SHALL NOT send a `voice_event` with `source = typed`.
12.2 A typed command SHALL NOT require a wake session or `mic_enabled`, and SHALL NOT use the microphone or any speech service, because it never reaches `voice_gateway`.
12.3 IF the typed text is empty after trimming, THEN THE typed box and `VoiceHarness` SHALL send nothing.
12.4 THE `voice_gateway` SHALL drop any `voice_event` with `source = typed` with a reason-only notice (Requirement 10.1). It SHALL NOT exempt typed events from the wake, `mic_enabled`, e-stop, role or schema rules.
12.5 A typed command SHALL be handled by `POST /api/task`, which calls `input_router.submit_typed(text, session)`. THE router (not this module) builds the `VoiceEvent(source="typed")`, refuses while e-stop is engaged, enforces `MAX_INPUT_CHARS`, publishes the implicit `wake` in local mode, and applies `INPUT_PATH`.
12.6 THE `typed` value SHALL remain in the `VoiceEvent.source` enum (plan §7.2) because the router creates typed events. THE frontend SHALL NOT send it.

### Requirement 13: Robustness and edge cases

**User Story:** As a user, I want voice to degrade safely, so that failures never lead to wrong actions or hidden cloud use.

#### Acceptance Criteria

13.1 IF a final result has an empty transcript after trimming, THEN THE frontend SHALL emit nothing.
13.2 IF a final result has confidence below a configurable low-confidence threshold, THEN THE frontend SHALL discard it, emit nothing, and show a "did not catch that" hint. Stop-phrase and dismissal-phrase matching SHALL still apply.
13.3 IF microphone permission is denied (`not-allowed`, `service-not-allowed`), THEN THE hook SHALL stop, send `voice_status{state:"unavailable", reason}`, show instructions, and NOT retry automatically.
13.4 IF the microphone is busy or unavailable (`audio-capture`), THEN THE hook SHALL report it with a reason and retry using the backoff in 13.6.
13.5 IF the browser reports `language-not-supported` for local recognition, THEN THE hook SHALL treat local recognition as failed and SHALL NOT fall back to cloud (Requirement 3.3).
13.6 WHEN recognition ends unexpectedly or errors with `no-speech`, `aborted`, or `network`, THE hook SHALL restart it with exponential backoff and a cap. AFTER a configurable number of consecutive failed restarts, THE hook SHALL stop and send `voice_status{state:"unavailable", reason}`. A successful result SHALL reset the backoff.
13.7 WHEN the `network` error occurs during local recognition, THE hook SHALL NOT switch to cloud.
13.8 WHEN the dashboard tab becomes hidden while listening, THE hook SHALL surface a warning that recognition may be throttled or stopped (risk R3), and WHEN the tab becomes visible again SHALL verify recognition is running and restart it if not.
13.9 THE UI SHALL tell the user that the dashboard tab must stay open for voice to work (risk R3).
13.10 THE language setting SHALL default to the browser language and be changeable. A change SHALL restart recognition and re-run the availability check (Requirement 4.7).
13.11 THE frontend SHALL NOT keep transcripts beyond in-memory UI state, and SHALL NOT write them to `localStorage`, `sessionStorage`, IndexedDB, or the console.

### Requirement 14: Verifiable acceptance (AT-08, AT-01 voice input side)

**User Story:** As a reviewer, I want automated tests that prove the privacy and single-hop guarantees.

#### Acceptance Criteria

14.1 THE Vitest suite SHALL use a mocked `SpeechRecognition` and assert that `processLocally === true` on every instance created by default.
14.2 THE Vitest suite SHALL assert that no `start()` occurs when availability is `local_unavailable` or `unsupported_browser`.
14.3 THE Vitest suite SHALL assert that no instance with `processLocally === false` is created without `speech_mode = cloud_allowed` and `cloud_speech` consent, and that local failure never produces such an instance.
14.4 THE pytest suite SHALL assert that a `speech_cloud` event is dropped when `cloud_speech` consent is false, dropped when `speech_mode` is `local_only` even with consent, and handed to the router when both hold and a wake session is active.
14.5 THE pytest suite SHALL assert that a final speech `voice_event` with an active wake session results in exactly one `submit_voice` call carrying the event unchanged (except `session_id = None`), with no publish on `EVT_VOICE`/`EVT_MULTIMODAL_INPUT` and no call to any other collaborator (AT-01, voice input side), and that a `SubmitResult` with `accepted = false` produces a reason-only notice and no retry. It SHALL also assert that a `voice_event` with `source = typed` is dropped with a reason-only notice, that neither `submit_voice` nor `submit_typed` is called for it, and that the gateway publishes nothing on `EVT_VOICE_CONTROL` for it.
14.6 A property test SHALL show that, for arbitrary non-wake text with no active session, the frontend emits no `voice_event`. A Hypothesis property test SHALL show the gateway calls the router for nothing from arbitrary speech events without a wake session and for nothing from any typed event.
14.7 A structural test SHALL assert that `backend/voice/` contains no import of `google`, `orchestrator`, `llm`, `fusion` (except the model file), `security.confirmation`, no route named `/api/voice/intent`, no publish on a topic outside Requirement 10.12, and no logging of transcripts.
14.8 THE `VoiceHarness` dev page SHALL let a developer exercise availability, install, wake, push-to-talk, typed input and status display without the full VoiceCard.
14.9 THE pytest suite SHALL assert the role rules: a `voice_event` or `voice_status` from `overlay` or `demo` sessions is rejected, and `wake`/`dismiss` from an `overlay` session is rejected.
14.10 THE pytest suite SHALL assert the settings reactions of Requirement 10.11 and the wake boundaries at `WAKE_IDLE_MS - 1`, `WAKE_IDLE_MS` and `WAKE_IDLE_MS + 1` ms.

### Requirement 15: Runtime modes

**User Story:** As the demo operator, I want the public service to contain no voice engine, so that no microphone path exists there.

#### Acceptance Criteria

15.1 WHEN `WHISPHAND_MODE=demo`, THE `voice_gateway` SHALL NOT be constructed, started, or registered on the WebSocket hub, and no `useVoice`, `useWakeWord` or `useSpeechAvailability` code SHALL be served (the judge page is plain HTML/CSS/JS and contains no speech code).
15.2 WHEN `WHISPHAND_MODE=demo`, THE voice `ModuleStatus` reported through `EVT_MODULE_STATUS` and `/api/status` SHALL be `state: "off"` with `detail: "demo"`.
15.3 IN demo mode a `voice_event`, `voice_status`, `control.wake` or `control.dismiss` from any session SHALL be rejected by Security's role and mode checks (plan §8.7 item 4). `backend/voice/command_schema.py` MAY be imported in demo mode because it is data only (Requirement 2.9); `voice_gateway.py` SHALL NOT be.
15.4 THE structural test of Requirement 14.7 SHALL additionally assert that no demo-mode import path reaches `voice_gateway`.
