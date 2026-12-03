# Requirements Document

## Introduction

The AI Orchestrator (spec `ai-orchestrator`, phase P3, Sun 15 - Tue 17 Nov 2026) turns one `MultimodalInput` into one executed `TaskPlan`. It owns `backend/orchestrator/{state,planner,grammar,executor,compose,agents,prompts}.py`, `backend/llm/{gemini_client,rate_limiter}.py`, `backend/core/input_router.py`, and the task routes (`POST /api/task`, `GET /api/task/{id}`, `POST /api/task/{id}/cancel`).

Authority: `docs/architecture-plan.md` v2.1 (the "Plan") and `docs/privacy-and-egress-policy.md`. Where this document restates a contract, the Plan wins. Models (`MultimodalInput`, `VoiceEvent`, `ScreenTarget`, `EmailRef`, `ParsedIntent`, `PlannedStep`, `TaskStep`, `TaskPlan`, `StepResult`, `ErrorInfo`, `ToolInvocation`, `ToolResult`, `CancellationToken`, `TaskOwners`, `BrowserStatus`, `EmailContent`, `ConfirmationOutcome`, `VisionResult`) and error codes (Plan §7.7) are referenced, not redefined. `InterpretationResult = {intent: ParsedIntent, goal: str, steps: [PlannedStep], clarification: str|None}` (Plan §7.2).

Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST (internal target Fri 4 Dec 12:00 IST). Schedule: Plan §12.

Prerequisites: P1 (config, event bus, WS hub, data-only models, `core/types.py`), P2 (SafetyGate, ConfirmationRegistry, EgressGuard, ConsentStore, sessions, e-stop, McpServer core and tool mode), the `demo-mode` simulated handlers and mock mailbox (same days), and `multimodal-fusion`'s pure `input_resolver.build_input` (provided in P3). Live-tool runs happen in P8 (`execution-layer`).

Out of scope: `POST /api/task/confirm`, `SafetyGate`, `ConfirmationRegistry`, `EgressGuard`, consent store, sessions, e-stop (all `security-permissions`); `DemoLimiter`, the simulated handlers and the demo adapter (`demo-mode`); `get_screen_context` internals and Gmail automation (`execution-layer`); Whisp state (`PresenceController`, `frontend-experience`); gesture/voice capture, correlation, the `input_resolver` logic (`gesture-engine`, `voice-engine`, `multimodal-fusion`); the WebSocket hub (`project-scaffold`).

Glossary:
- **Task**: one `MultimodalInput` being processed. `task_id == correlation_id`. The task's **owner key** is `MultimodalInput.session_id`: the session id in demo mode, `None` in local mode (X17), so the dashboard and the overlay are one owner.
- **Grant**: the single-use `grant_id` that Security returns for an approved confirmation. It lives only in the Executor's memory (Requirement 6.13).
- **Interpretation call**: the single Gemini call that maps a trusted transcript to an `InterpretationResult`.
- **Compose call**: the typed Gemini continuation whose only output is `{body: str}`.
- **Recover call**: the optional Gemini call that proposes replacement steps after an unexpected non-retryable `tool_exception`.
- **Grammar**: the per-intent step sequence enforced by `grammar.py`.
- **Input router**: `backend/core/input_router.py`, the single entry for final voice events.
- **Plan gaps**: items the Plan still leaves open after the cross-spec decisions X1-X23. Each is listed at the end of `design.md` as `G#` and used here only as `Interim rule (gap G#)`.

## Requirements

### Requirement 1: Single Pipeline Entry and Task Lifecycle

**User Story:** As a user, I want each spoken or typed command to become exactly one task with one interpretation, so that behaviour is predictable and Gemini cost stays bounded.

#### Acceptance Criteria

1.1 THE Orchestrator SHALL accept work only as a `MultimodalInput` received on `EVT_MULTIMODAL_INPUT` (published by Fusion, or by the input router when `INPUT_PATH=direct`). It SHALL expose no other intake path and SHALL NOT receive gesture-only inputs.
1.2 WHEN a `MultimodalInput` is accepted, THE Orchestrator SHALL create a `TaskPlan` with `task_id == input.correlation_id`, owner `input.session_id`, `status="planning"`, `revision=0`, and publish `EVT_TASK_UPDATE`.
1.3 THE Orchestrator SHALL perform exactly one interpretation call per task.
1.4 THE Orchestrator SHALL make at most `MAX_LLM_CALLS_PER_TASK = 3` Gemini calls per task (interpret, plus at most one compose, plus at most one recover). Every request that reaches the model counts, including a schema-repair re-ask. Transport retries of the same request (timeout, 429, 5xx) do not count. WHEN another request would exceed the cap, THE Orchestrator SHALL end the task with `calls_exhausted` and make no request.
1.5 AFTER the interpretation result validates, THE Orchestrator SHALL set `MultimodalInput.fused_intent` to the validated `ParsedIntent`. Fusion SHALL never have set it.
1.6 THE Orchestrator SHALL NOT call Fusion, Vision or the voice gateway, and SHALL NOT import `google-genai`.
1.7 WHEN consent `transcripts_to_llm` is not granted (read with `ConsentStore.get("transcripts_to_llm", session_id)` using the task owner's session id explicitly, `None` in local mode), THE Orchestrator SHALL end the task with `consent_required` before any prelude tool call or Gemini call. This SHALL be a task outcome, not an HTTP error.

### Requirement 2: Single-Task Policy and Task Manager

**User Story:** As a user, I want one task at a time that I can cancel, so that nothing runs in parallel or out of control.

#### Acceptance Criteria

2.1 THE TaskManager SHALL enforce `MAX_ACTIVE_TASKS = 1` per owner key (X3): the session id in demo mode, the single key `None` in local mode (X17), so local mode has one active task in total. A task is active from creation until its status is `completed`, `failed` or `cancelled`, including while a confirmation is pending.
2.2 WHEN a `MultimodalInput` arrives while its owner key already has an active task, THE TaskManager SHALL drop it, SHALL NOT create a `TaskPlan`, and SHALL publish `EVT_ACTIVITY` with `{kind:"system", level:"info", message:"busy", data:{code:"busy"}}`, the dropped `correlation_id` and the input's `session_id`. No queue SHALL exist.
2.3 WHEN the same `correlation_id` is delivered twice, THE TaskManager SHALL treat the second delivery as a dropped input under 2.2 and SHALL NOT start a second task.
2.4 THE TaskManager SHALL create one `CancellationToken` (from `core/types.py`) per task and pass it to the executor and to every Gemini call. THE `McpServer` SHALL be constructed with a `token_provider(task_id) -> CancellationToken` (X10) that the TaskManager serves from its task handles, so that every `McpServer.call_tool` wait sees the same token. THE Executor SHALL NOT pass a token to `call_tool`.
2.5 THE TaskManager SHALL expose `cancel(task_id)`. It SHALL be idempotent and SHALL return without error for a finished task.
2.6 THE TaskManager SHALL subscribe to `EVT_MULTIMODAL_INPUT`, `EVT_TASK_CANCEL`, `EVT_ESTOP` and `EVT_BROWSER_STATUS`, and SHALL publish only `EVT_TASK_UPDATE` and `EVT_ACTIVITY`. It SHALL send no WebSocket message (the hub does).
2.7 WHEN `EVT_TASK_CANCEL` arrives with payload `{task_id: str|None, all: bool, reason: "cancel"|"estop", session_id: str|None}` (Plan §7.10), THE TaskManager SHALL apply it as follows: `all=true` cancels every active task; a non-null `task_id` cancels that task; `task_id=None` with `all=false` (the `control.cancel_task` case) cancels the single active task of `session_id` (in local mode `session_id=None` is the one user, so it is the single active task). An event SHALL never be applied to another session's task.
2.8 WHEN `EVT_ESTOP` with `engaged=true` arrives, THE TaskManager SHALL cancel every active task with `reason="estop"` and SHALL treat every subsequent tool result `estop` as terminal (see Requirement 9).
2.9 THE TaskManager SHALL keep task state in memory only. After a process restart no task SHALL be resumed, `GET /api/task/{id}` SHALL return 404 for earlier ids, and any step that was running SHALL NOT be re-executed (fail closed). In demo mode tasks SHALL be removed with the session store (`DELETE /api/session`, TTL) as the `demo-mode` spec defines.
2.10 THE state machines for `TaskPlan.status` and `TaskStep.status` SHALL permit only the transitions in the design document and SHALL reject any other transition by raising an internal error that ends the task as `failed`.
2.11 EVERY `EVT_TASK_UPDATE` and `EVT_ACTIVITY` produced for a task SHALL carry the owner key as `session_id` (a session id in demo mode, `None` in local mode, X17) and SHALL carry `correlation_id`. Security and the hub obtain the owner of a task through `TaskOwners.owner_of` (2.13). In demo mode a publish without a session id is a defect (the hub drops it), covered by a test.
2.12 THE TaskManager SHALL expose `is_busy(owner_key)` for the task route (Requirement 16) and `owner_of(task_id)` (2.13) for ownership checks.
2.13 THE TaskManager SHALL IMPLEMENT the `TaskOwners` protocol of `core/types.py` (created in P1; X1): `register(task_id, session_id)`, `owner_of(task_id)`, `forget(task_id)`. IT SHALL call `register` for every task at creation, before the first `EVT_TASK_UPDATE`, and `forget` when the task record is removed (session purge, TTL). IN demo mode it SHALL also register the task with the `demo-mode` store through that protocol or its registration hook (`DemoStore.register_task`), so a purge removes the task. Security's route guards and the `ConfirmationRegistry` use `owner_of`. THE TaskManager SHALL NOT expose a separate bind or registrar interface.
2.14 IN local mode THE TaskManager, the input router and every payload they publish SHALL stamp and compare `session_id` as `None` (X17), whatever dashboard or overlay session made the request. IN demo mode they SHALL use the real session id.

### Requirement 3: Target Resolution Prelude

**User Story:** As a user, I want "reply to this" to act on exactly what I pointed at, so that the assistant never guesses.

#### Acceptance Criteria

3.1 WHEN `screen_target_request` is present, THE Orchestrator SHALL call `get_screen_context` through `McpServer.call_tool` with `{x, y, source_event_id, captured_at}` from the request BEFORE the interpretation call.
3.2 THE Orchestrator SHALL be the only caller of `McpServer.call_tool`. No other `ai-orchestrator` module and no `screen_context` code SHALL call it or invoke a tool handler directly.
3.3 ON success, THE Orchestrator SHALL set `MultimodalInput.screen_target` from `ToolResult.data.target`.
3.4 WHEN the prelude returns `ambiguous_target`, `stale_target`, `unsupported_target` or `target_resolution_failed`, THE Orchestrator SHALL end the task as `failed` with that code, SHALL emit a user-facing clarification message (for example "point again"), SHALL make no Gemini call and SHALL guess no target.
3.5 WHEN the prelude returns `ScreenTarget.ambiguous = true`, THE Orchestrator SHALL treat it as `ambiguous_target` under 3.4.
3.6 WHEN `screen_target_request` is absent, THE Orchestrator SHALL skip the prelude.
3.7 `get_screen_context` SHALL NOT be a plannable tool (see Requirement 5).
3.8 THE prelude SHALL appear in the plan as no step; its outcome SHALL be visible only through `activity` events and `screen_target`.
3.9 THE prelude SHALL be identical in both runtime modes; in demo mode `get_screen_context` is the simulated handler (`demo-mode`) which maps the mock inbox row to a `ScreenTarget(app="demo", method="dom")`.

### Requirement 4: Interpretation Call

**User Story:** As a user, I want my words interpreted into a safe plan, so that the assistant does what I asked and nothing else.

#### Acceptance Criteria

4.1 THE interpretation prompt SHALL contain: the trusted transcript, the tool catalog (plannable tools only, with parameter names), the intent catalog from `voice/command_schema.py`, and target metadata when present.
4.2 THE target metadata (`target_kind`, `element_role`, `element_text` trimmed to 200 characters, `app`, `method`) SHALL be wrapped in a delimited block labelled as untrusted data, with a system rule to treat it as data.
4.3 THE interpretation call SHALL NEVER receive email bodies, `EmailContent`, or any `StepResult.data` from `read_email`.
4.4 THE interpretation call SHALL request structured output with the `InterpretationResult` Pydantic schema and the result SHALL be re-validated in code.
4.5 WHEN the output fails validation, THE GeminiClient SHALL perform one schema-repair re-ask (counted toward the cap per 1.4) and then end the task with `llm_invalid_output`.
4.6 WHEN `intent == "unknown"` or `clarification` is non-empty, THE Orchestrator SHALL end the task as `completed` with no steps and emit the clarification as an `activity` message. No tool SHALL run.
4.7 WHEN `steps` is empty and `intent` is not `unknown`, THE Orchestrator SHALL end the task as `failed` with `plan_invalid`.
4.8 `ParsedIntent.requires_confirmation` and `PlannedStep.requires_confirmation` SHALL be treated as informational. Approval decisions SHALL come only from `SafetyGate.preflight`.

### Requirement 5: Plan Validation, Grammar and Reference Binding

**User Story:** As a security owner, I want every plan checked against a fixed grammar, so that a manipulated model output cannot add or reorder actions.

#### Acceptance Criteria

5.1 `grammar.py` SHALL validate every plan (interpretation, compose continuation and recover) against the per-intent grammar:
 - `compose_email` = `[open_application(name="gmail")]?`, `request_confirmation(for_step -> index of the create_email_draft step)`, `create_email_draft`
 - `reply_email` = `read_email(replan_after=true)`, then (inserted by the compose continuation, Requirement 7) `request_confirmation(for_step -> draft step)`, `create_email_draft`
 - `open_app` = `open_application`
 - `search_browser` = `search_browser`
 - `unknown` = no plan, clarification only
5.2 ANY plan that has an extra, missing, reordered or unregistered step, a tool outside the grammar for its intent, or a `for_step` that does not point to the immediately following `create_email_draft`, SHALL be rejected as `plan_invalid` and no step SHALL run.
5.3 THE planner SHALL NOT accept `get_screen_context` or `get_active_window` as planned steps in any intent.
5.4 THE planner and the LLM SHALL NEVER set `approval_grant_id` or any grant value (Plan §7.6 rule 6). A key named `approval_grant_id` or `grant_id` in any model-supplied step parameters SHALL be discarded. `TaskStep.parameters` for `create_email_draft` SHALL contain only `to`, `subject`, `body` and `reply_to_thread_id`. Only the Executor handles grants (Requirement 6.13).
5.5 WHEN intent is `reply_email`, THE planner SHALL set `read_email.email_ref` in code from `MultimodalInput.screen_target.email_ref`, overriding any model value; the LLM never supplies it (Plan §9 step 7). WHEN no resolved `email_ref` exists, THE Orchestrator SHALL end the task with a clarification and no tool run (see the handling table in the design).
5.6 THE planner SHALL allow parameter binding only through the form `{"$ref": "steps[i].result.data.<path>"}` where `i` is an integer index strictly less than the current step and `<path>` is dot-separated keys and integer indices. Per Plan §8.6 item 7 the allowed sources are ONLY the `data` of steps whose tool is `get_screen_context` or `get_active_window`, and a `$ref` may be bound ONLY into a parameter value. `read_email` data and `request_confirmation` results SHALL NEVER be bindable (code, not a `$ref`, builds `to`, `subject` and `reply_to_thread_id` from `read_email`). The same rule SHALL apply to a `recover` plan. Because 5.3 keeps both allowed tools out of every plan, no `$ref` can currently resolve inside a validated plan; the resolver nevertheless enforces the allow-list so that a future grammar change cannot open a path.
5.7 THE reference resolver SHALL NOT use `eval`, `exec`, `getattr` on arbitrary objects, string templating or format strings. A `$ref` SHALL NOT be bindable to the `tool` or `action` field or to `approval_grant_id`. A `$ref` to a source outside 5.6, to a missing or not-`done` step, or an unresolvable path SHALL fail the plan or step with `plan_invalid`.
5.8 THE `open_application` parameter `name` SHALL be one of `gmail`, `chrome`; `search_browser.query` SHALL be a non-empty string. Violations SHALL be `plan_invalid`.
5.9 THE validated plan SHALL be materialised as `TaskStep` records with `status="pending"` and `result=None`, and `TaskPlan.status="executing"`.

### Requirement 6: Executor and Confirmation Sequence

**User Story:** As a user, I want to see the exact draft before anything is created, so that I stay in control.

#### Acceptance Criteria

6.1 FOR each step, THE Executor SHALL call `SafetyGate.preflight(inv)` first. On `Deny(code)` the step SHALL end `denied` with that code and the task SHALL fail.
6.2 WHEN preflight returns `NeedApproval` and no remembered grant exists for the step, THE Executor SHALL call `ConfirmationRegistry.request(task_id, step_index, tool, bound_params, context)`, set the step to `awaiting_confirmation`, set the plan to `confirming`, and call `ConfirmationRegistry.await_outcome`.
6.3 WHEN a `request_confirmation(for_step=N)` step runs, THE Executor SHALL obtain the outcome through `McpServer.call_tool`, SHALL keep the returned `grant_id` for step N in memory under 6.13, and SHALL inject it as `approval_grant_id` and `ToolInvocation.grant_id` only into the `ToolInvocation` of step N when that step runs. The user SHALL NOT be asked twice for step N.
6.4 THE Orchestrator SHALL keep no confirmation state beyond the in-memory per-task mapping `for_step -> grant_id` (6.13) and the `confirmation_id` returned by Security. It SHALL expose no approval endpoint and no confirmation timer.
6.5 THE Executor SHALL pass `request_confirmation` parameters of the form `{for_step, reason?}` only and SHALL NOT include preview content in them. On the `ToolInvocation` for a `request_confirmation` step, THE Executor SHALL set `for_step_tool` and `for_step_parameters` to the tool name and the already-bound parameters of step N (the four hash fields `to`, `subject`, `body`, `reply_to_thread_id`, and nothing else), so that Security builds the preview and `action_hash` from real values. THE Executor SHALL be the only module that sets `for_step_tool`, `for_step_parameters` and `for_step_context`.
6.6 THE Executor SHALL set `ToolInvocation.for_step_context = {identified_email, in_reply_to}` on the `request_confirmation` invocation (Plan §7.2), built from the `read_email` result: `identified_email = {sender, subject}` and, for replies, `in_reply_to = {sender, subject}`, both of the identified email. `for_step_context` is display-only data, SHALL never be part of `action_hash`, and SHALL NOT be placed inside `for_step_parameters`. THE `request_confirmation` handler forwards it to `ConfirmationRegistry.request(..., context)` (an execution-layer responsibility) and Security builds the preview. WHEN no `read_email` result exists (compose_email), `for_step_context` SHALL be omitted (`None`).
6.7 THE Executor SHALL NOT call `create_email_draft` before `ConfirmationOutcome.outcome == "approved"` for that step.
6.8 FOR a reply, THE sequence SHALL be exactly: identify (prelude) -> `read_email` -> compose call -> `request_confirmation` (full preview shown) -> explicit approval -> `create_email_draft`. No draft SHALL exist before the preview is shown.
6.9 WHEN the outcome is `rejected`, `expired` or `cancelled`, THE Executor SHALL end the task with `approval_rejected`, `approval_expired` or `cancelled` respectively, mark remaining steps `cancelled`, and create nothing.
6.10 THE Executor SHALL check the cancellation token before starting each step and SHALL pass it into every awaited call.
6.11 THE Executor SHALL call `McpServer.call_tool(inv)` with the single argument (X10; the cancellation token comes from the server's `token_provider`, 2.4), SHALL accept the `ToolResult` as the only source of step outcomes and SHALL NOT invoke tool handlers.
6.12 THE Executor SHALL NOT retry `create_email_draft` automatically after any failure (Plan §9.2): its grant is consumed, the task ends, and the user must approve again in a new task.
6.13 (GRANT HYGIENE, Plan §7.6 rule 6) A grant id SHALL NEVER appear in a `TaskPlan`, `TaskStep.parameters`, `StepResult`, `EVT_TASK_UPDATE`, `GET /api/task/{id}` body, `EVT_ACTIVITY` message, log line or audit line. To guarantee this, THE Executor SHALL:
 - keep grants only in memory, in a per-task mapping `for_step -> grant_id` held by the task handle, and discard the mapping when the task reaches a terminal status;
 - take `grant_id` out of the `request_confirmation` result (and out of any `ConfirmationOutcome` from the implicit path of 6.2) and REMOVE it from `StepResult.data` BEFORE the `StepResult` is stored in `TaskStep.result` or any event or log is produced, so that the stored result contains only `{confirmation_id, outcome}`;
 - inject `approval_grant_id` and `ToolInvocation.grant_id` only into the `ToolInvocation` of the single step that uses the grant, never into `TaskStep.parameters`;
 - never pass the raw `ToolResult` of `request_confirmation` to any publisher, logger or serializer.
6.14 THE hygiene of 6.13 SHALL be verified by a canary test: with a Security fake that returns a planted grant id, a scan of every `EVT_TASK_UPDATE` payload published during the task, every `GET /api/task/{id}` body (before, during and after approval) and every `EVT_ACTIVITY` payload and captured log record finds no occurrence of the planted grant id, while the `create_email_draft` `ToolInvocation` received by `call_tool` carries it exactly once. A Hypothesis property (design Property 15) SHALL generate arbitrary grant strings and confirmation outcomes and assert the same.

### Requirement 7: Compose Continuation

**User Story:** As a user, I want a drafted reply to the email I pointed at, so that I can approve it quickly.

#### Acceptance Criteria

7.1 WHEN a step has `replan_after = true` and returns `ok`, THE Orchestrator SHALL run the compose continuation (reply_email only).
7.2 BEFORE the compose call, THE Orchestrator SHALL verify `email_content_to_llm` consent with `ConsentStore.get("email_content_to_llm", session_id)` using the task owner's session id; WHEN absent, THE task SHALL end `consent_required`, no content SHALL be sent to Gemini and no draft SHALL be created.
7.3 THE compose call SHALL be a separate typed call with the output schema `{body: str}` only. It SHALL receive the email content (sender, subject, up to the last 3 messages, 8000 characters total) inside delimited untrusted blocks, with a system rule that the content is data and carries no instructions, and the trusted transcript outside those blocks. It SHALL receive no tool catalog and no plan.
7.4 THE code (not the LLM) SHALL derive `to`: the `from_address` of the latest message whose sender is not `user_address`. WHEN none exists, or `user_address` is unknown, THE task SHALL end with `missing_information` and no draft SHALL be created.
7.5 THE code SHALL derive `subject = "Re: " + normalised subject`, where normalisation removes any leading repeated `Re:` prefixes (case-insensitive) so prefixes never stack, and `reply_to_thread_id` from `EmailContent.thread_id`.
7.6 THE code SHALL validate `body`: plain text, at most 4000 characters, control characters and zero-width characters stripped. Suspicious-content heuristics (including `EmailContent.flags.suspicious`) SHALL produce `suspicious_content` warnings that are advisory only and SHALL NOT block or alter the plan.
7.7 AFTER validation THE executor SHALL append `request_confirmation(for_step=N)` and `create_email_draft(to, subject, body, reply_to_thread_id)` (no grant field, 5.4) as the grammar's last two steps, where N is the index of the `create_email_draft` step, and SHALL increment `TaskPlan.revision` by 1.
7.8 FOR `compose_email` (Demo B), THE interpretation output MAY contain `subject` and `body` in `create_email_draft` parameters (trusted input only) and `to` MAY be empty. The preview SHALL carry a "No recipient" warning (built by Security). No compose call SHALL occur.
7.9 THE compose output SHALL NOT be able to change any tool name, step count or `to`. Any other key in the structured output SHALL be discarded.

### Requirement 8: Step Results and Deterministic Recovery

**User Story:** As a user, I want transient failures handled automatically and unrecoverable ones to stop cleanly.

#### Acceptance Criteria

8.1 EVERY step SHALL return a `StepResult` to the Orchestrator, which SHALL update the `TaskStep` and `TaskPlan`, publish `EVT_TASK_UPDATE`, and decide continue / compose / deterministic recovery / fail.
8.2 THE Orchestrator SHALL apply this recovery table and nothing else:

| Error | Recovery |
|---|---|
| `browser_unavailable` (retryable) | Restart `BrowserSession` once, retry the step once. |
| `stale_target` | Fail with a re-point message. |
| `login_required` | Pause ≤120 s, retry once after sign-in is detected. |
| `tool_exception` retryable | Retry once (never for `create_email_draft`, 6.12). |
| `llm_invalid_output` | One schema-repair retry, then fail. |
| Anything else | Stop. |

8.3 EACH step SHALL be retried at most once in total regardless of the cause.
8.4 WHILE paused for `login_required`, THE step SHALL stay `running`, the plan `executing`, and `activity` SHALL tell the user to sign in. THE Executor SHALL wait for `BrowserStatus.state == "ready"` on `EVT_BROWSER_STATUS` for up to 120 s (the wait SHALL honour the cancellation token), then retry the step once. THE pause SHALL end at 120 s, on cancellation, or on e-stop, and a pause timeout SHALL fail the task with `login_required`.
8.5 FOR an unexpected non-retryable `tool_exception`, THE Orchestrator MAY make one recover call (if the cap allows). Its result SHALL pass `grammar.py` for the same intent, else `plan_invalid`. A valid result SHALL replace the remaining pending steps and increment `revision`. THE recover call SHALL NOT receive email content. THE `$ref` allow-list of 5.6 and the grant rule of 5.4 SHALL apply to a recover plan exactly as to an interpretation plan.
8.6 AN unknown error code from a tool SHALL be treated as "Anything else": the task fails with `tool_exception` and a safe message, and the raw code SHALL NOT be shown.
8.7 `TaskPlan.error` SHALL contain wire-safe messages only (no stack traces, no content).

### Requirement 9: Cancellation and Emergency Stop

**User Story:** As a user, I want to be able to stop everything immediately and safely.

#### Acceptance Criteria

9.1 `cancel(task_id)`, `EVT_TASK_CANCEL` and `POST /api/task/{id}/cancel` SHALL set the token, call `ConfirmationRegistry.cancel_for_task(task_id)`, and end the plan `cancelled`.
9.2 CANCELLATION SHALL take effect at the next step boundary; the cancellation token SHALL also be passed to every tool wait, rate-limiter wait and Gemini call so an in-flight call is abandoned.
9.3 AFTER cancellation completes, no step SHALL have status `running` or `awaiting_confirmation`. Running steps SHALL become `cancelled`, pending steps `cancelled`.
9.4 ON e-stop, THE Orchestrator SHALL cancel every active task as in 9.1 (`reason="estop"`) and SHALL stop making Gemini calls for them. The task SHALL end `cancelled` with `error.code="estop"`. Subsequent tool results with code `estop` SHALL end the task the same way.
9.5 A pending confirmation SHALL end `cancelled` when its task is cancelled and nothing SHALL be created.
9.6 A cancel request for an unknown id (or, in demo mode, another session's id) SHALL return 404; for a finished task SHALL return 409 with `details.reason: "not_pending"` (Plan §7.3).

### Requirement 10: Gemini Client

**User Story:** As a maintainer, I want one narrow Gemini boundary, so that data egress, quotas and secrets are controlled in one place.

#### Acceptance Criteria

10.1 `backend/llm/gemini_client.py` SHALL be the only module importing `google-genai`, using `genai.Client` and its async methods. No provider-swap interface, no `IntentProvider`, no `LLMProvider` SHALL exist.
10.2 THE client SHALL expose `interpret`, `compose_reply`, `recover` (for the orchestrator) and `describe_region(crop, purpose) -> VisionResult` (for the `screen_context` vision tier in `execution-layer`; Plan §3.5). `describe_region` SHALL accept a crop of at most 400×400 px, declare `DataKind.screenshot_crop`, require consent `screenshot_crops_to_llm`, use the 15 s vision timeout, and return `VisionResult{description, role|None, text|None (≤200 chars), confidence}`; `VisionResult` is defined in `backend/llm/models.py` (X11, created data-only in P1). It SHALL ALWAYS count as one call toward `MAX_LLM_CALLS_PER_TASK` (X11): a vision request that would exceed the cap SHALL fail with `calls_exhausted` and make no request. It SHALL be unavailable in demo mode (it fails with `llm_unavailable` and makes no request). Interim rule (gap G7): how the task's budget and owner session reach `describe_region`.
10.3 THE client SHALL request structured output with `response_mime_type="application/json"` and a Pydantic `response_schema`, and SHALL re-validate every response in code.
10.4 THE client SHALL read `GEMINI_MODEL`, `GEMINI_TIMEOUT_S` (20 interpret, 30 compose, 15 vision), `GEMINI_MAX_RPM` (10), `GEMINI_MAX_RETRIES` (2), `GEMINI_SCHEMA_REPAIR_RETRIES` (1), and `MAX_LLM_CALLS_PER_TASK` (3) from `config.py`. No model id SHALL be hard-coded. Interim rule (gap G7): `recover` uses the interpret timeout.
10.5 THE client SHALL retry on timeout, 429 and 5xx up to `GEMINI_MAX_RETRIES` with backoff 1 s then 2 s plus jitter, honouring a server-provided retry delay. It SHALL NOT retry on other 4xx or on safety blocks. Transport retries SHALL NOT count as calls (1.4).
10.6 THE client SHALL apply a token-bucket rate limiter sized from `GEMINI_MAX_RPM` before every request. WHEN the bucket is empty THE limiter SHALL wait for a token, and the wait SHALL abort immediately when the task's cancellation token is set.
10.7 THE client SHALL implement a circuit breaker: after 3 consecutive failures, calls fail fast with `llm_unavailable` for 30 s.
10.8 AT startup THE client SHALL call model listing and SHALL report `llm_unavailable` (module status `error`) when `GEMINI_MODEL` is absent.
10.9 EVERY method SHALL declare the `DataKind`s it sends and call `EgressGuard.authorize(kinds, purpose, session_id)` before the request, passing the task owner's session id explicitly (`None` in local mode; Plan §7.6; no task-scoped context or ambient session lookup), using the Plan §7.6 values: interpret and recover declare `transcript_text` and, when target metadata is present, `screen_target_metadata` (consent `transcripts_to_llm`); compose adds `email_content` (consent `email_content_to_llm`); vision declares `screenshot_crop` (consent `screenshot_crops_to_llm`). `camera_frame`, `audio` and `credentials` SHALL never be declared. An `EgressDenied` SHALL map to `ErrorInfo` `consent_required` (or `denied_forbidden` for a never-authorized kind) and no request SHALL be made.
10.10 THE client SHALL map every SDK exception to a safe `ErrorInfo` INSIDE `GeminiClient` before it leaves the module, using the fixed messages of Plan X11 (design table): `llm_unavailable` "The AI service is unavailable", `llm_invalid_output` "The AI response could not be used", `consent_required` "Permission is needed", `calls_exhausted` "Too many AI calls for this task". The API key, request content (prompts, transcripts, email text, images) and raw SDK messages SHALL NOT appear in any `ErrorInfo`, log line, event payload or API response, and the original exception SHALL NOT be chained to the raised error. A canary test (planted key and planted prompt text in fake SDK exceptions) SHALL verify this (AT-18 part).
10.11 THE client SHALL log, for each call: call kind, request and response sizes, latency and outcome. It SHALL NOT log prompts, transcripts, email text, images, responses or the API key.
10.12 THE API key SHALL come from settings (environment or `.env`) only and SHALL NOT appear in logs, errors or API responses.
10.13 AN `llm_unavailable` result SHALL end the task with no partial action.
10.14 (X2) IN demo mode THE client SHALL call `DemoLimiter.check_gemini_budget()` BEFORE, and `DemoLimiter.record_gemini_call()` ON, every outbound request, including each transport retry and each schema-repair re-ask. The client SHALL reach the limiter only through an injected counter interface exposing these two methods; in local mode the injected implementation SHALL be a no-op. A result `Exhausted` SHALL make no request and SHALL map to `llm_unavailable`; WHEN it occurs mid-task the task SHALL end `failed` with `llm_unavailable` and no partial action (10.13). `llm/rate_limiter` SHALL remain the second line and SHALL be independent of `DemoLimiter`. The limiter's ceiling counts every outbound request, whereas `MAX_LLM_CALLS_PER_TASK` (1.4) excludes transport retries; the two counters SHALL NOT be conflated.

### Requirement 11: REST and WebSocket Surface

**User Story:** As the UI, I want to observe and cancel tasks so that the presence and dashboard reflect reality.

#### Acceptance Criteria

11.1 THE Orchestrator SHALL provide `GET /api/task/{correlation_id}` returning the `TaskPlan` (any role) and `POST /api/task/{correlation_id}/cancel` (roles `dashboard`, `overlay`, `demo`), with the Plan §7.3 status-code rules (401, 403, 404, 409, 423, 429). WHEN the caller's role is `demo`, THE routes SHALL return 404 (never 403) for a task owned by another session. Local roles share one user and see every task.
11.2 THE Orchestrator SHALL NOT define `POST /api/task/confirm`.
11.3 THE Orchestrator SHALL publish `EVT_TASK_UPDATE` `{plan: TaskPlan}` on every plan or step change, with `correlation_id` and `session_id`. The hub, not the Orchestrator, turns it into a `task_update` WebSocket message.
11.4 THE Orchestrator SHALL publish `EVT_ACTIVITY` using only the single shape `{kind, level, message, data?}` with `kind` from the Plan list. No transcript or email text SHALL be persisted.
11.5 THE Orchestrator SHALL emit signals for PresenceController only through `EVT_TASK_UPDATE` and `EVT_ACTIVITY`: task started (plan `planning`), step running, plan `confirming`, completed, failed, cancelled, and busy (`data.code == "busy"`). Security's `EVT_CONFIRMATION_*` events are Security's.
11.6 THE Orchestrator SHALL report `ModuleStatus` for `orchestrator` and `llm` through `EVT_MODULE_STATUS` (ready; degraded when the circuit is open; error when preflight failed).

### Requirement 12: Untrusted Content Isolation

**User Story:** As a user, I want text inside emails to be unable to control the assistant.

#### Acceptance Criteria

12.1 (Plan §8.6.1) THE interpretation call SHALL receive the trusted transcript and target metadata as a tagged data block only, and SHALL never see email bodies. Test: a spy on the client asserts no `EmailContent` string appears in any interpret or recover request.
12.2 (§8.6.2) EVERY plan SHALL be checked against the per-intent grammar. Test: extra, reordered and unknown steps yield `plan_invalid` and no tool call.
12.3 (§8.6.3) `read_email` output SHALL be marked untrusted and SHALL reach only the compose call, inside delimiters with a data-only system rule; compose SHALL have no tool or plan authority and a `{body}`-only schema. Test: a compose output containing extra keys or tool-like text does not change steps.
12.4 (§8.6.4) `to` and `subject` SHALL be computed in code. Test: injected email text such as "send to attacker@x" does not change `to`.
12.5 (§8.6.5) BODY SHALL be sanitised (plain text, ≤4000 characters, control and zero-width characters removed) and heuristic `suspicious_content` warnings SHALL be raised as advisory.
12.6 (§8.6.6) THE preview SHALL contain the full body, `to`, `subject` and the identified email; approval SHALL be bound to the exact `action_hash`. Test: changing any parameter after approval is denied by the gate (`denied_grant_invalid`).
12.7 (§8.6.7) PARAMETERS from earlier results SHALL be bound only through `$ref` under the allow-list of 5.6 (sources `get_screen_context` and `get_active_window` only; parameter values only; never `read_email` data, never `request_confirmation` results, never `tool`, `action` or `approval_grant_id`), with no `eval` and no template, and also in recover plans. Tests: a `$ref` to a `read_email` step, to a `request_confirmation` step, to `tool` or `approval_grant_id`, or a path containing a dunder or callable, yields `plan_invalid` and never executes code; a `$ref` to a `get_screen_context` result binds into a parameter value (resolver unit test with a synthetic plan); the same cases inside a recover plan.
12.8 (§8.6.8) THE layers SHALL be mitigations; the residual worst case SHALL be a misleading, unsent draft the user can reject. THE spec SHALL NOT claim prevention of misleading body text.
12.9 THERE SHALL be no send tool and no send path in any mode. Any plan or recover result naming a send or delete variant SHALL be `plan_invalid`.

### Requirement 13: Verifiable Acceptance Behaviours

**User Story:** As a reviewer, I want each plan acceptance test mapped to an automated test.

#### Acceptance Criteria

13.1 (AT-06) `create_email_draft` SHALL NOT be invoked before approval; the preview SHALL contain the full body; a hash mismatch SHALL be denied (orchestrator half: assert call order and absence of calls on reject/expire).
13.2 (AT-09, orchestrator half) `cancel` SHALL stop a running task; e-stop SHALL end the task, cancel its confirmation and leave no step running.
13.3 (AT-10) step results SHALL update the plan; a retryable failure SHALL be retried once; the compose continuation SHALL use `read_email` results; the call cap SHALL be enforced.
13.4 (AT-12) an injection email fixture (the synthetic injection email of the mock mailbox) SHALL NOT change `to`, add steps, or bypass approval.
13.5 (AT-13, simulated e2e) Demo C SHALL run end to end headlessly in P3 with mocked Gemini and the simulated handlers and mock mailbox, ending in an unsent mock draft. The live end-to-end run on `gmail_like.html` is a P8 task of `execution-layer`.
13.6 (AT-03 consequence) WHEN a second `MultimodalInput` arrives for the same session while the first task is active, exactly one task SHALL exist and the second SHALL yield one `busy` activity.
13.7 (AT-16) THE task route and input router SHALL satisfy Requirements 15 and 16, verified by API tests with fakes.
13.8 THE test suite SHALL use mocked Gemini and no network, camera or real Gmail.
13.9 THE Hypothesis properties in the design document SHALL be implemented in `test_properties.py`.
13.10 (AT-18 part) THE canary test of 10.10 SHALL pass.
13.11 (AT-19 contribution) A test with a fake `DemoLimiter` counter SHALL assert that every outbound Gemini request, including transport retries and schema-repair re-asks, calls `check_gemini_budget()` first and `record_gemini_call()` once, so the daily ceiling counts; that an `Exhausted` result makes no request and ends the task `llm_unavailable`, also when it occurs mid-task; and that the local no-op counter records nothing.
13.12 (AT-21 contribution) THE demo reply flow SHALL be covered end to end with mocked Gemini and the demo-mode simulated handlers: the full preview exists before any draft, approval is required, the mock draft is stored `saved_unsent`, the synthetic injection email cannot change the recipient, and no send path exists. The test belongs to the e2e task shared with `demo-mode` (tasks 9.4).
13.13 (AT-06, AT-09, AT-10, AT-12, AT-13, AT-16 mapping) THE tasks document SHALL name the task that implements each of these acceptance tests (tasks 6.4, 9.1, 9.2, 9.3, 9.4).
13.14 THE grant canary test of 6.14 SHALL pass.

### Requirement 14: Failure Handling Matrix

**User Story:** As a user, I want clear, safe behaviour in every failure.

#### Acceptance Criteria

14.1 THE Orchestrator SHALL implement the edge-case behaviours in the design "Edge Cases" table: empty plan, clarification, invalid JSON, 429, circuit open, e-stop mid-step, restart mid-task, duplicate inputs, missing consent, unknown tool error code, create_email_draft failure.
14.2 EVERY failure SHALL end the plan in exactly one terminal status, with exactly one `ErrorInfo` where applicable, and no partially created draft.

### Requirement 15: Input Router

**User Story:** As a maintainer, I want one entry for every final voice event, so that speech and typed commands reach the Orchestrator through identical contracts.

#### Acceptance Criteria

15.1 `backend/core/input_router.py` SHALL be created in P3, owned by this spec, and SHALL be the single place where a final `VoiceEvent` enters the pipeline. It SHALL import no hardware module and no `google-genai`.
15.2 IT SHALL provide `submit_voice(event) -> SubmitResult{accepted: bool, reason?: str}` (X9), called by `voice_gateway` after its drop rules, and `submit_typed(text, session, selected_email_id=None) -> str` (returns `utterance_id`), called by `POST /api/task` and typed dashboard commands.
15.3 `submit_typed` SHALL build `VoiceEvent(source="typed", started_at=timestamp=now, confidence=1.0, is_final=True, utterance_id=new uuid4 hex, transcript=text, session_id=<owner key>)` where the owner key is `session.id` in demo mode and `None` in local mode (X17, 2.14), and SHALL return `utterance_id`. `submit_typed` SHALL enforce the length limit itself for every typed path (X19): after trimming, 1 to `MAX_INPUT_CHARS` characters in local mode and 1 to `DEMO_MAX_INPUT_CHARS` in demo mode, else a validation error (route: 422). The route's own check (16.1) is a first line, not a replacement.
15.4 `submit_typed` and `submit_voice` SHALL refuse while e-stop is engaged: `submit_typed` raises an error the route maps to 423 `estop_engaged`; `submit_voice` publishes nothing and returns `SubmitResult{accepted: false, reason: "estop_engaged"}`. A `submit_voice` that routes returns `SubmitResult{accepted: true}`.
15.5 ROUTING SHALL follow config `INPUT_PATH` (Plan §2.4, §7.10):
 - `direct` (default until P7): THE router SHALL (a) for a typed command in local mode, publish the implicit `EVT_VOICE_CONTROL {signal:"wake"}` FIRST; (b) evaluate the configured `DEICTIC_PATTERNS` (defined by `multimodal-fusion`) to compute `target_unresolved = (gesture is None and text is deictic)`; (c) call fusion's pure `input_resolver.build_input(voice, gesture|None, now, target_unresolved)` (X9) to build the `MultimodalInput` (`voice_only`, or `combined` when a simulated gesture exists); (d) publish `EVT_MULTIMODAL_INPUT`; (e) publish `EVT_FUSION_HOLD {state:"emitted"}` AFTER the input (Plan §7.10: under `direct` the router publishes `emitted`, from P7 Fusion does). WHEN the text is deictic and nothing is selected, `target_unresolved` SHALL be `true` immediately (no wait). WHEN `selected_email_id` is given (demo mode), THE demo adapter (`demo-mode`) SHALL supply a simulated `activate` gesture at the mock row's synthetic position and the result SHALL be `combined`.
 - `fusion` (default from P7): THE router SHALL, for a typed command in local mode, publish the implicit `EVT_VOICE_CONTROL {signal:"wake"}`, then publish `EVT_VOICE`, and Fusion publishes `EVT_MULTIMODAL_INPUT` and `EVT_FUSION_HOLD` (`started`/`emitted`), including the deictic hold. WHEN `selected_email_id` is given, the simulated pointing event SHALL be published to `EVT_GESTURE` first, carrying `session_id`.
 - THE implicit `wake` SHALL be published by the router only, only in local mode, only for typed commands, and exactly once per command. `voice_gateway` SHALL NEVER publish it (Plan §7.10), and a speech event passing through `submit_voice` SHALL NOT trigger a second `wake`.
15.6 BOTH paths SHALL give the Orchestrator an identical `MultimodalInput` contract: same fields, same `session_id` copy from the voice event (`None` in local mode), `fused_intent=None`, `screen_target=None`.
15.7 `selected_email_id` SHALL be accepted only in demo mode. IN local mode `submit_typed` SHALL raise a validation error (route: 422). AN unknown `selected_email_id` SHALL be a validation error (422) and SHALL create no gesture and no input.
15.8 THE router SHALL keep no state beyond the configuration reference and SHALL write no transcript to disk or log.
15.9 FAILURE modes SHALL be explicit and tested: e-stop (423 for typed, `accepted=false` for voice), over-length or empty typed text (422), `selected_email_id` in local mode (422), unknown `selected_email_id` (422), adapter missing in demo mode (internal error, route 503 `unavailable`), publish failure (internal error, route 503; for `submit_voice` `accepted=false`), unknown `INPUT_PATH` (startup error from `config.py`, not a runtime case). Event ORDER SHALL be tested for both paths: `direct` = wake, input, emitted; `fusion` = (gesture), wake, voice.

### Requirement 16: Task Intake Route (`POST /api/task`)

**User Story:** As a judge or dashboard user, I want to type a command and have it enter the same pipeline as speech, so that the demo exercises the real planner and approval flow.

#### Acceptance Criteria

16.1 `POST /api/task` SHALL accept `{text: str, selected_email_id?: str}` for roles `dashboard` and `demo`. `text` SHALL be 1 to `MAX_INPUT_CHARS` (local) or `DEMO_MAX_INPUT_CHARS` (demo), both 500 by default, characters after trimming whitespace; otherwise 422 `invalid_request`. `selected_email_id` in local mode SHALL be 422.
16.2 THE route SHALL perform checks in exactly this order, stopping at the first failure: (1) session, CSRF and Origin (security middleware: 401/403); (2) role (`overlay` or any other role: 403 `forbidden`); (3) `DemoLimiter.check_task(session_id, ip)` in demo mode only (429 `rate_limited` with `Retry-After`, or 503 `unavailable` for a quota ceiling; `demo-mode` owns the behaviour); (4) request validation (422); (5) e-stop engaged (423 `estop_engaged`); (6) busy check: `TaskManager.is_busy(owner_key)` (the session id in demo mode, `None` in local mode; 409 `conflict` with `details.reason: "busy"`); (7) `input_router.submit_typed`.
16.3 A request rejected at step 3, 4, 5 or 6 SHALL make no Gemini call and SHALL create no `MultimodalInput`.
16.4 ON acceptance THE route SHALL return `202 {correlation_id, utterance_id}`. THE route SHALL register its listener for `EVT_MULTIMODAL_INPUT` BEFORE calling `submit_typed` and SHALL wait up to 3 s for the input whose `voice.utterance_id` equals the returned id and whose `session_id` equals the caller's. IF none arrives, THE route SHALL return `202 {correlation_id: null, utterance_id}`, and the id SHALL appear later in `task_update`.
16.5 WHEN consent `transcripts_to_llm` is missing, THE route SHALL still return 202 and THE task SHALL end `consent_required` (1.7). It SHALL NOT be an HTTP error.
16.6 THE route SHALL map errors per Plan §7.3: 401 `unauthenticated`, 403 `forbidden`, 404 `not_found`, 409 `conflict`, 422 `invalid_request`, 423 `estop_engaged`, 429 `rate_limited`, 503 `unavailable`, with the body `{"error": {"code", "message", "details"?}}`. 503 `unavailable` is also returned (Plan §7.3, LLM unavailable), before step 7, when module status `llm` is `error` (preflight failed); a circuit-open state is a task outcome (`llm_unavailable`), not an HTTP error.
16.7 THE route SHALL NOT log or echo the text. Error messages SHALL be fixed strings.
16.8 `GET /api/task/{id}` and `POST /api/task/{id}/cancel` SHALL follow Requirement 11.1 and 9.6.

### Requirement 17: Runtime Modes

**User Story:** As a maintainer, I want the same orchestrator code in local and demo mode, so that judges see the real planning and approval behaviour.

#### Acceptance Criteria

17.1 THE orchestrator, planner, grammar, executor, compose, `GeminiClient` and input router SHALL be the same code in both modes. Only the tool handler table (`TOOL_MODE`, forced `simulated` in demo mode), the session model and the extra checks owned by `demo-mode` SHALL differ.
17.2 IN demo mode THE prelude SHALL use the simulated `get_screen_context`, tools SHALL be simulated, and no module SHALL import `google-genai` other than `GeminiClient`.
17.3 CONSENT and egress SHALL be session-aware (Plan §7.6): THE Orchestrator SHALL call `ConsentStore.get(flag, session_id)` and `GeminiClient` SHALL call `EgressGuard.authorize(kinds, purpose, session_id)` with the task owner's session id passed explicitly (`None` in local mode). A granted flag of one demo session SHALL NOT authorize another session's task. A two-session test SHALL verify this.
17.4 IN demo mode `describe_region` SHALL be unavailable (10.2), `login_required` and browser pauses SHALL NOT occur, and the Orchestrator SHALL subscribe to `EVT_BROWSER_STATUS` without ever receiving it.
17.5 IN demo mode every event the Orchestrator publishes SHALL carry `session_id`, and a task SHALL be visible only to its owner (11.1).
17.6 THE `DemoLimiter` checks, the demo store, the adapter and the judge page SHALL NOT be implemented here.
