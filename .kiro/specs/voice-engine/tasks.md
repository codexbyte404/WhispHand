# Implementation Plan: Voice Engine

## Overview

Phase **P5**, shared with `frontend-experience`: **Fri 20 - Sun 22 Nov 2026** (plan §12.2). This spec's days: **Fri 20 Nov** (availability hook, wake word, stop and dismissal phrases; tasks 1.1, 2.1, 3.1, 3.2, 4.1, 4.4, 4.5) and **Sat 21 Nov** (`useVoice`, `voice_gateway`, consent flow; tasks 2.2, 2.3, 3.3, 3.4, 4.2, 4.3, 4.6, 4.7, 5.1, 5.2). Sun 22 Nov is `frontend-experience` (ghost, card window, Electron). Prerequisites: **P1** (scaffold, event bus, WS hub, Vitest), **P2** (sessions, consent store, `EmergencyStop`, `ClickLock`, `/api/settings`, `/api/settings/consent`) and **P3** (`core/input_router.py` with `submit_voice` and `submit_typed`). Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST.

Acceptance tests covered: **AT-08** (frontend and backend halves) and the voice input side of **AT-01** (single hop into the input router; the 100 ms test is `multimodal-fusion`).

Scope: frontend hooks `useSpeechAvailability.ts`, `useVoice.ts`, `useWakeWord.ts`, dev page `VoiceHarness.tsx` (React dashboard code base); backend `backend/voice/{voice_gateway,command_schema}.py`. The `VoiceCard`, `ConsentDialog` and `appStore` voice slice belong to `frontend-experience`. Local mode only: no voice module, no hook and no `voice_gateway` exists in demo mode (`command_schema.py` is data only and is the one file the orchestrator imports in both modes). Removed from v1: intent parser, intent provider, transcript cache, `POST /api/voice/intent`, the direct voice-to-orchestrator path, and the gateway publishing `EVT_VOICE` (now `input_router`).

## Task Dependency Graph

```mermaid
flowchart TD
    T11[1.1 Types + TS mirrors] --> T21[2.1 command_schema]
    T11 --> T31[3.1 useSpeechAvailability]
    T11 --> T32[3.2 useWakeWord]
    T21 --> T22[2.2 voice_gateway]
    T22 --> T23[2.3 gateway wiring]
    T31 --> T33[3.3 useVoice]
    T32 --> T33
    T33 --> T34[3.4 VoiceHarness]
    T21 --> T41[4.1 catalog + schema tests]
    T22 --> T42[4.2 gateway pytest]
    T22 --> T43[4.3 Hypothesis properties]
    T31 --> T44[4.4 availability tests]
    T32 --> T45[4.5 wake tests + generative]
    T33 --> T46[4.6 useVoice tests]
    T23 --> T47[4.7 structural tests]
    T33 --> T47
    T42 --> T51[5.1 AT-08 / AT-01 verification]
    T46 --> T51
    T51 --> T52[5.2 manual live check notes]
```

```json
{"waves":[["1.1"],["2.1","3.1","3.2"],["2.2","3.3","4.1","4.4","4.5"],["2.3","3.4","4.2","4.3","4.6"],["4.7"],["5.1"],["5.2"]]}
```

## Tasks

- [ ] 1. Contracts and types (Fri 20 Nov)
  - [ ] 1.1 Mirror `VoiceEvent` (without sending `session_id`), `ParsedIntent` (five intents), `voice_status` and `control` payloads in `frontend/src/types/index.ts` exactly as plan §7.2/§7.4. Add `SpeechAvailability` and the frontend config constants file (aliases, stop phrases, dismissal phrases `dismiss`/`go away`, `LOW_CONFIDENCE_THRESHOLD`, backoff base/cap/max failures, wake idle timeout mirror 8000 ms = `WAKE_IDLE_MS`). _Requirements: 2.7, 8.9, 9.1, 11.1_

- [ ] 2. Backend voice module
  - [ ] 2.1 (Fri 20 Nov) Implement `backend/voice/command_schema.py`: `ParsedIntent`, `IntentCatalogEntry`, `INTENT_CATALOG` with exactly `compose_email`, `reply_email`, `open_app`, `search_browser`, `unknown` (no `click`/`scroll`); data only, no hardware or runtime imports (the orchestrator imports it in both modes). Remove any v1 parser, provider, cache, `/api/voice/intent` files or routes if present. _Requirements: 1.2, 1.3, 2.1-2.6, 2.8, 2.9_
  - [ ] 2.2 (Sat 21 Nov) Implement `backend/voice/voice_gateway.py` with injected settings, consent, e-stop, input router, bus, UI echo port, Security control port, clock and `wake_idle_ms`. Implement the drop order from the design (role, schema, typed source, e-stop, mic, cloud `speech_mode` + consent, wake), `session_id = None` stamping, wake session (`WAKE_IDLE_MS` inclusive; publishes `EVT_VOICE_CONTROL` `wake` only for `control.wake`, `wake_timeout`, `dismiss`), one `submit_voice` call per accepted speech final using its `SubmitResult`, no `submit_typed` call (any `source == "typed"` event is dropped with a reason-only notice, plan X19), partial echo only through `ws_hub.send_to_session(session_id, type, payload, correlation_id=None)` (plan X22, method owned by `project-scaffold`) and never to the router, reactions to `EVT_SETTINGS_CHANGED` and `EVT_ESTOP`, `voice_status` to voice `ModuleStatus` on `EVT_MODULE_STATUS`, reason-only `EVT_ACTIVITY` drop notices, no logging of transcripts, no `EVT_VOICE` publish. _Requirements: 1.1, 1.4, 1.5, 1.7, 6.7, 7.3, 7.7, 7.10, 9.7, 9.10, 10.1-10.13, 11.3, 12.5_
  - [ ] 2.3 (Sat 21 Nov) Wire the gateway (local mode only): register `voice_event`, `voice_status` and `control.wake|dismiss` handlers on the WS hub (dashboard role only; Security's role check first), construct it only when `WHISPHAND_MODE=local`, and leave the voice `ModuleStatus` as `off` / `demo` in demo mode. Forward `cancel_task`, `estop`, `ui_lock`, `ui_unlock` to Security's control handling (Security publishes `EVT_TASK_CANCEL`, calls `EmergencyStop.engage`, drives `ClickLock`) without requiring a wake session. _Requirements: 8.10, 9.8, 10.5, 10.8, 11.3, 12.6, 15.1-15.3_

- [ ] 3. Frontend hooks and harness
  - [ ] 3.1 (Fri 20 Nov) Implement `useSpeechAvailability.ts`: feature detection, `SpeechRecognition.available` mapping to the four states, user-gesture-only `install()`, re-check after install and on language change. _Requirements: 4.1-4.7_
  - [ ] 3.2 (Fri 20 Nov) Implement `useWakeWord.ts`: normalisation, alias matching (configurable), same-utterance remainder, whole-utterance stop-phrase matching for `cancel_task`/`estop`, whole-utterance dismissal matching (`dismiss`, `go away`) for `control.dismiss`, no confirm/approval phrases, no phrase matching on typed text. _Requirements: 7.1-7.5, 8.1-8.5, 8.7, 8.9_
  - [ ] 3.3 (Sat 21 Nov) Implement `useVoice.ts`: recognition factory (`processLocally=true` default; cloud only with `cloud_allowed` + `cloud_speech` + push-to-talk, re-read from `/api/status` before each start), local `continuous=true`, no start when unavailable, no cloud fallback on any local error, `control.wake`/`dismiss`/`ui_lock`/`ui_unlock`, utterance ids and `started_at`/`timestamp` (browser clock, Requirement 9.9), finals only toward the pipeline, partials only after wake, no typed path (typed text uses `POST /api/task`; the hook never sends `source = typed` or `session_id`), `voice_status` on every change, `mic_enabled` handling, empty and low-confidence discard, permission denied, mic busy, restart with backoff and failure limit, tab-hidden warning and re-verify, language setting, no transcript persistence. _Requirements: 3.1-3.6, 5.1-5.5, 6.1-6.8, 7.6-7.10, 9.1-9.6, 9.9, 11.1-11.2, 11.4-11.6, 12.1-12.4, 13.1-13.11_
  - [ ] 3.4 (Sat 21 Nov) Implement dev page `frontend/src/dev/VoiceHarness.tsx` (availability, install, toggles, push-to-talk, typed input that calls `POST /api/task`, live partial/final, last status, minimal consent switch with `ui_lock`/`ui_unlock`). Not routed in production. _Requirements: 5.3, 6.3, 14.8_

- [ ] 4. Tests
  - [ ] 4.1 (Fri 20 Nov) pytest for `command_schema`: five exact catalog keys, `click`/`scroll` rejected, entry fields present, `ParsedIntent` field list matches plan, TS mirror field list matches, no hardware imports. _Requirements: 2.1-2.4, 2.7, 2.9_
  - [ ] 4.2 (Sat 21 Nov) pytest for `voice_gateway` with fakes (router, bus recorder, UI echo, Security port) and a fake clock: each drop rule and its order, typed events (final and partial) dropped with a reason-only notice and no router call, a speech event accepted and routed, overlay and demo roles rejected for `voice_event`/`voice_status`/`wake`/`dismiss`, invalid payloads, wake boundaries at `WAKE_IDLE_MS` -1/0/+1 ms, `wake_timeout` once, dismiss, settings and e-stop reactions, partial echo never reaches the router, `speech_cloud` without consent, with consent but `local_only`, and with both (AT-08 backend), single-hop `submit_voice` unchanged except `session_id = None` and no `EVT_VOICE`/`EVT_MULTIMODAL_INPUT` publish (AT-01 voice input side), `SubmitResult{accepted:false}` gives a reason-only notice and no retry, typed event gives no router call and no gateway `wake`, `caplog` and activity payloads show no transcript. _Requirements: 1.5, 1.7, 6.7, 7.10, 9.7, 9.8, 9.10, 10.1-10.13, 12.4-12.6, 14.4, 14.5, 14.9, 14.10_
  - [ ] 4.3 (Sat 21 Nov) Hypothesis property tests for the gateway: Properties 6, 7, 8, 9, 10, 13, 16, 17. _Requirements: 14.6_
  - [ ] 4.4 (Fri 20 Nov) Vitest for `useSpeechAvailability`: all four states, missing API, install only on user action, re-check, language change. _Requirements: 4.1-4.7_
  - [ ] 4.5 (Fri 20 Nov) Vitest for `useWakeWord`: aliases, punctuation, same-utterance strip, wake-only, stop phrases and dismissal phrases exact vs embedded, seeded generative test that non-wake text is never emitted (Properties 1, 2, 11; no new dependency). _Requirements: 7.1-7.5, 8.2-8.5, 8.9, 14.6_
  - [ ] 4.6 (Sat 21 Nov) Vitest for `useVoice` with mocked `SpeechRecognition`: `processLocally===true` by default, no `start()` when `local_unavailable`/`unsupported_browser`, no cloud instance without both `cloud_allowed` and consent or after any local error, push-to-talk only in cloud mode with `control.wake`, event shape and timing, finals only, partials only after wake, empty/low-confidence, permission denied, mic busy, tab hidden, backoff with fake timers, `mic_enabled` toggle, no `typed` event ever sent, `ui_lock`/`ui_unlock` around the consent switch (AT-08 frontend). _Requirements: 3.1-3.4, 5.1, 6.1-6.5, 9.1-9.6, 11.4-11.5, 12.1, 13.1-13.10, 14.1-14.3_
  - [ ] 4.7 (Sat 21 Nov) Structural tests: no import of `google`, `orchestrator`, `llm`, `fusion` (except the model file), `security.confirmation` in `backend/voice/`; no `/api/voice/intent` route; no publish outside `EVT_VOICE_CONTROL`, `EVT_MODULE_STATUS`, `EVT_ACTIVITY`; hooks do not reference `/api/task/confirm`; no transcript in any `console`, storage or log call; no demo-mode import path reaches `voice_gateway`. _Requirements: 1.2-1.4, 8.8, 10.12, 13.11, 14.7, 15.4_

- [ ] 5. Verification (Sat 21 Nov)
  - [ ] 5.1 Run `pytest backend/tests -k voice` and `pnpm vitest run` for the voice tests. Confirm AT-08 (both halves) and AT-01 (voice input side) pass, and ruff and tsc are clean. _Requirements: 14.1-14.7, 14.9, 14.10_
  - [ ] 5.2 Add the manual live check to the demo-script notes: Chrome >= 139, language-pack install, "Hey Whisp, reply to this", "stop", "dismiss", "emergency stop", typed command, mic denied, dashboard tab kept open (R3). _Requirements: 8.9, 13.8, 13.9_

## Notes

- The plan (v2.1) is authoritative. Constants not fixed by the plan (low-confidence threshold, backoff values, alias list location) are frontend-local named config values chosen at implementation.
- No plan gaps are open. The partial echo uses `ws_hub.send_to_session` (plan X22), owned by `project-scaffold`.
