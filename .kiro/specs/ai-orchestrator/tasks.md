# Implementation Plan

## Overview

Phase P3, Sun 15 - Tue 17 Nov 2026 (three days). Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST; schedule per Plan §12.

Prerequisites: P1 (config, event bus, WS hub, `core/types.py`, data-only models), P2 (SafetyGate, ConfirmationRegistry, EgressGuard, ConsentStore, sessions, e-stop, McpServer core and tool mode), the `demo-mode` simulated handlers and mock mailbox (same days), and `multimodal-fusion`'s pure `input_resolver.build_input` (provided in P3). Live-tool runs happen in P8 (`execution-layer`).

Acceptance covered, by task: AT-16 (task 6.4), AT-06 and AT-10 (task 9.1), AT-09 orchestrator half and the AT-03 single-task consequence (task 9.2), AT-12 (task 9.3), AT-13 simulated e2e with mocked Gemini and AT-21 shared with `demo-mode` (task 9.4; the live AT-13 e2e is P8), the canary part of AT-18 (task 2.4) and the AT-19 contribution that the daily Gemini ceiling counts every outbound request (task 2.4). Grant hygiene (Plan §7.6 rule 6) is tested in tasks 5.3 and 5.4.

Rules: real code only, no placeholders; Gemini mocked in CI; the Plan is authoritative; event bus topics only from Plan §7.10.
- Sun 15 Nov: tasks 1-2 (GeminiClient, state and TaskManager).
- Mon 16 Nov: tasks 3-6 (grammar, planner, executor and step results, input router, `POST /api/task`).
- Tue 17 Nov: tasks 7-9 (compose continuation, approval flow, recovery, cancellation, injection tests, acceptance).

## Task Dependency Graph

```mermaid
flowchart TD
    W1[1 state and task manager] --> W3[3 grammar and resolver]
    W2[2 Gemini client] --> W4[4 prompts, agents, planner]
    W3 --> W4
    W4 --> W5[5 executor and step results]
    W1 --> W6[6 input router and task routes]
    W5 --> W7[7 compose, approval, recovery]
    W5 --> W8[8 cancellation and e-stop]
    W6 --> W9[9 properties and AT tests]
    W7 --> W9
    W8 --> W9
```

```json
{
  "waves": [
    {"name": "Foundation (Sun 15 Nov)", "tasks": ["1.1","1.2","1.3","2.1","2.2","2.3","2.4"], "depends_on": []},
    {"name": "Grammar and planner (Mon 16 Nov)", "tasks": ["3.1","3.2","3.3","4.1","4.2","4.3"], "depends_on": [1, 2]},
    {"name": "Executor and intake (Mon 16 Nov)", "tasks": ["5.1","5.2","5.3","5.4","6.1","6.2","6.3","6.4","6.5"], "depends_on": [3, 4]},
    {"name": "Compose, recovery, cancellation (Tue 17 Nov)", "tasks": ["7.1","7.2","7.3","7.4","8.1","8.2","8.3"], "depends_on": [5, 6]},
    {"name": "Verification (Tue 17 Nov)", "tasks": ["9.1","9.2","9.3","9.4","9.5"], "depends_on": [7, 8]}
  ]
}
```

## Tasks

- [ ] 1. State and task manager (Sun 15 Nov)
  - [ ] 1.1 Implement `state.py` models and transitions
    - Use Plan §7.2 models for `TaskPlan`, `TaskStep`, `StepResult`, `ErrorInfo`; internal `TaskHandle` (owner key, token, in-memory-only grants, retries), `CallBudget`, `ComposeOutput`; fixed user messages per error code; transition guards for both status machines (design diagrams). `CancellationToken` comes from `core/types.py`.
    - _Requirements: 2.10, 8.7_
  - [ ] 1.2 Implement `TaskManager`
    - IMPLEMENT the `TaskOwners` protocol of `core/types.py` (`register`, `owner_of`, `forget`), registering every task at creation and calling `DemoStore.register_task` in demo mode through that protocol/hook (no `bind_task`, no registrar); `MAX_ACTIVE_TASKS = 1` per owner key (X3: session id in demo, `None` in local, X17), stamping and comparing `session_id` as `None` in local mode; serve `token_for(task_id)` as the `McpServer` `token_provider`; apply `EVT_TASK_CANCEL {task_id|None, all, reason, session_id}` (with `task_id=None`, cancel the single active task of that `session_id`); duplicate and busy drops publish `EVT_ACTIVITY` with `data.code "busy"`; subscribe to `EVT_MULTIMODAL_INPUT`, `EVT_TASK_CANCEL`, `EVT_ESTOP`, `EVT_BROWSER_STATUS`; publish only `EVT_TASK_UPDATE`, `EVT_ACTIVITY`, `EVT_MODULE_STATUS`, each with `session_id` and `correlation_id`; `is_busy(owner_key)`, `owner_of`, idempotent `cancel`, in-memory only.
    - _Requirements: 1.2, 2.1-2.9, 2.11-2.14, 11.3, 11.4, 11.6_
  - [ ] 1.3 Write unit tests for the manager and transitions
    - Valid and invalid transitions, busy, duplicate id, per-owner-key partition in demo mode, local owner key `None` for any session, `TaskOwners` register/owner_of/forget and the `DemoStore.register_task` call, `EVT_TASK_CANCEL` with `task_id=None` applied to that `session_id`'s single task (never another session's), `all=true`, e-stop, restart behaviour, `session_id` on every publish.
    - _Requirements: 2.1-2.14_

- [ ] 2. Gemini client (Sun 15 Nov)
  - [ ] 2.1 Implement `rate_limiter.py` (token bucket from `GEMINI_MAX_RPM`)
    - Waits when empty, aborts at once when the cancellation token is set, injectable clock.
    - _Requirements: 10.6_
  - [ ] 2.2 Implement `gemini_client.py` with `genai.Client`: `preflight`, `interpret`, `compose_reply`, `recover`, `describe_region`
    - Structured output with `response_mime_type="application/json"` and Pydantic `response_schema`; re-validation; timeouts per kind (20/30/15, recover uses 20); DataKind declaration per Plan §7.6 and `EgressGuard.authorize`, `EgressDenied` -> `consent_required`; startup `models.list` preflight; `VisionResult` and the 400x400 crop guard; `describe_region` unavailable in demo mode; injected limiter hook (`check_gemini_budget()` before and `record_gemini_call()` on every outbound request, no-op in local mode, X2); `EgressGuard.authorize(kinds, purpose, session_id)` with the owner session id passed explicitly; `VisionResult` imported from `llm/models.py`; `describe_region` always consumes the task budget (X11); log kind/sizes/latency/outcome only. No IntentProvider/LLMProvider.
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.8, 10.9, 10.11, 10.12, 10.14_
  - [ ] 2.3 Implement retry, backoff, call counting, schema-repair, circuit breaker and safe error mapping
    - `CallBudget` consumed once per request that reaches the model (repair counts, transport retries do not); mapping table of the design (messages exactly Plan X11) with errors raised `from None`; a limiter `Exhausted` mid-task maps to `llm_unavailable`; breaker 3 failures / 30 s.
    - _Requirements: 1.4, 4.5, 10.5, 10.7, 10.10, 10.13_
  - [ ] 2.4 Write unit tests with a fake SDK
    - Retry/backoff on fake clock, 429 server delay, no retry on 4xx/safety, breaker, preflight, counting rule, EgressDenied mapping with session id, X11 message strings, demo-mode vision refusal, `describe_region` always counted, the **limiter test (AT-19 contribution)** (a fake `DemoLimiter` sees `check_gemini_budget` before and `record_gemini_call` on every outbound request including transport retries and repair re-asks; `Exhausted` makes no request and ends the task `llm_unavailable`, also mid-task; the local no-op records nothing), log redaction, and the **canary test**: fake SDK exceptions containing a planted API key and planted prompt text never appear in `ErrorInfo`, logs, bus payloads or HTTP bodies.
    - _Requirements: 10.1-10.14, 13.10, 13.11_

- [ ] 3. Grammar and reference resolver (Mon 16 Nov)
  - [ ] 3.1 Implement `grammar.py` per-intent grammar and `validate`
    - Includes the send/delete-name rejection.
    - _Requirements: 5.1, 5.2, 5.3, 5.8, 12.9_
  - [ ] 3.2 Implement restricted `resolve_ref`
    - Enforce the Plan §8.6 item 7 allow-list: sources only `get_screen_context` / `get_active_window` step data, targets only parameter values (never `tool`, `action`, `approval_grant_id`), `read_email` data and `request_confirmation` results never bindable; the same check for recover plans; discard any model-supplied `approval_grant_id`.
    - _Requirements: 5.4, 5.6, 5.7, 12.7_
  - [ ]* 3.3 Write Property tests 1 and 6
    - **Property 1: Executed tools are registered and grammar-allowed**
    - **Property 6: Reference resolution never evaluates code**
    - Include resolver unit tests: `$ref` to `read_email`, to `request_confirmation`, to `tool`, to `approval_grant_id`, and inside a recover plan, gives `plan_invalid`; `$ref` to a `get_screen_context` result binds into a parameter value (synthetic plan).
    - **Validates: Requirements 5.1-5.3, 5.6, 5.7, 12.2, 12.7, 12.9**

- [ ] 4. Prompts, agents and planner (Mon 16 Nov)
  - [ ] 4.1 Implement `prompts.py` and `agents.py`
    - Interpret prompt with trusted transcript, tool/intent catalogs and delimited untrusted target block (≤200 chars); compose prompt with delimited email blocks, trusted transcript outside them and data-only rule; recover prompt.
    - _Requirements: 4.1, 4.2, 4.3, 7.3_
  - [ ] 4.2 Implement `planner.py` prelude and handling table
    - Consent check (`ConsentStore.get(flag, session_id)` with the task owner's session id), `get_screen_context` via `McpServer.call_tool` (simulated handler in demo mode), the four target errors, `fused_intent`, `read_email.email_ref` set in code, clarification path, materialise steps.
    - _Requirements: 1.5, 1.7, 3.1-3.9, 4.4-4.8, 5.4, 5.5, 5.9_
  - [ ] 4.3 Write prelude and planner tests
    - Handling table, no Gemini call on prelude error, no email content in interpret request, `target_unresolved` deictic clarification.
    - _Requirements: 3.4, 4.3, 12.1_

- [ ] 5. Executor and step results (Mon 16 Nov)
  - [ ] 5.1 Implement `executor.py` step loop and step results
    - Preflight, `$ref` binding, `ToolInvocation`, the one-argument `McpServer.call_tool(inv)` (token from `token_provider`), cancel checks, `StepResult` handling, `task_update` after each step, deterministic recovery for retryable errors (once per step, never for `create_email_draft`), unknown-code handling.
    - _Requirements: 6.1, 6.10, 6.11, 6.12, 8.1, 8.2, 8.3, 8.6, 8.7_
  - [ ] 5.2 Implement confirmation handling
    - `request_confirmation` with `for_step_tool` and `for_step_parameters` (the four hash fields only) set only by the Executor, and `ToolInvocation.for_step_context = {identified_email, in_reply_to}` (display-only, never inside `for_step_parameters`); no double prompt; outcomes to error codes; nothing created on reject/expire/cancel.
    - Grant hygiene: keep grants only in the in-memory per-task map; strip `grant_id` from the `request_confirmation` `StepResult.data` BEFORE it is stored or published; inject `approval_grant_id` and `grant_id` only into the single `create_email_draft` `ToolInvocation`; the planner never sets them and `TaskStep.parameters` hold no grant.
    - _Requirements: 5.4, 6.2-6.9, 6.13_
  - [ ] 5.3 Write the grant canary test
    - Fake Security returns a planted grant id; scan every `EVT_TASK_UPDATE` payload, every `GET /api/task/{id}` body (before, during, after approval), `EVT_ACTIVITY` payloads and captured logs for the id (absent everywhere); assert `request_confirmation` `StepResult.data` has no `grant_id`, `create_email_draft` `TaskStep.parameters` hold no grant, and the `create_email_draft` `ToolInvocation` received by `call_tool` carries the grant exactly once and only after `approved`.
    - _Requirements: 6.13, 6.14, 13.14_
  - [ ]* 5.4 Write Property test 15
    - **Property 15: Grant hygiene**
    - **Validates: Requirements 5.4, 6.3, 6.13, 6.14**

- [ ] 6. Input router and task routes (Mon 16 Nov)
  - [ ] 6.1 Implement `backend/core/input_router.py`
    - `submit_voice(event) -> SubmitResult{accepted, reason?}`, `submit_typed(text, session, selected_email_id=None)`; typed `VoiceEvent` construction with `session_id=None` in local mode (X17); `MAX_INPUT_CHARS` / `DEMO_MAX_INPUT_CHARS` enforced for every typed path (X19); 423 when e-stop engaged; `INPUT_PATH=direct`: implicit `EVT_VOICE_CONTROL wake` (typed, local) BEFORE the input, `input_resolver.build_input(voice, gesture|None, now, target_unresolved)`, `EVT_MULTIMODAL_INPUT`, then `EVT_FUSION_HOLD {state:"emitted"}` AFTER it, demo adapter simulated `activate` for `selected_email_id`; `INPUT_PATH=fusion`: `EVT_GESTURE` (first), implicit `wake` (typed, local), `EVT_VOICE`, with Fusion publishing `emitted`; `voice_gateway` never publishes the implicit wake; failure modes of Requirement 15.9.
    - _Requirements: 15.1-15.9_
  - [ ] 6.2 Implement `POST /api/task`
    - Check order: session/CSRF/Origin -> role -> `DemoLimiter.check_task` (demo) -> validation -> e-stop -> busy (`TaskManager.is_busy`, 409 `reason busy`) -> `submit_typed`; bus listener registered before submit; 3 s wait for the `MultimodalInput` matching `utterance_id` and session; `202 {correlation_id|null, utterance_id}`; error mapping per Plan §7.3; 503 `unavailable` when `llm` status is `error`; `is_busy(owner_key)`; text length by `MAX_INPUT_CHARS` / `DEMO_MAX_INPUT_CHARS`.
    - _Requirements: 16.1-16.7_
  - [ ] 6.3 Implement `GET /api/task/{id}` and `POST /api/task/{id}/cancel`
    - Owner check through `TaskOwners.owner_of` in demo mode (404 for other sessions, never 403; local roles share owner key `None`); 409 `not_pending` for finished tasks; no `POST /api/task/confirm`.
    - _Requirements: 9.6, 11.1, 11.2, 16.8_
  - [ ] 6.4 Write router and route tests (AT-16)
    - Exactly one typed `voice_only` input; event order for both paths (direct: wake, input, emitted; fusion: gesture, wake, voice); `SubmitResult` for voice; local `session_id=None`; empty and 501-char text 422 (route and `submit_typed`, X19); busy 409; e-stop 423; overlay 403; `selected_email_id` 422 in local mode and for unknown ids; non-deictic text does not wait; demo limiter rejection means zero router and zero Gemini calls; wait timeout returns `correlation_id: null`; missing consent gives 202 then `consent_required`; path parity direct vs fusion (Property 12).
    - _Requirements: 13.7, 15.1-15.9, 16.1-16.8_
  - [ ]* 6.5 Write Property tests 9, 12 and 13
    - **Property 9: Single active task per owner key**
    - **Property 12: Input path equivalence**
    - **Property 13: Session isolation of tasks**
    - **Validates: Requirements 2.1-2.3, 2.11, 11.1, 13.6, 15.5, 15.6, 17.5**

- [ ] 7. Compose continuation, approval flow and recovery (Tue 17 Nov)
  - [ ] 7.1 Implement `compose.py`
    - `derive_to`, `derive_subject`, `sanitise_body`, advisory heuristics, step builder, revision +1, `email_content_to_llm` consent check before compose, `missing_information` for unknown `user_address`.
    - _Requirements: 7.1-7.9_
  - [ ] 7.2 Implement the approval flow end to end with simulated tools
    - Reply sequence prelude -> `read_email` -> compose -> `request_confirmation` -> approval -> `create_email_draft`; preview shown before any draft exists.
    - _Requirements: 6.2-6.9_
  - [ ] 7.3 Implement recovery table, login pause and single `recover` call
    - One retry per step, login pause waiting for `EVT_BROWSER_STATUS` ready up to 120 s with cancel support then one retry, unknown code handling, call-cap accounting, recover result through the grammar.
    - _Requirements: 1.4, 8.2-8.6_
  - [ ]* 7.4 Write Property tests 2, 3, 4, 7, 8, 10, 11
    - **Property 2: Approval-required steps never run without a hash-matching grant**
    - **Property 3: Injected email text cannot change `to`, steps or tool names**
    - **Property 4: Call cap**
    - **Property 7: Subject normalisation**
    - **Property 8: Body sanitation**
    - **Property 10: Interpretation never contains email content**
    - **Property 11: Retry bound**
    - **Validates: Requirements 1.3, 1.4, 4.3, 6.7, 6.9, 6.12, 7.4-7.9, 8.3, 12.1, 12.3-12.6**

- [ ] 8. Cancellation and emergency stop (Tue 17 Nov)
  - [ ] 8.1 Implement cancellation paths
    - `cancel`, `EVT_TASK_CANCEL` handling (payload `{task_id|None, all, reason, session_id}`), REST cancel, `ConfirmationRegistry.cancel_for_task`, token passed to tool, limiter, login-pause and Gemini waits, step statuses after cancel.
    - _Requirements: 9.1-9.3, 9.5_
  - [ ] 8.2 Implement e-stop path
    - `EVT_ESTOP` cancels every active task with `error.code="estop"`, no further Gemini calls, `estop` tool results terminal.
    - _Requirements: 2.8, 9.4_
  - [ ]* 8.3 Write Property tests 5 and 14
    - **Property 5: Cancellation leaves no running step**
    - **Property 14: Safe error surface**
    - **Validates: Requirements 9.1-9.3, 9.5, 10.10, 13.10**

- [ ] 9. Acceptance tests (Tue 17 Nov)
  - [ ] 9.1 AT-06 and AT-10 integration tests with mocked Gemini and tools
    - AT-06: approval order, full preview before any draft, no draft on reject/expire, hash mismatch denied by the real gate. AT-10: retryable failure retried once, compose uses the `read_email` result, cap 3, `create_email_draft` never retried.
    - AT-06: approval order, full preview before any draft, no draft on reject/expire, hash mismatch denied by the real gate. AT-10: retryable failure retried once, compose uses the `read_email` result, cap 3, `create_email_draft` never retried.
    - _Requirements: 6.8, 13.1, 13.3, 13.13_
  - [ ] 9.2 AT-09 orchestrator-half and AT-03 single-task consequence tests
    - Cancel mid-read, mid-confirmation and mid-login-pause; e-stop; REST cancel owner checks; second input of the same owner key dropped with one `busy` (local: any dashboard or overlay session shares owner key `None`).
    - Cancel mid-read, mid-confirmation and mid-login-pause; e-stop; REST cancel owner checks; second input of the same owner key dropped with one `busy` (local: any dashboard/overlay session shares owner key `None`).
    - _Requirements: 9.1-9.5, 13.2, 13.6_
  - [ ] 9.3 AT-12 injection test with the synthetic injection email from the mock mailbox
    - Recipient, steps and approval are unchanged by injected text.
    - Recipient, steps and approval are unchanged by injected text.
    - _Requirements: 12.1-12.7, 13.4_
  - [ ] 9.4 AT-13 simulated Demo C and AT-21 demo reply flow end to end with mocked Gemini and simulated handlers
    - AT-13: via `POST /api/task {text, selected_email_id}`; assert the mock draft is `saved_unsent`, preview preceded the draft, no send path exists. The live run on `gmail_like.html` is a P8 `execution-layer` task.
    - AT-21 (shared with `demo-mode`, run in demo mode with the demo-mode simulated handlers and mock mailbox): the full preview exists before any draft; approval is required and comes only from the trusted resolve call; the mock draft is stored unsent; the synthetic injection email cannot change the recipient; no send path exists; the grant canary of 5.3 also holds in this run.
    - _Requirements: 13.5, 13.8, 13.12, 14.1_
  - [ ] 9.5 Mode checks
    - Same code in both modes: demo-mode run asserts `session_id` on every published event, per-session consent and egress with explicit session ids (two-session test), `describe_region` refusal, no Gemini call from a limited request; local-mode run asserts `session_id=None` on every event and one global active task.
    - _Requirements: 17.1-17.6_
