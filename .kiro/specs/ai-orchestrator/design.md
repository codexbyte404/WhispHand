# Design Document

## Overview

The orchestrator converts one `MultimodalInput` into one executed `TaskPlan`. Authority is `docs/architecture-plan.md` v2.1 (the "Plan"). This document references Plan models, topics and error codes and does not redefine them.

Phase P3, Sun 15 - Tue 17 Nov 2026. Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST.

Files owned: `backend/orchestrator/{state,planner,grammar,executor,compose,agents,prompts}.py`, `backend/llm/{gemini_client,rate_limiter}.py`, `backend/core/input_router.py`, and the task routes (`GET /api/task/{id}`, `POST /api/task`, `POST /api/task/{id}/cancel`, mounted by the orchestrator router).

Design decisions:
- One pipeline, one interpretation call. Extra calls are only `compose` (reply text) and `recover`; cap 3.
- Plans are data validated by a fixed per-intent grammar. The LLM chooses an intent and parameters, never the tool sequence outside the grammar.
- Security keeps all confirmation state. The Executor holds only an in-memory per-task `for_step -> grant_id` map. A grant never reaches a `TaskPlan`, `TaskStep`, event, log or response (Plan §7.6 rule 6).
- Code, not the LLM, derives `to`, `subject`, `reply_to_thread_id` and `email_ref`. The planner and the LLM never set `approval_grant_id`; only the Executor injects it, into one `ToolInvocation`.
- `GeminiClient` is the sole `google-genai` importer and maps SDK errors to safe `ErrorInfo` inside itself. No provider abstraction.
- One input router for all final voice events; typed and spoken inputs reach the Orchestrator through the same `MultimodalInput` contract in both `INPUT_PATH` values.
- The same code runs in `local` and `demo` mode.

## Modes

| | `local` | `demo` |
|---|---|---|
| Orchestrator, planner, grammar, executor, compose, GeminiClient, router | same code | same code |
| Tool handlers | `TOOL_MODE` simulated until P8, then live | simulated, forced |
| Prelude `get_screen_context` | live DOM tier (P8) | simulated handler (mock inbox row -> `ScreenTarget`) |
| Owner key / active-task partition | `None` (one user, X3, X17) | the `session_id` |
| Consent flags and egress | `ConsentStore.get(flag, None)`, `EgressGuard.authorize(..., None)` | same calls with the owner's `session_id` |
| `describe_region` | available with `screenshot_crops_to_llm` | unavailable |
| Extra checks (limits, quotas, isolation, TTL) | none | `demo-mode` spec (`DemoLimiter`, store, adapter) |
| Login pause | possible (P8) | never occurs |
| Gemini request limiter hook | no-op counter | `DemoLimiter.check_gemini_budget()` before and `record_gemini_call()` on every outbound request |
| Events | `session_id=None` (X17), hub broadcasts to all sockets | `session_id` mandatory, hub drops events without it |

## Architecture

```mermaid
flowchart LR
    API[POST /api/task] --> RT[input_router.submit_typed]
    VG[voice_gateway] --> RT2[input_router.submit_voice]
    RT --> IP{INPUT_PATH}
    RT2 --> IP
    IP -->|direct: wake, input, emitted| BI[fusion input_resolver.build_input]
    BI --> MI[EVT_MULTIMODAL_INPUT]
    IP -->|fusion: wake, EVT_VOICE| EV[EVT_VOICE and EVT_GESTURE] --> F[Fusion] --> MI
    MI --> TM[TaskManager]
    TM --> PRE[Prelude]
    PRE -->|get_screen_context| MCP[McpServer.call_tool]
    PRE --> INT[Interpret via GeminiClient]
    INT --> GR[grammar.py]
    GR --> EX[Executor]
    EX --> SG[SafetyGate.preflight]
    EX --> CR[ConfirmationRegistry]
    EX --> MCP
    EX --> CMP[Compose via GeminiClient]
    CMP --> GR
    EX --> BUS[EVT_TASK_UPDATE, EVT_ACTIVITY] --> HUB[ws_hub]
    GC[GeminiClient] --> EG[EgressGuard.authorize]
    GC --> RL[Rate limiter, breaker]
    GC --> G[(Gemini API)]
```

### Task status machine (`TaskPlan.status`)

```mermaid
stateDiagram-v2
    [*] --> planning
    planning --> executing: plan valid
    planning --> completed: unknown / clarification
    planning --> failed: consent, prelude error, llm error, plan_invalid
    planning --> cancelled
    executing --> confirming: step awaiting_confirmation
    confirming --> executing: approved
    confirming --> failed: rejected / expired
    confirming --> cancelled
    executing --> executing: compose / recover (revision+1)
    executing --> completed: all steps done
    executing --> failed
    executing --> cancelled
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

### Step status machine (`TaskStep.status`)

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> running
    pending --> cancelled
    running --> awaiting_confirmation
    awaiting_confirmation --> running: approved
    awaiting_confirmation --> denied: Deny / rejected / expired
    awaiting_confirmation --> cancelled
    running --> done
    running --> failed
    running --> denied: gate deny
    running --> cancelled
    failed --> running: single retry
    done --> [*]
    failed --> [*]
    denied --> [*]
    cancelled --> [*]
```

A `request_confirmation` step is itself `running` while Security waits for the user; the target `create_email_draft` step stays `pending`. `awaiting_confirmation` is used on the step that is waiting (the explicit `request_confirmation` step, or an implicit confirmation if no explicit step exists, which the grammar never produces for drafts). `failed -> running` is never taken for `create_email_draft`.

### Handling table (input mode)

| mode | `screen_target_request` | `target_unresolved` | Prelude | Interpretation | Outcome |
|---|---|---|---|---|---|
| `voice_only` | absent | false | skip | runs | intent proceeds. `reply_email` has no `email_ref` -> clarification, no tool. |
| `voice_only` | absent | true | skip | runs | deictic intent (`reply_email`) -> clarification "point at an email", **no tool run**. Non-deictic intent (`compose_email`, `open_app`, `search_browser`) proceeds. |
| `combined` | present | false | `get_screen_context` | runs with target metadata | `reply_email` needs `target_kind in {email_row, open_thread}` and `email_ref` else clarification. Other intents ignore the target. |
| `combined` | prelude error | any | failed | not run | user clarification (Requirement 3.4). |
| gesture-only | n/a | n/a | n/a | n/a | never arrives. |

## Components and Interfaces

### InputRouter (`backend/core/input_router.py`)

```
class InputRouter:
  submit_voice(event: VoiceEvent) -> SubmitResult{accepted: bool, reason?: str}   # speech; called by voice_gateway after its drop rules (X9)
  submit_typed(text: str, session: Session, selected_email_id: str|None = None) -> str   # returns utterance_id
```
Dependencies (injected, no hardware import): `config.INPUT_PATH`, `config.WHISPHAND_MODE`, `config.MAX_INPUT_CHARS` / `DEMO_MAX_INPUT_CHARS`, `config.DEICTIC_PATTERNS`, event bus, `EmergencyStop.engaged`, `input_resolver.build_input(voice, gesture|None, now, target_unresolved)` (pure, `multimodal-fusion`, X9), demo adapter (`demo-mode`, demo mode only).

Pseudocode:
```
owner_key(session) = session.id if mode == demo else None                       # X17

submit_typed(text, session, selected_email_id):
  text = text.strip()
  if not 1 <= len(text) <= (DEMO_MAX_INPUT_CHARS if demo else MAX_INPUT_CHARS):  raise InvalidRequest   # X19, route: 422
  if estop.engaged:                         raise EstopEngaged                  # route: 423
  if selected_email_id and mode == local:   raise InvalidRequest                # route: 422
  now = clock()
  ev = VoiceEvent(utterance_id=uuid4().hex, transcript=text, confidence=1.0, is_final=True,
                  started_at=now, timestamp=now, source="typed", session_id=owner_key(session))
  gesture = None
  if selected_email_id:
      gesture = adapter.simulated_activate(session.id, selected_email_id)       # raises InvalidRequest if unknown id (gap G8)
  route(ev, gesture, typed=True)
  return ev.utterance_id

submit_voice(ev):
  if estop.engaged: return SubmitResult(accepted=False, reason="estop_engaged") # nothing published
  route(ev, None, typed=False)
  return SubmitResult(accepted=True)

route(ev, gesture, typed):
  implicit_wake = typed and mode == local          # the only publisher of the implicit wake (voice_gateway never publishes it)
  if INPUT_PATH == "direct":
      if implicit_wake: publish(EVT_VOICE_CONTROL, {signal: "wake"})                     # BEFORE the input
      unresolved = gesture is None and matches(DEICTIC_PATTERNS, ev.transcript)
      inp = build_input(ev, gesture, now, unresolved)       # voice_only | combined; deictic + no gesture -> target_unresolved=true at once
      publish(EVT_MULTIMODAL_INPUT, inp)
      publish(EVT_FUSION_HOLD, {state: "emitted"})                                       # AFTER the input (Fusion does this from P7)
  else:                                      # "fusion"
      if gesture: publish(EVT_GESTURE, gesture)            # carries session_id, before the voice event
      if implicit_wake: publish(EVT_VOICE_CONTROL, {signal: "wake"})
      publish(EVT_VOICE, ev)                                # Fusion decides, including the 2000 ms deictic hold, and publishes EVT_MULTIMODAL_INPUT then EVT_FUSION_HOLD
```
Event order: `direct` = wake (typed, local), `EVT_MULTIMODAL_INPUT`, `EVT_FUSION_HOLD emitted`; `fusion` = (`EVT_GESTURE`), wake (typed, local), `EVT_VOICE`. Failure modes: e-stop (423 / `accepted=false`); empty or over-length text (422); `selected_email_id` in local mode (422); unknown id (422); adapter absent in demo (503 internal); bus publish error (503 for typed, `accepted=false` for voice; nothing half-published except an already-published gesture or wake, which Fusion and Presence expire silently). Typed text is never logged. Contract parity: both branches produce a `MultimodalInput` with `correlation_id` (uuid4 hex), `session_id` copied from `ev.session_id` (`None` in local mode), `mode` in `{combined, voice_only}`, `fused_intent=None`, `screen_target=None`; a parity test runs the same inputs through both paths.

### Task intake and task routes (`backend/orchestrator/router.py`)

`POST /api/task`, `GET /api/task/{correlation_id}`, `POST /api/task/{correlation_id}/cancel`. `POST /api/task/confirm` stays with Security.

```
POST /api/task   body {text: str, selected_email_id?: str}      roles: dashboard, demo
  1. session, CSRF, Origin                       (security middleware)        401 / 403
  2. role in {dashboard, demo}                                                403 forbidden
  3. demo only: DemoLimiter.check_task(session_id, ip)                        429 rate_limited (Retry-After) | 503 unavailable
  4. validate: text = text.strip(); 1 <= len <= MAX_INPUT_CHARS (DEMO_MAX_INPUT_CHARS in demo); selected_email_id only in demo   422 invalid_request
  5. estop.engaged                                                            423 estop_engaged
  6. TaskManager.is_busy(owner_key)   # session id in demo, None in local     409 conflict {details.reason:"busy"}
  6b. llm module status == error (Plan §7.3: LLM unavailable)                 503 unavailable
  7. sub = bus.listen(EVT_MULTIMODAL_INPUT)       # registered BEFORE submit
     utterance_id = router.submit_typed(text, session, selected_email_id)
     inp = await sub.match(lambda i: i.voice.utterance_id == utterance_id and i.session_id == owner_key(session), timeout=3.0)
     -> 202 {correlation_id: inp.correlation_id if inp else null, utterance_id}
```
Notes: limiter-before-validation is as the Plan orders it (a rejected request still spends demo quota). `consent transcripts_to_llm` is not checked in the route: the task ends `consent_required` (Requirement 1.7). A race where the busy check passes and the TaskManager then drops the input yields the `busy` activity and, after 3 s, `correlation_id: null`. To let the route see a dropped utterance sooner, the TaskManager keeps the last dropped `utterance_id`s per owner key in memory for 5 s (internal detail, not wire-visible); if the route's utterance is among them it returns 409 busy. `GET` and `cancel`: demo role sees only own tasks (404 otherwise); local roles see all; cancel on finished -> 409 `not_pending`; unknown -> 404; cancel is idempotent otherwise and returns `{correlation_id, status}`.

### TaskManager (`state.py`)
The TaskManager IMPLEMENTS the `TaskOwners` protocol of `core/types.py` (P1, X1). It has no `bind_task` and no registrar.
```
start(inp: MultimodalInput) -> TaskHandle | Dropped     # Dropped publishes activity busy
cancel(task_id) -> None                                 # idempotent
is_busy(owner_key) -> bool
register(task_id, session_id) -> None                   # TaskOwners; called by start() for every task, before the first publish
owner_of(task_id) -> session_id | None                  # TaskOwners; for Security route guards, the ConfirmationRegistry and the hub
forget(task_id) -> None                                 # TaskOwners; on purge or TTL removal
token_for(task_id) -> CancellationToken                 # the McpServer token_provider (X10)
get(task_id) -> TaskPlan | None
on_cancel_event(payload)                                # EVT_TASK_CANCEL
on_estop_event(payload)                                 # EVT_ESTOP
on_browser_status(status)                               # EVT_BROWSER_STATUS: remembers latest BrowserStatus
```
Subscriptions: `EVT_MULTIMODAL_INPUT`, `EVT_TASK_CANCEL`, `EVT_ESTOP`, `EVT_BROWSER_STATUS`. Publications: `EVT_TASK_UPDATE`, `EVT_ACTIVITY`, `EVT_MODULE_STATUS`. Holds one active `TaskHandle {plan, owner, token, grants: dict[int,str] (memory only), budget: CallBudget, retries}` per owner key (X3: the session id in demo mode, `None` in local mode).

```
owner_key(inp) = inp.session_id if mode == demo else None          # X17: local stamps and compares None

start(inp):
  key = owner_key(inp)
  if active[key] or inp.correlation_id seen:
       publish(EVT_ACTIVITY, {kind:"system", level:"info", message:"busy", data:{code:"busy"}},
               correlation_id=inp.correlation_id, session_id=key); remember dropped utterance_id; return Dropped
  plan = TaskPlan(task_id=inp.correlation_id, status="planning", revision=0, ...)
  handle = Handle(plan, owner=key, token=CancellationToken())
  register(plan.task_id, key)                                       # TaskOwners
  if mode == demo: DemoStore.register_task(key, plan.task_id)       # through the TaskOwners protocol/hook (demo-mode spec)
  publish EVT_TASK_UPDATE; run pipeline as an asyncio task

on_cancel_event({task_id, all, reason, session_id}):
  if all:               cancel every active task (reason)
  elif task_id:         cancel that task
  else:                 cancel the single active task whose owner == owner_key(session_id)    # local: session_id None = the one task
on_estop_event({engaged:true}): cancel every active task, reason "estop"
```
Every publish adds `session_id=handle.owner` (None in local mode) and `correlation_id=task_id`. `CancellationToken` and `ErrorInfo` come from `core/types.py` (P1). `CallBudget` (internal) counts model requests (Requirement 1.4).

### Pipeline (`planner.py`, `agents.py`)
```
run(handle, inp):
  require ConsentStore.get("transcripts_to_llm", handle.owner)   -> consent_required    # owner session id explicit, None in local
  if inp.screen_target_request: prelude(...)               -> failed with clarification on 4 codes
  result = gemini.interpret(prompt, handle.owner, handle.token, handle.budget)     # call 1 (owner = session_id for EgressGuard)
  inp.fused_intent = result.intent
  apply handling table; grammar.validate(result); materialise steps; set read_email.email_ref from inp.screen_target
  executor.run(handle)
```
`agents.py` holds `InterpretAgent`, `ComposeAgent`, `RecoverAgent` as thin functions that build prompts (`prompts.py`) and call `GeminiClient`; they hold no tools. `prompts.py` contains the system rules and the delimiter templates only.

### Grammar (`grammar.py`)
```
GRAMMAR = {
  "compose_email":   [opt("open_application", name="gmail"), "request_confirmation", "create_email_draft"],
  "reply_email":     ["read_email"]  # then compose inserts: "request_confirmation", "create_email_draft"
  "open_app":        ["open_application"],
  "search_browser":  ["search_browser"],
  "unknown":         [],
}
validate(intent, steps, phase) -> ok | PlanInvalid(reason)
  # phase "interpret": reply_email accepts only [read_email(replan_after=true)]
  # phase "full": reply_email accepts [read_email, request_confirmation, create_email_draft]
  # request_confirmation.for_step must == index of the following create_email_draft
  # forbidden regardless of intent: get_screen_context, get_active_window, unknown tools, send/delete names
```
`resolve_ref(path, plan, target_param)` is a restricted resolver (Plan §8.6 item 7): parse `steps[i].result.data.<segments>` with a regex `^steps\[(\d+)\]\.result\.data(\.[A-Za-z_][A-Za-z0-9_]*|\[\d+\])*$`; require `i < current_step` and step `done`; **require `plan.steps[i].tool in {get_screen_context, get_active_window}`** (`read_email` and `request_confirmation` are never bindable); **require `target_param` to be a parameter value** (never `tool`, `action`, `approval_grant_id` or a grant key); walk dict keys and list indices only; reject segments beginning with `_`; return a copy of the value. No `eval`, no `getattr`. Any violation is `plan_invalid`. The same function validates interpretation, compose and recover plans. Because the grammar never admits the two allowed source tools as planned steps (5.3), every `$ref` in a validated plan is currently `plan_invalid`; the allow-list is still enforced and unit-tested with a synthetic plan so a grammar change cannot open a path.

### Executor (`executor.py`)
```
run(handle):
  for i in range(...):                      # plan.steps can grow by compose/recover
    if token.cancelled: return cancel(handle)
    step = plan.steps[i]; params = bind($ref)            # step.parameters never hold a grant (5.4)
    inv = ToolInvocation(task_id, i, tool, dict(params), grant_id=None)
    if step.tool == "create_email_draft":
        g = handle.grants.pop(i, None)                   # single use, removed from memory when consumed
        if g: inv.parameters = {**params, "approval_grant_id": g}; inv.grant_id = g   # ONLY this invocation; absent -> denied by the gate
    if step.tool == "request_confirmation":
        n = params.for_step; target = plan.steps[n]            # always the next create_email_draft step
        inv.for_step_tool = target.tool
        inv.for_step_parameters = bound parameters of step n (to, subject, body, reply_to_thread_id only)
        inv.for_step_context = build_context(read_email result)    # display-only, None for compose_email; never inside for_step_parameters
    d = SafetyGate.preflight(inv)
    Deny   -> step denied -> fail
    NeedApproval and i not in grants and tool != "request_confirmation":
       pc = ConfirmationRegistry.request(task_id, i, tool, params, build_context(...)); await_outcome(pc.confirmation_id)
       approved -> handle.grants[i] = outcome.grant_id (memory only) ; else end task
    res = await McpServer.call_tool(inv)    # one argument (X10); the token comes from the server's token_provider(task_id)
    if step.tool == "request_confirmation":
        gid = res.data.pop("grant_id", None)             # strip BEFORE the result is stored, published or logged
        if gid and res.data.get("outcome") == "approved": handle.grants[params.for_step] = gid
    handle_result(res)                      # stores the already-stripped StepResult; recovery table, compose trigger, task_update
```
Grant hygiene (Requirement 6.13): the only places a grant id exists are `handle.grants` (memory, discarded at the terminal status), the local variable `gid`, and the single `ToolInvocation` of the step that uses it. `handle_result` receives a `ToolResult` whose `data` has already lost `grant_id`; the raw result object is never passed to the bus, the logger or the plan. `StepResult.data` for `request_confirmation` is therefore `{confirmation_id, outcome}`. `TaskPlan`, `TaskStep.parameters`, `EVT_TASK_UPDATE`, `GET /api/task/{id}`, `EVT_ACTIVITY` and logs never contain a grant.

`build_context` returns `{identified_email: {sender, subject}, in_reply_to: {sender, subject}}` from the `read_email` result (`from_name or from_address`, `subject`), or `None` for `compose_email`. Plain text only. It is carried in `ToolInvocation.for_step_context` (Plan §7.2), forwarded by the `request_confirmation` handler (execution layer) to `ConfirmationRegistry.request(..., context)`, and is display data that is never part of `action_hash`.

Explicit `request_confirmation` step: executed through `call_tool`; on `outcome=="approved"` the grant is moved from the result into `handle.grants[for_step]` (above); otherwise the task ends per Requirement 6.9.

Retry policy: `retries[i]` max 1 for any cause; `create_email_draft` never retried (its grant is consumed). Login pause:
```
on login_required (retries[i] == 0):
   step stays running; activity "sign in to the WhispHand Chrome window"
   ok = await wait_browser_ready(token, timeout_s=120)   # EVT_BROWSER_STATUS state == "ready"; returns False on cancel
   if cancelled: cancel(handle)
   elif not ok:  fail login_required
   else:         retries[i] = 1; re-run step once
```

### Compose (`compose.py`)
```
derive_to(content) -> str | None           # latest message with sender != user_address; None if none or user_address missing
derive_subject(subject) -> str             # strip leading (re:\s*)+ case-insensitive, then "Re: "+rest
sanitise_body(text) -> (body, warnings)    # strip control (except \n\t), zero-width (U+200B-U+200D, U+2060, U+FEFF), truncate/limit 4000
suspicious(content, body) -> list[str]
build_steps(content, body) -> [request_confirmation(for_step=N), create_email_draft(...)]
```
The heuristics list is decided at implementation and stays advisory. `to=None` -> `missing_information` (unknown `user_address` included). For `compose_email` (Demo B) `to` may be empty and no compose call happens.

### GeminiClient (`gemini_client.py`, `rate_limiter.py`)
```
class GeminiClient:
  async preflight() -> None                                         # models.list contains GEMINI_MODEL else llm_unavailable; module status "error"
  async interpret(ctx, session_id, token, budget) -> InterpretationResult   # kinds {transcript_text [+ screen_target_metadata]}
  async compose_reply(ctx, session_id, token, budget) -> ComposeOutput      # ComposeOutput = {body: str}; kinds {transcript_text, email_content}
  async recover(ctx, session_id, token, budget) -> InterpretationResult     # kinds {transcript_text [+ screen_target_metadata]}; no email content
  async describe_region(crop, purpose) -> VisionResult             # kinds {screenshot_crop}; crop <= 400x400; unavailable in demo mode; ALWAYS one counted call (gap G7: task budget and session reach it)
```
`session_id` is the task owner's id (`None` in local mode) and is passed to `EgressGuard.authorize` explicitly. `VisionResult{description: str, role: str|None, text: str|None (<=200 chars), confidence: float}` (Plan §3.5) is defined in `backend/llm/models.py` (X11; data-only since P1). The limiter interface is injected: `GeminiLimiterHook{check_gemini_budget() -> Allowed|Exhausted, record_gemini_call() -> None}`; `DemoLimiter` in demo mode, a no-op in local mode.

Request pipeline for one logical call:
```
EgressGuard.authorize(kinds, purpose, session_id)  -> EgressDenied => ErrorInfo consent_required (or denied_forbidden)
circuit open?                                -> llm_unavailable (no request)
loop attempt in 0..GEMINI_MAX_RETRIES:
   if attempt == 0: budget.consume() or calls_exhausted     # only on the FIRST attempt of a request: transport retries do not count (also describe_region)
   hook.check_gemini_budget() -> Exhausted => llm_unavailable, no request, task ends (X2; mid-task too)
   RateLimiter.acquire(token)                # waits when empty, aborts on cancel
   hook.record_gemini_call()                 # on EVERY outbound request, including each transport retry and each schema-repair re-ask
   request with per-kind timeout; on timeout/429/5xx: backoff 1 s, 2 s + jitter (honour server delay); on other 4xx / safety block: stop
parse JSON -> Pydantic validate
invalid -> schema-repair re-ask (budget.consume() again; counts; goes through check/record again) -> still invalid -> llm_invalid_output
```
Two counters, never conflated: `CallBudget` (MAX_LLM_CALLS_PER_TASK, excludes transport retries) and the limiter's daily ceiling (`record_gemini_call`, includes every outbound request). Call-counting rule (Plan §6, X11): every request that reaches the model counts toward the task cap, including a schema-repair re-ask and every `describe_region`; transport retries do not.

Circuit: counts consecutive failures after retries; at 3 opens for 30 s (`llm` module status `degraded`).

SDK error mapping (all inside `GeminiClient`; raised with `from None`; messages exactly as Plan X11):

| SDK condition | `ErrorInfo.code` | `message` (fixed, X11) | `retryable` |
|---|---|---|---|
| timeout, 429, 5xx after retries; connection error; circuit open | `llm_unavailable` | "The AI service is unavailable" | true |
| 401/403 (key rejected), other 4xx, model missing | `llm_unavailable` | "The AI service is unavailable" | false |
| `DemoLimiter` budget exhausted (also mid-task) | `llm_unavailable` | "The AI service is unavailable" | false |
| safety block | `llm_invalid_output` | "The AI response could not be used" | false |
| invalid JSON / schema after repair | `llm_invalid_output` | "The AI response could not be used" | false |
| `EgressDenied` (consent missing) | `consent_required` | "Permission is needed" | false |
| `EgressDenied` (never-authorized kind) | `denied_forbidden` | message owned by Security's `EgressDenied` | false |
| budget exceeded | `calls_exhausted` | "Too many AI calls for this task" | false |

No exception text, request fragment, URL or key ever enters `ErrorInfo`, logs or events. Log fields: call kind, request size, response size, latency, outcome code.

`RateLimiter`: token bucket, capacity and refill from `GEMINI_MAX_RPM`; `acquire(token)` awaits and aborts on cancellation (injectable clock for tests).

### Events published (summary)
`EVT_TASK_UPDATE {plan}` on every plan or step change; `EVT_ACTIVITY {kind, level, message, data?}` for clarification, busy (`data.code="busy"`), login pause, progress; `EVT_MODULE_STATUS` for `orchestrator` and `llm`. Each carries `correlation_id` and `session_id`. The orchestrator sends no WebSocket message. Presence derives `plan_started`, `plan_executing`, `task_completed`, `task_failed`, `task_cancelled` from `EVT_TASK_UPDATE` and `busy` from `EVT_ACTIVITY`.

### Reply sequence

```mermaid
sequenceDiagram
    participant U as User / Judge
    participant R as POST /api/task + InputRouter
    participant F as Fusion or build_input
    participant O as Orchestrator
    participant M as McpServer.call_tool
    participant G as GeminiClient
    participant S as Security
    U->>R: text (+ selected_email_id in demo)
    R->>F: VoiceEvent(typed) (+ simulated activate)
    F->>O: MultimodalInput(combined) on EVT_MULTIMODAL_INPUT
    R-->>U: 202 {correlation_id, utterance_id}
    O->>M: get_screen_context (prelude)
    M-->>O: ScreenTarget(email_row, email_ref)
    O->>G: interpret (call 1, transcript + target metadata)
    G-->>O: intent=reply_email, steps=[read_email]
    O->>M: read_email(email_ref set by code)
    M-->>O: EmailContent (untrusted)
    O->>G: compose_reply (call 2, {body})
    G-->>O: body
    O->>O: derive to/subject/thread, append request_confirmation, create_email_draft (rev+1)
    O->>M: request_confirmation(for_step_*, context)
    M->>S: ConfirmationRegistry.request (permission_request with full preview)
    S->>U: preview
    U->>S: POST /api/task/confirm (approve)
    S-->>O: grant_id
    O->>M: create_email_draft(grant_id)
    M-->>O: saved_unsent
    O-->>U: task_update completed
```

## Data Models

Plan §7.2 models are used unchanged (`TaskPlan`, `TaskStep`, `StepResult`, `ErrorInfo`, `InterpretationResult`, `PlannedStep`, `ToolInvocation`, `ToolResult`, `EmailContent`, `CancellationToken`, `BrowserStatus`). Internal-only additions in `state.py` (not wire-visible):

```
TaskHandle   plan: TaskPlan; owner: str|None (owner key: session_id in demo, None in local); token: CancellationToken
             grants: dict[int,str]             # for_step -> grant_id; MEMORY ONLY, never serialized, logged or published; discarded at terminal status
             budget: CallBudget
             retries: dict[int,int]            # step_index -> retries used (max 1)
CallBudget   used: int; max: int (=MAX_LLM_CALLS_PER_TASK); consume() -> bool
ComposeOutput  body: str                        # only field; extra keys rejected
```
`VisionResult` lives in `llm/models.py` (X11). `TaskOwners` (`core/types.py`) is implemented by the TaskManager. Constants (from Plan): `MAX_ACTIVE_TASKS=1`, `MAX_LLM_CALLS_PER_TASK=3`, circuit `3 failures / 30 s`, login pause ≤120 s, `CONFIRMATION_TIMEOUT_S=120`, task wait for `POST /api/task` 3 s. User-facing messages are fixed strings in `state.py` keyed by `ErrorCode`.

## Correctness Properties

### Property 1: Executed tools are registered and grammar-allowed
For any `InterpretationResult` (including adversarial ones), every tool that reaches `McpServer.call_tool` is one of the 7 registered tools, is not `get_screen_context` or `get_active_window` (as a planned step), and appears in the grammar for the validated intent.
**Validates: Requirements 5.1, 5.2, 5.3, 12.2, 12.9**

### Property 2: Approval-required steps never run without a hash-matching grant
For any plan and any sequence of confirmation outcomes, `create_email_draft` executes only after an `approved` outcome for that step with a grant whose `action_hash` matches the final parameters; otherwise no draft exists.
**Validates: Requirements 6.3, 6.7, 6.9, 12.6, 13.1**

### Property 3: Injected email text cannot change `to`, steps or tool names
For any email text (any sender, subject and body strings), the resulting `to` equals the sender derived by code, the number and tool names of steps equal the grammar for `reply_email`, and tool names are unchanged.
**Validates: Requirements 7.4, 7.7, 7.9, 12.3, 12.4**

### Property 4: Call cap
For any sequence of failures and repairs, model requests made per task are ≤ 3 (transport retries excluded), and the next request attempt yields `calls_exhausted`.
**Validates: Requirements 1.3, 1.4**

### Property 5: Cancellation leaves no running step
For any plan and any cancel point (including during confirmation, a login pause, a rate-limiter wait and a tool call), the final plan has status `cancelled`, no step is `running` or `awaiting_confirmation`, and no tool is invoked after the token is set.
**Validates: Requirements 9.1, 9.2, 9.3, 9.5**

### Property 6: Reference resolution never evaluates code and honours the allow-list
For any string given as `$ref` (including `__class__`, `()`, `;`, format strings and `steps[99]`) and any source step tool, the resolver returns a value only when the source step is `get_screen_context` or `get_active_window` and the target is a parameter value; otherwise (`read_email`, `request_confirmation`, any other tool, `tool`, `action`, `approval_grant_id`) it fails with `plan_invalid`. No code runs. The property holds for interpretation, compose and recover plans.
**Validates: Requirements 5.6, 5.7, 12.7**

### Property 7: Subject normalisation
For any subject, `derive_subject(s)` starts with exactly one `Re: ` and `derive_subject(derive_subject(s)) == derive_subject(s)`.
**Validates: Requirements 7.5**

### Property 8: Body sanitation
For any text, the sanitised body is ≤4000 characters and contains no control character (except `\n`, `\t`) or zero-width character.
**Validates: Requirements 7.6, 12.5**

### Property 9: Single active task per owner key
For any interleaving of inputs from any sessions (including duplicates; in local mode every session maps to owner key `None`), at most one task per owner key is active and every dropped input yields one `busy` activity carrying the dropped input's session.
**Validates: Requirements 2.1, 2.2, 2.3, 13.6**

### Property 10: Interpretation never contains email content
For any email fixture, no interpret or recover request contains any substring of `EmailContent.messages`.
**Validates: Requirements 4.3, 12.1**

### Property 11: Retry bound
For any sequence of retryable errors, each step runs at most twice, and `create_email_draft` runs at most once.
**Validates: Requirements 6.12, 8.2, 8.3**

### Property 12: Input path equivalence
For any typed text, session and optional `selected_email_id`, the `MultimodalInput` produced under `INPUT_PATH=direct` and under `INPUT_PATH=fusion` (fake clock, Fusion real) are equal in `mode`, `target_unresolved`, `session_id`, `voice.transcript` and `screen_target_request` presence, ignoring generated ids and timestamps.
**Validates: Requirements 15.5, 15.6**

### Property 13: Session isolation of tasks
For any two sessions A and B in demo mode, B can never read, cancel, or receive events of A's task, and a published event without `session_id` never exists.
**Validates: Requirements 2.11, 11.1, 17.5**

### Property 14: Safe error surface
For any planted canary in a fake SDK exception (API key text, prompt text), the canary appears in no `ErrorInfo`, log record, event payload or HTTP body.
**Validates: Requirements 10.10, 13.10**

### Property 15: Grant hygiene
For any grant string returned by a fake Security and any confirmation outcome sequence (approved, rejected, expired, cancelled, cancel at any step), the grant string appears in no `TaskPlan`, `TaskStep.parameters`, `StepResult`, `EVT_TASK_UPDATE` payload, `GET /api/task/{id}` body, `EVT_ACTIVITY` payload or log record, at any moment of the task; the `request_confirmation` `StepResult.data` has no `grant_id` key; and the grant appears in exactly one `ToolInvocation` (the `create_email_draft` of the approved step) and only after `approved`.
**Validates: Requirements 5.4, 6.3, 6.13, 6.14**

## Error Handling

| Situation | Code | Behaviour |
|---|---|---|
| Consent `transcripts_to_llm` off | `consent_required` | No prelude, no call. Task `failed` (not an HTTP error). |
| Prelude 4 codes | as returned | Failed + clarification, no guess. |
| LLM bad output twice | `llm_invalid_output` | Failed. |
| Grammar violation | `plan_invalid` | Failed, no step runs. |
| Call cap | `calls_exhausted` | Failed. |
| Gemini timeout/429/5xx | after retries `llm_unavailable` | Failed, no partial action. |
| Demo daily Gemini ceiling reached (`check_gemini_budget` Exhausted), also mid-task | `llm_unavailable` | No request, task failed, no partial action. |
| `read_email` without `email_content_to_llm` | `consent_required` | Failed before compose. |
| No sender / unknown `user_address` | `missing_information` | Failed, no draft. |
| Rejection/expiry | `approval_rejected` / `approval_expired` | Failed, nothing created. |
| Cancel / e-stop | `cancelled` / `estop` | `cancelled`. |
| `create_email_draft` fails | as returned | Failed, never retried automatically. |
| Tool codes | per recovery table | See Requirement 8. |
| HTTP intake | Plan §7.3 | 401, 403, 404, 409, 422, 423, 429, 503. |

User-facing messages are short, fixed, contain no content, and are placed in `ErrorInfo.message`.

### Edge Cases

| Case | Expected behaviour |
|---|---|
| Empty plan (non-unknown intent) | `plan_invalid`, failed. |
| Clarification returned | Task `completed`, no steps, message shown, no tool. |
| LLM invalid JSON | One repair re-ask (counted), then `llm_invalid_output`. |
| 429 | Retry with backoff honouring server delay (max 2, not counted), then `llm_unavailable`; counts toward breaker. |
| Circuit open | Immediate `llm_unavailable`, no request; Whisp error. |
| Rate limiter empty | Waits; aborts at once on cancel. |
| E-stop mid-step | Token set, confirmation cancelled, step `cancelled`, plan `cancelled`, `error.code="estop"`. |
| Restart mid-task | Nothing resumes; plan not found (404); pending confirmation is gone with Security; no step re-run. |
| Duplicate inputs | Second dropped with `busy`; one task. |
| Consent missing | `consent_required`, no Gemini call. |
| Tool returns unknown error code | Treated as "Anything else": stop, fail `tool_exception`, raw code not shown. |
| `create_email_draft` returns `tool_exception` retryable | No retry; task fails; user approves again in a new task. |
| Login pause expires | Fail `login_required`. |
| `POST /api/task` while busy | 409 `conflict` `reason: busy`; no activity, no Gemini call. |
| `POST /api/task` deictic text, nothing selected, `direct` | `target_unresolved=true` at once; `reply_email` ends with a "point at an email" clarification. |
| `POST /api/task` MultimodalInput not seen within 3 s | `202 {correlation_id: null, utterance_id}`. |
| Demo: unknown `selected_email_id` | 422, no gesture, no input. |

## Testing Strategy

Tools: pytest, pytest-asyncio, Hypothesis in `test_properties.py`. Mocks: a scripted `FakeGemini` implementing the `GeminiClient` surface (no network), a fake SDK for `GeminiClient` unit tests, a fake `McpServer.call_tool` and the real one with the simulated handlers for e2e, fake `SafetyGate` / `ConfirmationRegistry` for unit tests (real ones in AT-06). No camera, no network, no real Gmail. P3 runs against the simulated handlers and mock mailbox; the live run on `gmail_like.html` is `execution-layer`'s P8 task.

Unit tests: grammar accept/reject table, resolver, compose derivation, sanitiser, handling table, state transitions (valid and invalid), rate limiter (fake clock, cancel while waiting), circuit breaker, retry/backoff (fake sleep), call accounting (repair counts, transport retries do not), log redaction, **canary test** (fake SDK exception with planted key and prompt text: absent from `ErrorInfo`, `caplog`, bus payloads and responses), input router (both paths, parity, event order `direct` = wake/input/emitted and `fusion` = gesture/wake/voice, implicit wake only for typed local commands, `SubmitResult`, `MAX_INPUT_CHARS` and `DEMO_MAX_INPUT_CHARS` on every typed path, e-stop, local-mode `selected_email_id`, unknown id, `session_id=None` in local mode), route check order, `TaskOwners` (register at creation, `owner_of`, `forget`, `DemoStore.register_task` call in demo mode, no `bind_task`), owner key `None` in local mode and per-owner `MAX_ACTIVE_TASKS`, `EVT_TASK_CANCEL` with `task_id=None` per `session_id`, session-aware `ConsentStore.get(flag, session_id)` and `EgressGuard.authorize(kinds, purpose, session_id)` call arguments with two sessions, one-argument `call_tool(inv)`, `for_step_context` set on the `request_confirmation` invocation and absent from `for_step_parameters`, `$ref` allow-list (sources, targets, recover plans), `describe_region` always consuming budget, X11 message strings, limiter hooks (`check_gemini_budget` before and `record_gemini_call` on every outbound request including transport retries and repair re-asks; `Exhausted` mid-task ends `llm_unavailable`; no-op in local mode; the daily ceiling counts, AT-19 contribution).
- **Grant canary test** (6.14): fake Security returns a planted grant id; scan every `EVT_TASK_UPDATE` payload, every `GET /api/task/{id}` body (before, during, after approval), `EVT_ACTIVITY` payloads and `caplog`: the id is absent everywhere, `request_confirmation` `StepResult.data` has no `grant_id`, and the `create_email_draft` `ToolInvocation` carries it exactly once. Property 15 (Hypothesis) generalizes it.

Integration tests by acceptance ID (Mon-Tue):
- AT-16: `POST /api/task`: exactly one typed `voice_only` input via the same pipeline; empty and 501-char text 422; busy 409; e-stop 423; overlay role 403; `selected_email_id` in local mode 422; non-deictic text does not wait for a gesture; demo limiter rejection records zero router calls and zero Gemini calls; 3 s wait timeout returns `correlation_id: null`; missing consent gives 202 then `consent_required`.
- AT-06: approval order and no draft on reject/expire; preview contains full body (via fake registry capture); hash mismatch denial using the real gate.
- AT-09 (orchestrator half): cancel mid-read, mid-confirmation and mid-login-pause; e-stop signal; REST cancel owner checks.
- AT-10: retryable failure retried once; compose consumes `read_email` result; cap 3 enforced; `create_email_draft` failure not retried.
- AT-12: injection email (mock mailbox) cannot change `to`, add steps or bypass approval.
- AT-13 (simulated): Demo C e2e headless with mocked Gemini and simulated tools, `selected_email_id` supplying the pointing; draft saved `saved_unsent`.
- AT-21 (shared with `demo-mode`): the same e2e run in demo mode with the demo-mode simulated handlers and mock mailbox: full preview before any draft, approval by the trusted resolve call only, mock draft stored unsent, the synthetic injection email cannot change the recipient, no send path exists.
- AT-03 consequence: second input of the same session dropped, one `busy`; a second session is unaffected in demo mode.
- AT-18 part: canary test above.

```mermaid
sequenceDiagram
    participant T as Test
    participant A as POST /api/task
    participant O as Orchestrator
    participant G as FakeGemini
    participant M as call_tool (simulated)
    participant R as Registry
    T->>A: text + selected_email_id
    A->>O: MultimodalInput(combined)
    O->>M: get_screen_context
    O->>G: interpret
    O->>M: read_email
    O->>G: compose_reply
    O->>R: request (preview)
    T->>R: approve
    O->>M: create_email_draft
    T->>M: assert draft unsent, no send path
```

```mermaid
sequenceDiagram
    participant T as Test
    participant O as Orchestrator
    participant R as Registry
    T->>O: input
    O->>R: await_outcome
    T->>O: cancel (or estop)
    O->>R: cancel_for_task
    O-->>T: plan cancelled, no running step, no draft
```

## Plan gaps

The cross-spec decisions X1-X23 and the v2.1 text settled the former gaps on safe messages, `context` carrying (`for_step_context`), the busy/LLM 503 route behaviour, the cancel payload `session_id`, the active-task key, session-aware consent and egress, `VisionResult` ownership, vision call counting, the limiter hooks and the `build_input` signature. Only the items below remain open. Each carries an interim rule and needs ratification in the Plan.

| # | Gap | Interim rule |
|---|---|---|
| G7 | Plan gives `recover` no timeout, and `describe_region(crop, purpose)` has no argument through which the caller passes the task's `CallBudget` and the owner session id, although vision calls always count toward `MAX_LLM_CALLS_PER_TASK` (X11) and `EgressGuard.authorize` needs the session id (§7.6). | `recover` uses the 20 s interpret timeout. `describe_region` also accepts the task's `CallBudget` and owner `session_id` as keyword arguments, supplied by the `execution-layer` vision tier from the `ToolInvocation` context; a call without them SHALL fail closed (`llm_unavailable`, no request). Plan §3.5 needs the signature ratified. |
| G8 | The demo adapter interface is not specified in the Plan. | `adapter.simulated_activate(session_id, email_id) -> GestureEvent` (raising an invalid-request error for an unknown id) is assumed, owned by `demo-mode`. `SubmitResult.reason` for e-stop is the string `estop_engaged`. |