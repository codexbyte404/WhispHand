# WhispHand — Architecture Plan (v2.1)

> Authoritative contract for all specs. If a spec disagrees with this file, this file wins and the spec is wrong.
> Reference: `whisphand-project-blueprint.md` (codename SYNAPSE). Deviations from the blueprint are listed in §1 with reasons.
> v2 superseded v1 after the Architecture Validation Review (issues C1–C10). v2.1 (11 Nov 2026) adds demo mode, Cloud Run deployment, the typed task endpoint, the plain-HTML ghost, the revised implementation order and the corrected deadline.
> **Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST.** The earlier 23 Nov date is void.

---

## 0. Change summary (v1 → v2)

| Issue | Resolution (where defined) |
|---|---|
| C1 two pipelines | One pipeline: gesture+voice → **Fusion** → `MultimodalInput` → **Orchestrator** → one Gemini interpretation call → `TaskPlan`. `/api/voice/intent` and the voice-side intent parser are removed. (§2, §7) |
| C2 gesture flood | Cursor movement is a separate in-process stream. Only `activate` (pointing) and `click` (pinch) reach fusion. Voice-only emits immediately. (§2.2, §7.2) |
| C3 split security | Security owns `SafetyGate`, `ConfirmationRegistry`, sessions, e-stop, privacy/consent. One endpoint `POST /api/task/confirm`. (§7.6, §8) |
| C4 draft flow | Fixed order: identify → read → compose reply → full preview → explicit approval → create draft. Approval is a single-use grant bound to a hash of the exact draft parameters. (§9) |
| C5 open local APIs | Launch-token session, cookie + CSRF, Origin/Host checks, roles, gesture click lock, e-stop, cancel. (§8.1–8.4) |
| C6 Gmail targeting | Dedicated persistent Chrome profile, manual one-time sign-in, Win32 viewport mapping, failure states. (§3.6, §9.3) |
| C7 Demo C gap | New `read_email` tool, deterministic recipient/subject, typed compose call, untrusted-content isolation, per-intent plan grammar. (§9, §8.6) |
| C8 privacy | On-device speech only by default, consent for cloud, egress table, `docs/privacy-and-egress-policy.md`. (§8.5) |
| C9 SDK | `google-genai`; one `GeminiClient`; no provider-swap interface. (§3.5, §6) |
| C10 ordering/schedule | New dependency order and a fresh schedule from 12 Nov 2026. (§12) |
| v2.1 demo mode | `WHISPHAND_MODE=demo`: Cloud Run backend and judge-facing browser page with real Gemini planning, real safety gate and approval flow, simulated tools only, no persistence, independent rate limits. (§2.4, §7.11, §8.7, §9.6, specs `demo-mode`, `cloud-run-deployment`) |
| v2.1 typed task endpoint | `POST /api/task {text}` becomes a typed `voice_only` input into the same pipeline. (§2.4, §7.3) |
| v2.1 ghost | Plain HTML/CSS/JS, 120–160 px (default 140), centred on the active monitor, click-through always; confirmation preview moves to a separate card window. (§4) |
| v2.1 order and deadline | New order (§12.1) and a schedule to the real deadline of 4 Dec 2026 2 PM PT (§12.2). |

---

## 1. Blueprint reconciliation

### Adopted unchanged
Three-tier layout (React ↔ FastAPI ↔ execution), MediaPipe/OpenCV, Web Speech API, FastAPI, Playwright, PyAutoGUI, pywinauto, FastMCP, Pydantic v2, Zustand/Tailwind/Framer Motion, uv/pnpm, pytest + Hypothesis, deterministic 2 s correlation window, Gemini as the MVP LLM, no model training, no email sending, Chrome/Gmail only, single monitor.

### Deviations from the blueprint (each with a reason)

| # | Blueprint | WhispHand v2 | Reason |
|---|---|---|---|
| D1 | `google-generativeai` | `google-genai` | The old SDK reached end-of-life on 30 Nov 2025. |
| D2 | CrewAI or custom loop | Custom plan-execute-observe loop | Allowed by blueprint. Lighter and observable. |
| D3 | Voice engine parses intent, then fusion | Voice engine only captures; **one** Gemini call in the orchestrator interprets | Required by C1. Avoids duplicate plans and double LLM cost. `fused_intent` is set by the orchestrator after interpretation. |
| D4 | `abs(g.ts − v.ts) <= WINDOW_MS` | Interval distance, seconds converted to ms | Blueprint compares seconds to milliseconds (always true). Voice is an utterance with `started_at` and `timestamp`. |
| D5 | Fusion emits gesture-only and voice-only | Fusion emits `combined` and `voice_only` only | Gesture-only inputs have no command and caused the flood. |
| D6 | 6 MCP tools | 7 tools: adds `read_email` | Demo C needs email context. |
| D7 | `create_email_draft(to, subject, body)` | adds `reply_to_thread_id`, `approval_grant_id` | Reply drafting and approval binding. |
| D8 | `TaskStep` statuses: pending/running/done/failed | adds `awaiting_confirmation`, `cancelled`, `denied`; plan adds `cancelled`; step adds `result`, `replan_after` | Cancellation, results, replanning. |
| D9 | `ScreenTarget` undefined | defined with `target_kind`, `email_ref`, `ambiguous`, `untrusted` | Needed by fusion, execution, orchestrator. |
| D10 | "Safety Agent" | Deterministic `SafetyGate` code, not an LLM agent | Safety decisions must not depend on a model. |
| D11 | Spec files per feature | Kiro three-file specs, 8 specs | Includes `frontend-experience` and `project-scaffold`. |
| D12 | Browser-only UI | Adds a minimal **Electron** shell (plain JavaScript, no build step) that hosts the floating Whisp ghost, whose renderer is plain HTML/CSS/JS | A browser cannot make a frameless, transparent, always-on-top window. Voice stays in Chrome (Web Speech does not work reliably in Electron). **New dependency, flagged in §13.** |
| D13 | Screen target ladder pywinauto → DOM → Vision | DOM → Vision (MVP). pywinauto a11y tier is optional post-MVP | Demo C is Gmail web only. |
| D14 | Provider-swappable LLM | Removed | One `GeminiClient`. Fewer interfaces. |
| D15 | Local desktop product only | Adds a hosted **demo mode** (Cloud Run) with simulated tools | Judges must try the AI planning and approval flow without installing the Windows app. The safety code is shared, not copied. |
| D16 | Gesture/voice/typed inputs only through Fusion | Typed input may take an interim `direct` path until Fusion is built (P7) | Demo must work before hardware-dependent modules exist. Contract to the Orchestrator is identical. |
| D17 | Ghost UI as part of the React app | Ghost, card window and demo page are plain HTML/CSS/JS; the dashboard stays React | Keeps the overlay and the Cloud Run image light. Costs three UI code bases, listed as risk R14. |
| D18 | `requirements.txt` not used | `pyproject.toml` (uv) stays the source; `requirements.txt` is exported from it for Docker | uv remains primary. A drift check keeps both in step. |
| D19 | One implementation order | Order revised: scaffold → security + tool registry → orchestrator with simulated tools → browser demo → voice → gesture → fusion → live execution + Gmail → test/deploy/submit | Demo is functional before hardware-dependent features. |

Technologies not added: CrewAI, OpenAI, psutil, any database, any auth library (sessions are hand-written and small). Added in v2.1: Docker, Google Cloud Run, Secret Manager, Artifact Registry (deployment only).

---

## 2. System architecture

### 2.1 Pipeline

```
 Webcam ─► Vision ─┬─► [cursor stream, in-process] ─► CursorController ─► OS mouse (if armed, not locked)
                   │        (move, scroll, pause: never leave Vision)
                   └─► [meaningful gestures: activate, click] ─► Fusion
 Mic ─► Chrome Web Speech (on-device) ─► wake word / stop phrases (local) ─► voice_event (final only) ─► Fusion
                                                                                │
                                                                      MultimodalInput (combined | voice_only)
                                                                                ▼
                                                                         AI Orchestrator
                          (resolve target via get_screen_context ► ONE Gemini interpretation call ► TaskPlan)
                                                                                ▼
                                          Executor ─► SafetyGate.preflight ─► ConfirmationRegistry (if needed)
                                                                                ▼
                                                    McpServer.call_tool ─► SafetyGate.evaluate (final authority)
                                                                                ▼
                                                      Playwright (dedicated Chrome profile) / PyAutoGUI
```

All components run in one FastAPI process, except Chrome (voice + dashboard), the Playwright-controlled Gmail Chrome, and the Electron overlay.

### 2.2 Input handling rules

| Input | Handling |
|---|---|
| Cursor `move`/`scroll`/`pause` | Stays in Vision. Throttled `cursor_state` telemetry (≤15 Hz) goes to the UI only. Never reaches Fusion, Orchestrator or Gemini. |
| Pointing (`activate`) | Dwell ≥ 600 ms within 40 px, confidence ≥ 0.7. Forwarded to Fusion. One pointing **episode** keeps one `event_id`, refreshed every 500 ms for at most 3000 ms (max 2 events/s). Continued pointing after that starts a new episode (new `event_id`) after another 600 ms dwell. Fusion ignores re-emissions of a consumed `event_id`, so a second command needs a new episode. |
| Pinch (`click`) | Confidence ≥ 0.8, debounced 400 ms, performed as OS click only if armed and not locked. Forwarded to Fusion as a selection only if the click was performed. |
| Voice (final, wake session active) | Forwarded to Fusion. Partials go to the UI only. |
| Voice-only, no deictic wording | Emitted **immediately** as `voice_only` (no wait). |
| Voice with deictic wording and no buffered gesture | Held at most 2000 ms for a pointing gesture. Then emitted as `voice_only` with `target_unresolved=true`. |
| Voice + gesture within window | Emitted immediately as `combined`. |
| Gesture with no voice | Never emitted. Expires from the buffer silently. |

### 2.3 Correlation rule (deterministic, no LLM)

An utterance has `started_at` and `timestamp` (seconds). Gesture time is `g.timestamp`.
`distance_s = 0` if `started_at ≤ g.timestamp ≤ timestamp`, else `min(|g.timestamp − started_at|, |g.timestamp − timestamp|)`.
Fuse iff `distance_s * 1000 ≤ CORRELATION_WINDOW_MS` (2000, inclusive). The closest eligible gesture wins. A fused gesture is consumed.

### 2.4 Runtime modes and the typed input path

Two runtime modes, selected by `WHISPHAND_MODE` (`local` default, `demo`). Details in §7.11 and §8.7.

| | `local` (Windows desktop) | `demo` (Cloud Run, judges) |
|---|---|---|
| Tools | `TOOL_MODE=simulated` until P8 and in tests, `live` after P8 | `simulated` only, forced. Startup fails if `live` is requested |
| Hardware modules (vision, camera, microphone, desktop, browser) | loaded | never imported, never started |
| Inputs | gesture, voice, typed | typed only, plus a simulated pointing event for a selected mock email |
| Gemini | real | real |
| Safety gate, confirmation registry, grants, hash binding, no-send, grammar, untrusted-content isolation | real | real, the same code |
| Persistence | settings, Chrome profile, audit log under `%LOCALAPPDATA%\WhispHand` | none: in-memory, per session, with TTL |
| Bind and auth | 127.0.0.1, launch-token sessions | 0.0.0.0 inside the container behind Cloud Run, anonymous demo sessions, rate limits |

**Input router.** `backend/core/input_router.py` (created in P3, owned by `ai-orchestrator`) is the single place where a final `VoiceEvent` enters the pipeline. `voice_gateway` (speech events, after its drop rules) and the typed paths both call it: `submit_voice(event)` for speech, and `submit_typed(text, session, selected_email_id=None)` for `POST /api/task` and typed commands from the dashboard. `submit_typed` builds `VoiceEvent(source="typed", started_at=timestamp=now, confidence=1.0, session_id=<session>)` and refuses while e-stop is engaged (423). Both functions route by config `INPUT_PATH`:
- `direct` (default until P7): builds the `MultimodalInput` with `input_resolver.build_input` and publishes `EVT_MULTIMODAL_INPUT`. The result is `voice_only`. If the text matches the deictic patterns and nothing is selected, `target_unresolved=true` immediately (there is no gesture to wait for). In demo mode, an optional `selected_email_id` makes the adapter create a simulated `activate` gesture at the mock row's synthetic position and build a `combined` input.
- `fusion` (default from P7): publishes `EVT_VOICE` (preceded by the implicit `wake` signal in local mode) and Fusion decides, including the deictic hold. The simulated pointing event goes to `EVT_GESTURE` first.
Both paths give the Orchestrator the identical `MultimodalInput` contract.

---

## 3. Module responsibilities

### 3.1 Gesture Engine — `backend/vision/` (spec `gesture-engine`)
Camera lifecycle, MediaPipe tracking, gesture state machine, cursor control, pointing/click event emission. Owns the cursor stream. Calls `ClickLock` before any OS click. Never calls Orchestrator or Gemini.

### 3.2 Voice Engine — frontend capture + `backend/voice/` (spec `voice-engine`)
Frontend: on-device Web Speech, wake word "Hey Whisp", local stop phrases, typed-command fallback, cloud-speech consent flow. Backend: `voice_gateway.py` validates wake session and consent, forwards final `voice_event` to Fusion, relays partials to the UI. `command_schema.py` holds `ParsedIntent` and the intent catalog (data only). **No Gemini call and no intent parsing in the voice engine.**

### 3.3 Multimodal Fusion — `backend/fusion/` (spec `multimodal-fusion`)
Only consumer of gesture and voice events. Buffering, correlation, deictic hold, emits `MultimodalInput`.

### 3.4 AI Orchestrator — `backend/orchestrator/` (spec `ai-orchestrator`)
Task lifecycle, single-task policy, target resolution prelude, interpretation call, plan validation (per-intent grammar), executor loop, step results, compose continuation, recovery, cancellation. Only caller of `McpServer.call_tool`.

### 3.5 LLM client — `backend/llm/` (owned by `ai-orchestrator`)
`GeminiClient` is the **only** module importing `google-genai`. Methods: `interpret(...)`, `compose_reply(...)` and `recover(...)` for the orchestrator, and `describe_region(crop, purpose) -> VisionResult` for the `screen_context` vision tier. `describe_region` accepts a crop of at most 400×400 px, declares `DataKind.screenshot_crop`, requires consent `screenshot_crops_to_llm`, uses `GEMINI_TIMEOUT_S` for vision (15 s), counts as one call, and returns `VisionResult{description: str, role: str|None, text: str|None (≤200 chars), confidence: float}`. It is unavailable in demo mode (no crops exist). Every call declares the data kinds it sends and passes through `EgressGuard`.

### 3.6 Execution Layer — `backend/execution/`, `backend/mcp_server/` (spec `execution-layer`)
`BrowserSession` (dedicated persistent Chrome profile), Gmail helpers (`gmail.py`), coordinate mapping, screen context ladder, desktop helpers, in-process FastMCP server with 7 tools. The McpServer core (`call_tool`, parameter models, handler table, tool-mode switch) is built in P2; live handlers follow in P8. Simulated handlers (`mcp_server/simulated.py`) are owned by `demo-mode` and registered by the same switch. Pure helpers shared by live and simulated email handlers (`execution/email_content.py`: trimming, suspicious-content flags) import no hardware library.

### 3.7 Security & Permissions — `backend/security/` (spec `security-permissions`)
`SessionManager` (launch token, cookie, CSRF, roles, Origin/Host), `SafetyGate`, `ConfirmationRegistry`, `EmergencyStop`, `ClickLock`, privacy settings, consent store, `EgressGuard`, audit log. Single owner of confirmation.

### 3.8 Frontend — `frontend/`, `overlay/`, `assets/`, `backend/core/presence.py` (spec `frontend-experience`)
React dashboard (local), plain-HTML ghost and card window inside a minimal Electron shell (local). `PresenceController` (backend) computes the Whisp state; the ghost only renders it. Shared ghost art and theme tokens live in `assets/`.

### 3.9 Project scaffold — spec `project-scaffold`
Repo layout, tooling, config, event bus, WebSocket hub, launcher, health endpoint, contract-type sync.

### 3.10 Backend core — `backend/core/`
`event_bus.py` (in-process pub/sub with the closed topic set of §7.10, thread-safe from the capture thread), `ws_hub.py` (authenticated broadcast with the standard envelope; the only sender of `/ws/events` messages and the owner of `is_subscribed(session_id, topic)`; the binary `/ws/camera` route is `vision/camera_route.py`, owned by `gesture-engine`), `presence.py` (PresenceController, owned by `frontend-experience`), `types.py` (shared types created in P1: `ErrorInfo`, `ToolInvocation`, `ToolResult`, `CancellationToken`, `ModuleStatus`, `BrowserStatus`, `ConsentState`), plus scaffold helpers `status.py` (module status aggregation), `security_port.py` (the interface through which scaffold wires security), `dpi.py` (per-monitor DPI awareness at process start), `logging_setup.py` (no-content logging), and `input_router.py` (the single entry for final voice events, §2.4; the file lives in `core/` but is **created in P3 and owned by `ai-orchestrator`**, not by the scaffold).

### 3.11 Demo mode — `backend/demo/`, `demo/`, `backend/mcp_server/simulated.py` (spec `demo-mode`)
`backend/demo/mode.py` (mode guard: forces simulated tools, refuses hardware imports), `limits.py` (independent rate limiter and daily quotas), `store.py` (per-session in-memory state with TTL: tasks, mock drafts), `adapter.py` (selected-email to simulated pointing event), `data/{emails.json}` (synthetic mailbox), `mcp_server/simulated.py` (the seven simulated handlers), and the judge-facing page `demo/` (plain HTML/CSS/JS). Real Gemini, real SafetyGate, real ConfirmationRegistry, real grammar.

### 3.12 Cloud Run deployment — `Dockerfile`, `deploy/` (spec `cloud-run-deployment`)
Container image, `requirements.txt` export and drift check, `.dockerignore`, deployment script and runbook, Secret Manager wiring, service flags, health check, smoke test, rollback. No secrets in the image.

---

## 4. Frontend summary

Three user interfaces (D17). Details, states, errors and ownership: specs `frontend-experience` (dashboard, ghost, card window) and `demo-mode` (judge page).

1. **Dashboard** (React + TypeScript, local, Chrome tab at `/`, owns the microphone): dark, futuristic, subtly spooky. Status cards for Gesture, Voice, Orchestrator, Security; activity and execution log; camera and microphone controls; privacy settings and consent; always-visible emergency stop; PermissionModal with the full reply preview.
2. **Ghost** (plain HTML/CSS/JS in `overlay/renderer/`, hosted by the Electron shell, local): a frameless, transparent, always-on-top character window of **140×140 px** (config `GHOST_SIZE_PX`, allowed 120–160), centred on the **active monitor** (the display containing the mouse cursor at the moment it is shown, centre of that display's work area, recomputed on every show). It appears only after "Hey Whisp" (state ≠ `idle`) and is hidden otherwise. It is **click-through and non-focusable in every state**, so it never blocks desktop use. States `idle` (hidden) / `listening` / `thinking` / `executing` / `confirming` plus transient `success`, `error`, `blocked`. It can be dismissed by voice ("dismiss", "go away"), the dashboard, or the idle timeout.
3. **Card window** (plain HTML/CSS/JS in `overlay/renderer/`, same Electron shell): a separate 520×560 px interactive window, centred on the active monitor, shown **only in `confirming`**. It holds the full reply preview and Approve/Reject/Cancel. The ghost keeps its size and stays click-through while the card is open.
4. **Demo page** (plain HTML/CSS/JS in `demo/`, served by the backend in demo mode): consent banner, mock inbox, text box, plan progress, full reply preview with Approve/Reject, mock drafts, activity log, and clear "simulated, nothing is sent" labelling.

Shared: `assets/ghost/` (SVG and state CSS) and `assets/theme.css` (design tokens) are used by the ghost, the card, the demo page and mirrored in the dashboard's Tailwind config. No UI code is shared beyond those assets and the JSON contracts.

---

## 5. Folder structure

```
WhispHand/
├── .kiro/
│   ├── specs/{project-scaffold, security-permissions, gesture-engine, voice-engine,
│   │          multimodal-fusion, execution-layer, ai-orchestrator, frontend-experience,
│   │          demo-mode, cloud-run-deployment}/
│   │          └── requirements.md, design.md, tasks.md
│   ├── steering/{product.md, architecture.md, security.md}
│   ├── agents/            # created in P1 (blueprint: 4 custom agents)
│   └── hooks/             # created in P1 via createHook
├── docs/{architecture-plan.md, privacy-and-egress-policy.md, kiro-usage.md, demo-script.md, kiro-evidence/}
├── backend/
│   ├── main.py  config.py  launcher.py                  # package `backend`; run from the repository root (X14)
│   ├── core/{event_bus.py, ws_hub.py, presence.py, types.py, status.py, security_port.py, dpi.py, logging_setup.py, input_router.py}
│   ├── tools/{prereqs.py, select_gemini_model.py}      # dev/setup tools. select_gemini_model uses the REST model list, not google-genai
│   ├── devtools/                                       # headless dev harnesses (camera/gesture preview CLI). Not shipped
│   ├── security/{models.py, session.py, permissions.py, confirmation.py, estop.py, click_lock.py, privacy.py, audit.py}
│   ├── vision/{camera_manager.py, camera_route.py, hand_tracker.py, gesture_recognizer.py, cursor_controller.py}
│   ├── voice/{voice_gateway.py, command_schema.py}
│   ├── fusion/{models.py, event_sync.py, input_resolver.py}
│   ├── llm/{gemini_client.py, rate_limiter.py, models.py}
│   ├── orchestrator/{state.py, planner.py, grammar.py, executor.py, compose.py, agents.py, prompts.py}
│   ├── execution/{browser.py, gmail.py, coordinates.py, screen_context.py, desktop.py, email_content.py}   # only email_content.py is hardware-free
│   ├── mcp_server/{server.py, tools.py, params.py, simulated.py}
│   ├── demo/{mode.py, limits.py, store.py, adapter.py, data/emails.json}
│   └── tests/{conftest.py, fixtures/{gmail_like.html, frames/}, test_*.py, test_properties.py}
├── frontend/
│   ├── package.json  vite.config.ts  tailwind.config.js  index.html
│   └── src/{main.tsx, routes/{Dashboard.tsx},
│            components/{StatusCard.tsx, GestureCard.tsx, VoiceCard.tsx, OrchestratorCard.tsx, SecurityCard.tsx,
│                        CameraPanel.tsx, ActivityLog.tsx, PermissionModal.tsx, ConsentDialog.tsx,
│                        PrivacySettings.tsx, EmergencyStopButton.tsx, BrowserSetupBanner.tsx},
│            hooks/{useSession.ts, useEventsSocket.ts, useVoice.ts, useWakeWord.ts, useSpeechAvailability.ts},
│            stores/appStore.ts, services/api.ts, types/index.ts, styles/globals.css, dev/VoiceHarness.tsx}
├── overlay/{package.json, main.js, preload.js,      # Electron shell, plain JavaScript, no build step
│            renderer/{ghost.html, ghost.js, ghost.css, card.html, card.js, card.css, common.js}}   # served by the backend at /overlay/ (local mode only)
├── demo/{index.html, app.js, app.css}                # judge page, plain HTML/CSS/JS, served at / in demo mode
├── assets/{ghost/*.svg, ghost/ghost-states.css, theme.css}
├── pyproject.toml  uv.lock  package.json  pnpm-workspace.yaml   # uv and pnpm roots (X14)
├── Dockerfile  .dockerignore  requirements.txt       # requirements.txt is exported from pyproject.toml (core dependencies only)
├── deploy/{cloudrun.md, deploy.ps1, smoke_test.py}   # runbook, deploy script, post-deploy smoke test
├── .gitignore  README.md  LICENSE
```
Runtime data (never in the repo): `%LOCALAPPDATA%\WhispHand\{chrome-profile\, settings.json, logs\security_audit.log}`.

---

## 6. Dependencies

**Python** (`pyproject.toml` at the repository root of the Python project, managed by **uv**; it stays the single source of truth):
- **Core** (`[project].dependencies`; installed in both modes and in the Docker image): fastapi, uvicorn[standard], websockets, **google-genai**, mcp (FastMCP), pydantic v2, pydantic-settings, python-dotenv.
- **`local` extra** (Windows desktop only; never installed in the image): opencv-python, mediapipe, pyautogui, pywinauto, playwright, pillow.
- **`dev` group**: pytest, pytest-asyncio, hypothesis, ruff, httpx.
- `google-generativeai` is removed.
- **`requirements.txt`** is generated from `pyproject.toml` with `uv export` (core only: no dev group, no `local` extra, no project itself, no hashes unless the deployment spec decides otherwise). It is committed so Docker builds need no uv. A drift check (AT-22) fails when the committed file differs from a fresh export.

**JavaScript** (pnpm): react 18, react-dom, zustand, framer-motion, tailwindcss, vite, typescript, vitest, @testing-library/react (dashboard only). **Overlay**: electron (dev dependency of `overlay/` only). The ghost, card window and demo page use no framework, no bundler and no runtime npm dependency.

**Deployment tooling** (not application dependencies): Docker, Google Cloud CLI (`gcloud`), Cloud Run, Secret Manager, Artifact Registry.

**External services**: Gemini API (transcript text, target snippets, email content for compose, optional screenshot crops, each behind consent). Chrome ≥ 139 for on-device Web Speech (local mode). Browser speech cloud service only with explicit consent (local mode). Demo mode uses only Gemini and no speech, camera or microphone.

**Gemini configuration** (`config.py`, all overridable by env):

| Key | Default / rule |
|---|---|
| `GEMINI_MODEL` | No hard-coded id in specs. Set at P1 after listing available models. Model ids and free-tier quotas change; prefer a Flash-class or Flash-Lite-class model. Preflight at startup calls `models.list` and fails fast with `llm_unavailable` if the id is missing. |
| `GEMINI_TIMEOUT_S` | 20 interpret, 30 compose, 15 vision |
| `GEMINI_MAX_RPM` | 10 (client-side token bucket; set from the project's actual tier) |
| `GEMINI_MAX_RETRIES` | 2 on timeout, 429, 5xx. Backoff 1 s, 2 s plus jitter. Honour a server-provided retry delay. No retry on 4xx or safety blocks. |
| `GEMINI_SCHEMA_REPAIR_RETRIES` | 1 (re-ask with the validation error). A repair re-ask counts as a call. |
| `MAX_LLM_CALLS_PER_TASK` | 3. Counting rule: every request that reaches the model counts (interpret, compose, recover, schema-repair re-ask). Transport retries of the same request (timeout, 429, 5xx) do not count. Exceeding the cap is `calls_exhausted`. |
| `SEARCH_URL_TEMPLATE` | `https://www.google.com/search?q={query}` (query is URL-encoded) |
| Circuit breaker | 3 consecutive failures → `llm_unavailable` for 30 s, task fails fast |
| Structured output | `response_mime_type="application/json"` with a Pydantic `response_schema`. Output is re-validated in code. |

Free-tier quotas can be very low (tens of requests per day for some models). Budget ≤3 calls per task and use the paid tier for the final demo (also removes content-improvement data use, see policy).

---

## 7. Interface contracts (authoritative)

### 7.1 Identifiers
- `correlation_id` (uuid4 hex): created by Fusion per `MultimodalInput`. **Equals `task_id`.** Used everywhere.
- `step_index` (int ≥ 0): index into the current `TaskPlan.steps`.
- `confirmation_id` (uuid4 hex): created by `ConfirmationRegistry.request`. Unique per request.
- `grant_id` (uuid4 hex): created on approval. Single use.
- `event_id` (uuid4 hex): gesture event identity. `utterance_id`: voice utterance identity.
- Every id in the system, including the WebSocket envelope `id`, is a uuid4 hex string (32 characters, no dashes).

### 7.2 Data models

Owners: `fusion/models.py` (events, targets, `MultimodalInput`), `voice/command_schema.py` (`ParsedIntent`, catalog), `orchestrator/state.py` (`PlannedStep`, `InterpretationResult`, `StepResult`, `TaskStep`, `TaskPlan`), `core/types.py` (`ErrorInfo`, `ToolInvocation`, `ToolResult`, `CancellationToken`, `ModuleStatus`, `BrowserStatus`, `ConsentState`), `security/*` (security models). TypeScript mirrors live in `frontend/src/types/index.ts`.

**Creation order.** Phase P1 creates every model above as data-only code (no logic) in its owning file, together with the TypeScript mirror and the contract snapshot test, so that P2 to P8 import them instead of redefining them. The owning spec later adds logic and may extend a model only by changing this plan first.

```
GestureEvent          # fusion/models.py
  event_id: str
  type: "move"|"click"|"scroll"|"pause"|"activate"     # only "activate" and "click" cross into Fusion
  position: (int,int)|None        # physical screen px, primary monitor
  confidence: float [0,1]
  timestamp: float                # unix s. activate = dwell completion. click = pinch onset
  dwell_ms: int|None
  hand_landmarks: list|None       # None on every event sent to Fusion or the UI
  session_id: str|None            # SERVER-SIDE annotation. None for real gestures in local mode. Set by the demo adapter for simulated
                                  # pointing events so Fusion pairs only within one session. Never sent to a client.

VoiceEvent
  utterance_id: str
  transcript: str
  confidence: float
  is_final: bool                  # only finals reach Fusion
  started_at: float               # first interim result time
  timestamp: float                # final result time
  source: "speech_local"|"speech_cloud"|"typed"
  session_id: str|None            # SERVER-SIDE annotation set by voice_gateway from the authenticated session. Never accepted
                                  # from a client payload and never sent to a client. Used for per-session routing in demo mode.

ScreenTargetRequest
  x: int; y: int
  source_event_id: str            # GestureEvent.event_id
  source: "point"|"click"
  captured_at: float              # gesture timestamp

EmailRef
  list_view: "inbox"|"thread"|"other"
  row_index: int|None
  thread_id: str|None
  sender_text: str|None           # for re-location checks (untrusted)
  subject_text: str|None          # for re-location checks (untrusted)

ScreenTarget
  app: str|None                   # "chrome"
  target_kind: "email_row"|"open_thread"|"unknown"
  element_role: str|None
  element_text: str|None          # trimmed to 200 chars, UNTRUSTED
  bounds: (x,y,w,h)|None          # physical px
  method: "dom"|"a11y"|"vision"
  confidence: float
  ambiguous: bool
  email_ref: EmailRef|None
  untrusted: bool = True

MultimodalInput
  correlation_id: str
  timestamp: float                # emission time
  mode: "combined"|"voice_only"
  session_id: str|None            # copied from voice.session_id; owner of the task (demo mode isolation). Internal only
  voice: VoiceEvent               # always present
  gesture: GestureEvent|None
  screen_target_request: ScreenTargetRequest|None   # set when gesture is activate or click
  target_unresolved: bool         # deictic wording but no gesture
  screen_target: ScreenTarget|None   # always None from Fusion. Set by the Orchestrator prelude
  fused_intent: ParsedIntent|None    # always None from Fusion. Set by the Orchestrator after interpretation

ParsedIntent                      # voice/command_schema.py
  intent: "compose_email"|"reply_email"|"open_app"|"search_browser"|"unknown"
  application: str|None
  actions: list[str]              # informational only, never executed
  parameters: dict
  requires_confirmation: bool     # informational only. The SafetyGate decides
  raw_transcript: str

PlannedStep (Gemini output)       # InterpretationResult = {intent: ParsedIntent, goal: str, steps: [PlannedStep], clarification: str|None}
  action: str; tool: str; parameters: dict   # values may be {"$ref": "steps[0].result.data.x"}
  requires_confirmation: bool; replan_after: bool

ErrorInfo
  code: ErrorCode (§7.7); message: str; retryable: bool

StepResult
  status: "ok"|"error"|"denied"|"cancelled"
  data: dict; error: ErrorInfo|None
  started_at: float; finished_at: float

TaskStep
  action: str; tool: str; parameters: dict
  requires_confirmation: bool
  status: "pending"|"running"|"awaiting_confirmation"|"done"|"failed"|"denied"|"cancelled"
  replan_after: bool
  result: StepResult|None

TaskPlan
  task_id: str                    # == correlation_id
  goal: str
  steps: list[TaskStep]
  current_step: int
  status: "planning"|"confirming"|"executing"|"completed"|"failed"|"cancelled"
  revision: int                   # +1 on each compose/recover continuation
  error: ErrorInfo|None           # wire-visible, safe messages only

ToolInvocation                    # core/types.py
  task_id: str; step_index: int; tool: str; parameters: dict; grant_id: str|None
  for_step_tool: str|None; for_step_parameters: dict|None; for_step_context: dict|None
  # for_step_context = {identified_email?, in_reply_to?}: display-only data for the preview, never part of action_hash.
  # for_step_* are set ONLY by the Executor, ONLY for request_confirmation: they carry the tool name and the
  # already-bound parameters of step `for_step`, so Security can build the preview and the action_hash from real values.

CancellationToken                 # core/types.py, one per task
  cancelled: bool; reason: "cancel"|"estop"|None; wait(timeout_s) -> bool    # True if cancelled during the wait
  cancel(reason) -> None          # idempotent; set by TaskManager only

BrowserStatus                     # core/types.py; produced by execution-layer
  state: "not_initialized"|"needs_login"|"ready"|"launching"|"crashed"|"closed"
  detail: "profile_in_use"|"chrome_not_found"|"login_expired"|"crash_restart_failed"|"setup_running"|None
  since: float; restart_count: int

ConsentState                      # core/types.py; produced by security
  transcripts_to_llm: bool; email_content_to_llm: bool; screenshot_crops_to_llm: bool; cloud_speech: bool

ToolResult
  ok: bool; data: dict; error: ErrorInfo|None

ConfirmationPreview
  kind: "email_draft"|"generic"
  title: str
  fields: dict                    # email_draft: to, subject, body, in_reply_to{sender, subject}|None
  identified_email: {sender, subject}|None
  warnings: list[str]             # e.g. missing recipient, suspicious_content
  # Built by Security from the bound step parameters. Never supplied by the LLM.

PendingConfirmation
  confirmation_id; task_id; step_index; tool; action_hash; preview: ConfirmationPreview
  created_at; expires_at; status: "pending"|"approved"|"rejected"|"expired"|"cancelled"

ConfirmationOutcome
  outcome: "approved"|"rejected"|"expired"|"cancelled"; grant_id: str|None

ModuleStatus
  state: "off"|"starting"|"ready"|"degraded"|"error"|"locked"; detail: str|None; since: float
```

`action_hash` = SHA-256 over canonical JSON of the final `create_email_draft` parameters (`to`, `subject`, `body`, `reply_to_thread_id`). The grant is valid only for that hash, that task, that step.

### 7.3 REST API

Every route requires a valid session cookie, except `POST /api/session` and `GET /healthz`. Every mutating route also requires `X-WhispHand-CSRF` and a valid `Origin` (`POST /api/session` requires a valid `Origin` only). Roles: `dashboard` and `overlay` (local), `demo` (demo mode). `GET /api/status`, `GET /api/settings` and `GET /api/browser/status` are readable by a demo session and return demo-safe values (browser `not_initialized`, settings read-only defaults, that session's own consent). Other routes not listing `demo` return 403 to a demo session (`/api/estop`, `/api/estop/reset`, `POST /api/settings`, `POST /api/browser/setup`); `POST /api/settings/consent` accepts a demo session only for `transcripts_to_llm` and `email_content_to_llm`, valid for that session only. Error body: `{"error": {"code": str, "message": str, "details"?: object}}`.

| Method | Path | Role | Purpose |
|---|---|---|---|
| POST | `/api/session` | none | **Local:** body `{launch_token}`, exchanges a one-time launch token for a session. **Demo:** body `{}` (or `{access_code}` when `DEMO_ACCESS_CODE` is set), issues an anonymous `demo` session, rate limited per IP. Sets cookie, returns `{csrf_token, role, expires_at}`. No refresh endpoint: local sessions last 12 h, demo sessions follow §7.11. |
| DELETE | `/api/session` | any | End session. In demo mode this also deletes the session's tasks and mock drafts. |
| GET | `/healthz` | none | Liveness and readiness for Cloud Run and the smoke test: `{status: "ok", mode, version}`. No secrets, no counters, no user data. |
| POST | `/api/task` | dashboard, demo | Body `{text: str (1–500 chars after trim), selected_email_id?: str}`. `selected_email_id` is accepted **only in demo mode** (422 in local mode). Builds a typed `voice_only` input through `input_router.submit_typed` (§2.4) and returns `202 {correlation_id, utterance_id}` once the input has been accepted (the handler waits up to 3 s for the matching `MultimodalInput`, else `202 {correlation_id: null, utterance_id}` and the id arrives in `task_update`). Errors: 409 `conflict` (`reason: "busy"`), 422 `invalid_request`, 423 `estop_engaged`, 429 `rate_limited` (demo, with `Retry-After`), 503 `unavailable` (demo quota or LLM unavailable). Consent `transcripts_to_llm` must be true (else the task ends with `consent_required`). |
| GET | `/api/status` | any | `{version, modules: {gesture, voice, fusion, orchestrator, security, execution, llm}: ModuleStatus, estop: {engaged, since, source}, browser: BrowserStatus, consent: ConsentState, speech_mode}` |
| POST | `/api/task/confirm` | dashboard, overlay, demo | Body `{confirmation_id, correlation_id, step_index, approved}`. The **only** way to resolve a confirmation. In demo mode only the session that owns the task may resolve it (else 404). |
| GET | `/api/task/{correlation_id}` | any | `TaskPlan`. In demo mode only the owning session (else 404, never 403). |
| POST | `/api/task/{correlation_id}/cancel` | dashboard, overlay, demo | Cancel one task (owner only in demo mode). |
| POST | `/api/estop` | dashboard, overlay | Engage emergency stop. |
| POST | `/api/estop/reset` | dashboard | Reset emergency stop. |
| GET / POST | `/api/settings` | GET any, POST dashboard | `{camera_enabled, mic_enabled, gesture_control_armed, wake_word_enabled, speech_mode}`. Setting `speech_mode="cloud_allowed"` is refused (403 `forbidden`) unless consent `cloud_speech` is true. `gesture_control_armed=true` is refused (423) while e-stop is engaged. |
| POST | `/api/settings/consent` | dashboard, demo | `{flag, value}` for the consent flags in §7.9. A demo session may set only `transcripts_to_llm` and `email_content_to_llm`, for itself only. |
| GET | `/api/browser/status` | any | `BrowserStatus` |
| POST | `/api/browser/setup` | dashboard | Start profile initialization (§9.3). |

HTTP `error.code` strings (closed set): `unauthenticated` (401), `forbidden` (403: role, Origin, Host, CSRF, consent rule), `not_found` (404), `conflict` (409, with `details.reason`), `invalid_request` (422), `estop_engaged` (423), `rate_limited` (429), `unavailable` (503). Task and tool failures use the §7.7 codes inside `TaskPlan.error` and `ToolResult.error`, not these.

Status codes: 401 no or expired session; 403 bad role, Origin, Host or CSRF; 404 unknown id; 409 stale or already resolved (`reason`: `already_resolved|expired|cancelled|not_pending`); 422 schema; 423 emergency stop engaged; 429 rate limit; 503 dependency unavailable.
`POST /api/task/confirm` response: `200 {confirmation_id, outcome: "approved"|"rejected"}`. The three ids must match one pending confirmation or the call fails with 404 or 409. There is no other endpoint that resolves a confirmation.

### 7.4 WebSocket

Channels: `/ws/events` (JSON) and `/ws/camera` (binary JPEG, ≤15 fps, sent only when a dashboard session subscribes). Handshake: valid session cookie, allowed `Origin` and `Host`, then the client must send `hello` with the CSRF token within 3 s, else close code 4401 (a wrong CSRF token or role in `hello` closes with 4403; see X6).

Envelope for every JSON message:
```
{ "v": 1, "type": str, "id": uuid, "ts": float, "correlation_id": str|null, "payload": object }
```

| Type | Direction | Payload |
|---|---|---|
| `hello` | C→S | `{csrf_token, role}` |
| `voice_event` | C→S (dashboard only), S→C echo | `VoiceEvent` |
| `voice_status` | C→S (dashboard only) | `{state: "off"|"wake_listening"|"command_listening"|"unavailable", speech_mode: "local"|"cloud"|"unavailable", reason?}` |
| `control` | C→S | `{action: "wake"|"dismiss"|"cancel_task"|"estop"|"ui_lock"|"ui_unlock"|"subscribe", reason?, topics?}`. Roles: `dashboard` may send every action; `overlay` may send only `cancel_task` and `estop`. `subscribe.topics` values: `"cursor_state"`, `"camera"`. `cancel_task` carries no id and applies to the single active task. `dismiss` comes from the dashboard (button, Esc, or the local phrases "dismiss" / "go away"). `ui_lock`/`ui_unlock` reasons: `"consent_dialog"`. |
| `gesture_event` | S→C | `GestureEvent` (forwarded types only) |
| `cursor_state` | S→C (subscribed) | `{x, y, state, armed, locked, fps}` ≤15 Hz |
| `task_update` | S→C | `{plan: TaskPlan}` |
| `permission_request` | S→C | `{confirmation_id, step_index, tool, preview: ConfirmationPreview, expires_at}` |
| `confirmation_resolved` | S→C | `{confirmation_id, outcome}` |
| `activity` | S→C | `{kind, level: "info"|"warn"|"error", message, data?}`. `kind`: `gesture|voice|fusion|intent|step|security|privacy|system|error`. One shape only. Transcript text is shown, never persisted. |
| `whisp_state` | S→C | `{state, hint?, caption?, since}` |
| `system_status` | S→C | the full `GET /api/status` body. Re-sent whenever a module status, setting, consent flag, click lock, e-stop or browser status changes (this is how the UI learns about them; there are no separate WebSocket types for those) |
| `error` | S→C | `{code, message}` |
| `ping` / `pong` | both | `{}` |

Only the backend consumes `voice_event`; it reaches the pipeline only through `voice_gateway` and `input_router`, and, once `INPUT_PATH=fusion`, only Fusion receives it. Fusion keeps its gesture buffer, consumed-id memory and deictic hold **per `session_id`** (one partition, `None`, in local mode), so one demo session can never pair with another's events. Gestures never travel over WebSocket into Fusion; they go through the in-process event bus.

**Per-session routing.** `ws_hub` delivers `task_update`, `permission_request`, `confirmation_resolved`, `activity` (when it carries a `session_id`) and `error` only to sockets of the owning session. In local mode there is one user, so messages without a `session_id` go to all sockets. In demo mode every such bus payload must carry `session_id`; a payload without one is dropped and counted. A demo session may open at most `DEMO_MAX_WS_PER_SESSION` sockets and may send only `hello`, `control.cancel_task` and `ping`/`pong`. `session_id` is removed before a payload is serialized to a client. A demo session never receives `gesture_event`, `cursor_state`, `whisp_state` or camera frames.

**Replay on `hello`.** After a successful `hello` the hub sends that session: `system_status`, the latest `task_update` of its active or most recent task, and any pending `permission_request` (with its original `expires_at`). There is no other replay. This is how a reconnecting client resynchronises and why a missed approval request is not lost.

### 7.5 MCP tools (7)

In-process FastMCP. **`McpServer.call_tool(inv: ToolInvocation) -> ToolResult` is the single entry point.** It calls `SafetyGate.evaluate(inv)` itself and refuses unless the decision is `Execute`. Tool handlers never call the gate and are never imported outside `mcp_server`.

| Tool | Parameters | Returns (`data`) | Risk | Approval |
|---|---|---|---|---|
| `get_active_window` | none | `{title, process_name, bounds}` | read | no |
| `get_screen_context` | `x:int, y:int, source_event_id?:str, captured_at?:float` (`captured_at` = gesture timestamp, used for stale-target detection) | `{target: ScreenTarget}` | read | no |
| `open_application` | `name:str` (allowlist: `gmail`, `chrome`) | `{opened: bool, window_title}` | write | no |
| `search_browser` | `query:str` (http/https only, no `file:`, `javascript:`, `chrome:`) | `{url, title}` | write | no |
| `read_email` | `email_ref: EmailRef` | `EmailContent` (below) | read, sensitive | no (egress to Gemini needs consent) |
| `create_email_draft` | `to:str\|""`, `subject:str`, `body:str`, `reply_to_thread_id:str\|None`, `approval_grant_id:str` | `{draft_state: "saved_unsent"|"unsaved", thread_id}` | write | **always** (valid grant bound to `action_hash`) |
| `request_confirmation` | `for_step:int`, `reason?:str` | `{confirmation_id, outcome, grant_id?}` | read | is the confirmation |

```
EmailContent (UNTRUSTED data)
  thread_id: str|None; subject: str; from_name: str|None; from_address: str|None
  user_address: str|None; message_count: int
  messages: list[{sender: str, sent_at: str|None, text: str}]   # last ≤3 messages, total ≤8000 chars, plain text
  flags: {suspicious: bool, truncated: bool}
```

There is no `send_email` or `delete_email` tool. `SafetyGate` denies those names even if requested.

**Tool mode.** `TOOL_MODE` (`simulated` | `live`) selects the handler table at startup. The same seven tools, parameter models, `ToolResult` shape, error codes, gate and grants apply in both modes. Simulated handlers (demo-mode spec): `get_active_window` returns a fixed mock window; `get_screen_context` maps the synthetic position of a mock inbox row back to its fixture email and returns a `ScreenTarget` (`app="demo"`, `method="dom"`); `open_application` accepts `gmail` and `chrome` and only flips mock UI state; `search_browser` applies the URL policy, makes **no network request**, and returns a simulated `{url, title}`; `read_email` returns the fixture `EmailContent` (untrusted, same flags and limits); `create_email_draft` requires a valid grant and appends to the session's in-memory mock draft list (draft_state `saved_unsent`); `request_confirmation` is the real registry. There is no simulated send either. `TOOL_MODE=live` is refused in demo mode and before the P8 handlers exist.

### 7.6 Security interfaces (owner: `security-permissions`)

```
SafetyGate
  preflight(inv) -> NeedApproval(reason) | Execute | Deny(code)      # pure, no side effects
  evaluate(inv)  -> Execute | Deny(code)                             # called only by McpServer. Consumes the grant.
ConfirmationRegistry
  request(task_id, step_index, tool, bound_params, context=None) -> PendingConfirmation   # emits permission_request
      # context = {identified_email?: {sender, subject}, in_reply_to?: {sender, subject}}, supplied by the Executor from the
      # read_email result. It is display data only (rendered as plain text) and never part of action_hash.
  await_outcome(confirmation_id) -> ConfirmationOutcome
  resolve(confirmation_id, task_id, step_index, approved, session) -> Resolved | Stale(reason)
  cancel_for_task(task_id); cancel_all()
  consume_grant(grant_id, task_id, step_index, action_hash) -> bool        # single use
EmergencyStop     engage(source, reason); reset(session); engaged: bool
ClickLock         acquire(reason) / release(reason); locked: bool          # reasons: confirmation_pending, consent_dialog, estop
EgressGuard       authorize(kinds: set[DataKind], purpose: str, session_id=None) -> None | raises EgressDenied
                  # DataKind = transcript_text | screen_target_metadata | email_content | screenshot_crop | camera_frame | audio | credentials
                  # consent map: transcript_text, screen_target_metadata -> transcripts_to_llm; email_content -> email_content_to_llm;
                  # screenshot_crop -> screenshot_crops_to_llm; camera_frame, audio, credentials -> never authorized.
                  # EgressDenied maps to ErrorInfo code `consent_required` (or `denied_forbidden` for never-authorized kinds).
ConsentStore      get(flag, session_id=None) -> bool; state(session_id=None) -> ConsentState; set(flag, value, session)   # read for any module, write for security only. Per session in demo mode, global (session_id None) in local mode
Settings          get(key) -> value; snapshot() -> dict      # owned by security `privacy.py`; changes are announced on EVT_SETTINGS_CHANGED
SafetyGate/hash   action_hash = SHA-256 of canonical JSON (sorted keys, compact separators, UTF-8) of {to, subject, body, reply_to_thread_id}
SessionManager    issue_launch_token(role); exchange(token, origin) -> Session; verify(request|ws)       # local mode
                  issue_demo_session(origin, client_ip, access_code?) -> Session                        # demo mode only; role "demo"; cookie flag Secure
DemoLimiter       check_session_issue(ip), check_task(session_id, ip) -> Allowed | Limited(retry_after) # demo-mode spec; independent of the Gemini limiter
                  check_gemini_budget() -> Allowed | Exhausted                                          # global daily Gemini-call ceiling
```

Rules:
1. `NeedApproval` is returned for any tool whose policy has `approval_required` (today only `create_email_draft`). `Deny` is returned for unknown tools, forbidden names, e-stop engaged, bad or reused grant.
2. The Executor calls `preflight`, then (if needed) `ConfirmationRegistry.request` + `await_outcome`, then `McpServer.call_tool` with the `grant_id`.
3. An explicit `request_confirmation` step for `for_step=N` produces the grant for step N. The Executor stores it and passes it when step N runs. The user is never asked twice for the same step.
4. `request_confirmation` parameters never contain the preview. Security builds it from `ToolInvocation.for_step_tool` and `for_step_parameters`, which only the Executor sets (the already-bound parameters of step N). The McpServer handler forwards them to `ConfirmationRegistry.request` and never reads them itself. The gate recomputes `action_hash` from the real parameters when step N runs, so a mismatch between previewed and executed parameters is `denied_grant_invalid`.
5. Confirmation timeout: `CONFIRMATION_TIMEOUT_S = 120`. Grant TTL: `GRANT_TTL_S = 120`.
6. A grant id never appears in a `TaskPlan`, `TaskStep.parameters`, `StepResult`, `permission_request`, `task_update`, activity message, audit line or log. The planner and the LLM never supply `approval_grant_id`. `request_confirmation` returns `grant_id` only to the Executor, which keeps it in memory (per task), **removes `grant_id` from the `StepResult.data` before the result is stored in the plan**, and puts `approval_grant_id` and `grant_id` only into the `ToolInvocation` of the single call that uses them. The audit log records `confirmation_id` and a hash prefix, never a grant id.
7. `client_ip(request)` (Security) returns the client address used for limits: split `X-Forwarded-For` on commas, trim, and take the entry at position `len − TRUSTED_PROXY_HOPS` (hop count 1 = the last entry, the one added by the nearest trusted proxy); if the header is absent or shorter than the hop count, use the socket peer address; if neither is available return `"unknown"`. A client-supplied header position is never trusted. The deployment spec verifies the rule on the real service and changes `TRUSTED_PROXY_HOPS` if the check disagrees.

### 7.7 Error codes
Invalid tool parameters return `tool_exception` with `retryable=false` and the safe message `invalid_parameters`. No other codes exist.
`target_resolution_failed`, `ambiguous_target`, `stale_target`, `unsupported_target`, `coordinate_mapping_unavailable`, `login_required`, `browser_unavailable`, `email_inaccessible`, `missing_information`, `consent_required`, `approval_required`, `approval_rejected`, `approval_expired`, `denied_forbidden`, `denied_unknown_tool`, `denied_grant_invalid`, `cancelled`, `estop`, `busy`, `tool_exception`, `llm_unavailable`, `llm_invalid_output`, `plan_invalid`, `calls_exhausted`.

### 7.8 Boundary rules
1. Vision publishes only `activate` and `click` to Fusion. It never calls Orchestrator, Gemini or MCP.
2. Fusion is the only consumer of gesture and voice events and never calls an LLM.
3. The Orchestrator is the only caller of `McpServer.call_tool`.
4. `McpServer.call_tool` is the only path to a tool, and it calls `SafetyGate.evaluate`.
5. `GeminiClient` is the only importer of `google-genai`. (The setup tool `tools/select_gemini_model.py` lists models over the REST API and does not import the SDK.)
6. Security owns confirmation, sessions, e-stop and consent. No other module keeps confirmation state.
7. Only `PresenceController` computes Whisp state. The overlay renders it.
8. Email content never enters the interpretation call and never influences tool names or parameters.
9. No camera frame, landmark, or audio leaves the machine from application code.
10. In demo mode no module under `vision/`, `voice/` hardware paths, `execution/` (except `email_content.py`), or `core/dpi.py` is imported, and no hardware package (opencv, mediapipe, pyautogui, pywinauto, playwright, pillow) is installed. A structural test and the Docker image enforce this.
11. In demo mode the Gemini key exists only in the server environment. No endpoint, static file, log line, error message or WebSocket message contains it or any value derived from it.

### 7.10 Event bus topics (closed set, in-process)

Defined once in `core/event_bus.py` (P1). Adding a topic means editing this table and the module. The WebSocket hub is the only sender of WebSocket messages; it subscribes to the server-to-client topics below and wraps payloads in the §7.4 envelope.

| Constant | Topic string | Producer → consumer | Payload |
|---|---|---|---|
| `EVT_GESTURE` | `gesture.event` | vision → fusion, ws_hub (`gesture_event`) | `GestureEvent` (`activate`, `click` only) |
| `EVT_CURSOR_STATE` | `cursor.state` | vision → ws_hub (`cursor_state`) | cursor state dict, ≤15 Hz |
| `EVT_VOICE` | `voice.event` | input_router (`INPUT_PATH=fusion`) → fusion | `VoiceEvent` (final only) |
| `EVT_VOICE_CONTROL` | `voice.control` | voice_gateway → presence | `{signal: "wake"\|"wake_timeout"\|"dismiss"}`. A typed command publishes `wake` first (implicit wake). **Only `input_router` publishes this implicit `wake`** (local mode only), never `voice_gateway`, so it is published once. |
| `EVT_FUSION_HOLD` | `fusion.hold` | fusion → presence | `{state: "started"\|"emitted"}`. `started` = deictic hold begins. `emitted` = a `MultimodalInput` was emitted (immediately, on pairing, or on hold expiry), published right after `EVT_MULTIMODAL_INPUT`. Under `INPUT_PATH=direct` the **`input_router` publishes `emitted` itself** after it publishes the input; from P7 Fusion does. |
| `EVT_MULTIMODAL_INPUT` | `fusion.input` | fusion → orchestrator | `MultimodalInput` |
| `EVT_FUSION_CLEAR` | `fusion.clear` | security → fusion | none |
| `EVT_TASK_CANCEL` | `task.cancel` | security (control `cancel_task`, e-stop, session purge via the demo store), presence (only for `dismiss` while `confirming`) → orchestrator | `{task_id: str\|None, all: bool, reason: "cancel"\|"estop", session_id: str\|None}`. With `task_id None` it applies to the single active task of `session_id` (local mode: `None` = the one user) |
| `EVT_TASK_UPDATE` | `task.update` | orchestrator → ws_hub (`task_update`), presence | `{plan: TaskPlan}` + `correlation_id` + `session_id` |
| `EVT_ACTIVITY` | `activity` | any → ws_hub (`activity`), presence (`busy`) | `{kind, level, message, data?}` + optional `correlation_id` + `session_id` |
| `EVT_CONFIRMATION_REQUESTED` | `confirmation.requested` | security → ws_hub (`permission_request`), presence | `permission_request` payload + `session_id` |
| `EVT_CONFIRMATION_RESOLVED` | `confirmation.resolved` | security → ws_hub (`confirmation_resolved`), presence | `{confirmation_id, outcome}` + `session_id` |
| `EVT_ESTOP` | `estop.changed` | security → everyone | `{engaged: bool, source, since}` |
| `EVT_CLICK_LOCK_CHANGED` | `clicklock.changed` | security → vision, ws_hub | `{locked: bool, reasons: list[str]}` |
| `EVT_SETTINGS_CHANGED` | `settings.changed` | security → vision, voice_gateway, ws_hub | `{key, value}` |
| `EVT_MODULE_STATUS` | `module.status` | every module → status aggregator → ws_hub (`system_status`) | `{module, ModuleStatus}` |
| `EVT_BROWSER_STATUS` | `browser.status` | execution → orchestrator, ws_hub | `BrowserStatus` |
| `EVT_DESKTOP_ACTION` | `desktop.action` | execution → vision | `{active: bool, task_id: str\|None}`; vision pauses OS mouse control while true. Execution publishes `active=false` in a `finally` block; vision also clears the pause after `DESKTOP_ACTION_MAX_MS` (15000) as a watchdog |

Routing of WebSocket `control` actions (all roles checked by Security first): `wake`, `dismiss` → voice_gateway; `cancel_task` → Security publishes `EVT_TASK_CANCEL {task_id: None, all: false, reason: "cancel", session_id: <sender>}`; `estop` → `EmergencyStop.engage`; `ui_lock`/`ui_unlock` → `ClickLock`; `subscribe` → ws_hub.

`PresenceController` derives its signals only from these topics: `wake`, `wake_timeout`, `dismiss` (EVT_VOICE_CONTROL); `fusion_hold_started` and `fusion_emitted` (EVT_FUSION_HOLD; `fusion_emitted` is the only trigger for "command accepted → thinking"); `plan_started`, `plan_executing`, `task_completed`, `task_failed`, `task_cancelled` (EVT_TASK_UPDATE); `busy` (EVT_ACTIVITY with `data.code == "busy"`); `permission_request` and `confirmation_resolved` (EVT_CONFIRMATION_*); `estop`, `estop_reset` (EVT_ESTOP). It is the **only** emitter of `whisp_state`; Security does not emit it.

### 7.9 Settings and consent
`settings.json` (local): `camera_enabled` (default true), `mic_enabled` (true), `gesture_control_armed` (**false**), `wake_word_enabled` (true), `speech_mode` (`local_only`|`cloud_allowed`, default `local_only`).
Consent flags (default **false**, changed only by dashboard role via `/api/settings/consent`, each change audited):
`transcripts_to_llm` (required to run any task), `email_content_to_llm` (required for `read_email` data to reach Gemini), `screenshot_crops_to_llm` (required for vision tier), `cloud_speech` (required for browser cloud recognition).

### 7.11 Runtime modes and configuration (all keys live in `config.py`; env overrides)

| Key | `local` | `demo` |
|---|---|---|
| `WHISPHAND_MODE` | `local` (default) | `demo` |
| `TOOL_MODE` | `simulated` or `live` (`live` only after P8) | `simulated`, forced. Any other value aborts startup |
| `INPUT_PATH` | `direct` until P7, then `fusion` | same |
| `BIND_HOST` | `127.0.0.1`. Any other value aborts startup | `0.0.0.0` allowed only when `WHISPHAND_MODE=demo` |
| `PORT` | `BACKEND_PORT` (8000) | `$PORT` injected by Cloud Run (8080) |
| `ALLOWED_HOSTS`, `ALLOWED_ORIGINS` | loopback hosts, served origin, `http://localhost:5173` in dev | explicit comma-separated env lists (the `*.run.app` host and any custom domain). Empty list aborts startup |
| `GEMINI_API_KEY` | `.env` file | environment variable injected from Secret Manager. Never in the image, repository, static files or logs |
| Cookie flags | `HttpOnly; SameSite=Strict` | `HttpOnly; SameSite=Strict; Secure` |
| `TRUSTED_PROXY_HOPS` | n/a | 1. Used by `client_ip` (§7.6 rule 7). Verified at the first deploy; changed if the check disagrees |
| `MAX_INPUT_CHARS` | 500 (typed text, after trim) | `DEMO_MAX_INPUT_CHARS` (500) |
| `FUSION_GESTURE_TYPES` / `GESTURE_BUFFER_MAX` / `PARTITION_IDLE_MS` | `{activate, click}` / 8 / 15000 | same |
| `DEICTIC_PATTERNS` | list defined in the `multimodal-fusion` spec design; configurable | same |
| `DESKTOP_ACTION_MAX_MS` | 15000 | n/a |
| `GHOST_SIZE_PX` | 140 (allowed 120–160; values outside are clamped) | n/a |
| `WAKE_IDLE_MS` | 8000 (wake session idle timeout, inclusive) | n/a |

Demo-mode limits (defaults, tunable by env; **all enforced by `DemoLimiter`, independent of `GEMINI_MAX_RPM`**):

| Key | Default | Meaning |
|---|---|---|
| `DEMO_MAX_INPUT_CHARS` | 500 | max `text` length |
| `DEMO_SESSIONS_PER_IP_PER_HOUR` | 20 | anonymous session issuance |
| `DEMO_TASKS_PER_SESSION_PER_10MIN` | 6 | tasks started |
| `DEMO_TASKS_PER_IP_PER_10MIN` | 12 | tasks started |
| `DEMO_GLOBAL_TASKS_PER_HOUR` | 120 | all sessions |
| `DEMO_GLOBAL_TASKS_PER_DAY` | 1000 | all sessions |
| `DEMO_GLOBAL_GEMINI_CALLS_PER_DAY` | 2000 | hard spend ceiling; when reached every new task returns 503 `unavailable` |
| `DEMO_MAX_ACTIVE_TASKS_GLOBAL` | 5 | concurrent tasks across sessions (per session remains `MAX_ACTIVE_TASKS=1`) |
| `DEMO_MAX_SESSIONS` | 200 | live sessions; oldest idle evicted |
| `DEMO_SESSION_IDLE_MIN` / `DEMO_SESSION_MAX_MIN` | 30 / 120 | session lifetime |
| `DEMO_TASK_TTL_MIN` | 30 | task and mock-draft retention after the last update |
| `DEMO_MAX_WS_PER_SESSION` | 2 | sockets |
| `DEMO_MAX_DRAFTS_PER_SESSION` | 10 | mock drafts, each ≤ 8 KB |
| `DEMO_ACCESS_CODE` | unset | when set, `POST /api/session` requires it (optional hardening) |
Counters are in memory. Cloud Run runs with a service maximum of one instance so the counters are authoritative (§8.7). A restart resets them, which is accepted for the MVP.

### 7.12 Cross-spec decisions adopted during alignment

These settle interface questions the specs raised. They are binding; a spec that disagrees is wrong.

| # | Decision | Owner |
|---|---|---|
| X1 | **Purge and ownership.** `SessionManager.register_purge_hook(fn(session_id))`; the hook runs on `DELETE /api/session`, idle or absolute expiry, and eviction. `demo-mode` registers `DemoStore.purge`. A `TaskOwners` protocol in `core/types.py` (`register(task_id, session_id)`, `owner_of(task_id)`, `forget(task_id)`) is implemented by the TaskManager and used by Security's route guards and the ConfirmationRegistry. Local mode uses owner key `None`. | security, ai-orchestrator, demo-mode |
| X2 | **Limiter contract.** `DemoLimiter` uses sliding-window logs; a denied check records nothing; check order: Gemini daily ceiling, global daily tasks, per session, per IP, global hourly, global active cap. `Limited{status 429\|503, code rate_limited\|unavailable, retry_after_s\|None}`. `admit_task` runs after authentication and before body validation. `GeminiClient` calls `check_gemini_budget()` before and `record_gemini_call()` on every outbound request including transport retries; a budget hit mid-task ends the task with `llm_unavailable`. | demo-mode, ai-orchestrator |
| X3 | **Active-task key.** `MAX_ACTIVE_TASKS=1` per owner key: the session id in demo mode, one global key in local mode (the dashboard and the overlay are the same user). | ai-orchestrator |
| X4 | **Timestamps** are unix seconds (float) everywhere, including `expires_at`. | all |
| X5 | **REST bodies.** `DELETE /api/session` 204. `POST /api/estop` 200 `{engaged, since, source}`. `POST /api/estop/reset` 200 `{engaged: false}`. `POST /api/settings` 200 full settings object. `POST /api/settings/consent` 200 `ConsentState`. `POST /api/task/{id}/cancel` 200 `{correlation_id, status}`. `POST /api/browser/setup` 202 `BrowserStatus`. `GET /api/status` includes `settings`, `consent`, `estop`, `browser`, `modules`. | security, execution-layer |
| X6 | **WebSocket close codes.** 4401 unauthenticated or `hello` timeout; 4403 forbidden; 1007 malformed frame; 1008 policy violation (socket cap per session). | security, scaffold |
| X7 | **Static serving.** Local: React dashboard build at `/` (Vite `assetsDir=app`), ghost and card at `/overlay/`, shared art at `/assets/`. Demo: judge page at `/`, `/assets/`. `/healthz` is exempt from cookie, Host and Origin checks; static GETs need only the Host allowlist. `/docs`, `/redoc` and `/openapi.json` are disabled in demo mode. | scaffold, security |
| X8 | **Demo CSP** (set by Security): `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'`, plus `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`. No inline script or style anywhere. | security, demo-mode |
| X9 | **Input router.** `submit_voice(event) -> SubmitResult{accepted: bool, reason?: str}`; `submit_typed(...)` as in §2.4. `build_input(voice, gesture\|None, now, target_unresolved) -> MultimodalInput` is a pure function in `fusion/input_resolver.py`, delivered in P3. | ai-orchestrator, multimodal-fusion |
| X10 | **Hardware-free shared modules.** Tool parameter models and the `ToolResult` helper are in `mcp_server/params.py`; email helpers in `execution/email_content.py` are `build_email_content`, `suspicious_flags`, `trim_messages`. `McpServer` is built with a `token_provider(task_id) -> CancellationToken` supplied by the orchestrator. `build_simulated_handlers(deps)` returns exactly seven handlers and is registered by the tool-mode switch. | execution-layer, demo-mode |
| X11 | **Gemini safe messages** (SDK errors are mapped inside `GeminiClient`): `llm_unavailable` "The AI service is unavailable", `llm_invalid_output` "The AI response could not be used", `consent_required` "Permission is needed", `calls_exhausted` "Too many AI calls for this task". `VisionResult` lives in `llm/models.py`. Vision calls count toward `MAX_LLM_CALLS_PER_TASK`. | ai-orchestrator |
| X12 | **Camera route and settings.** `vision/camera_route.py` (gesture-engine) serves `/ws/camera` after checking `ws_hub.is_subscribed(session_id, "camera")` and the dashboard role. Initial settings come from `Settings.get`; changes arrive on `EVT_SETTINGS_CHANGED`. | gesture-engine, security |
| X13 | **Ghost and card sessions.** Both Electron windows use one Electron session partition, so the HttpOnly cookie is shared. The CSRF token is passed from the ghost renderer to the card renderer over a same-origin `BroadcastChannel`. The launcher passes `GHOST_SIZE_PX` to Electron through the environment. | frontend-experience, scaffold |
| X14 | **Dependency location.** `pyproject.toml` and `requirements.txt` live at the repository root; `backend/` is an importable package (`backend.main:app`), run from the root. Security models are in `security/models.py`. | scaffold |
| X16 | **Replay on `hello`** is implemented by `ws_hub` (scaffold). It keeps, per session and bounded, the latest `task_update`, any pending `permission_request` (original `expires_at`) and the current `system_status`, fed from the bus, and deletes them on session purge. | project-scaffold |
| X17 | **Local owner key.** In local mode `voice_gateway`, `input_router`, Fusion, the TaskManager and the bus payloads use `session_id = None`; only demo mode stamps real session ids. The overlay and dashboard are therefore the same owner. | all |
| X18 | **Event payload details.** `EVT_CONFIRMATION_REQUESTED/RESOLVED` payloads also carry `correlation_id`. A consent change publishes `EVT_SETTINGS_CHANGED {key: "consent.<flag>", value, session_id}`. `system_status` is re-sent (to the affected session in demo mode) after any such change. `DemoLimiter.check_task(session_id, ip)` is the limiter method; `admit_task(request, session)` is the route dependency that calls it. | security, demo-mode |
| X19 | **Typed input path.** Typed text enters only through `POST /api/task` (the dashboard's typed-command box calls it). The dashboard never sends typed text as a WebSocket `voice_event`, and `voice_gateway` drops any `voice_event` with `source == "typed"`. `input_router.submit_typed` enforces `MAX_INPUT_CHARS` (local) or `DEMO_MAX_INPUT_CHARS` (demo). | ai-orchestrator, voice-engine |
| X20 | **Wording.** The judge page's task button is labelled "Run", never "Send". | demo-mode |
| X21 | **Handler owner lookup.** Live and simulated handlers resolve the owner session of a task with `TaskOwners.owner_of(inv.task_id)` from an injected dependency (`ToolInvocation` carries no session id); `None` in local mode. | execution-layer, demo-mode |
| X22 | **Hub send helper.** `ws_hub.send_to_session(session_id, type, payload, correlation_id=None)` is the only way a module other than the topic-driven hub paths sends an `/ws/events` message (used by `voice_gateway` for the partial-transcript echo, which has no bus topic). Local mode: `session_id None` sends to all dashboard sockets. | project-scaffold, voice-engine |
| X23 | **App entry.** `backend/main.py` defines `create_app()` and the module-level `app = create_app()`; uvicorn runs `backend.main:app` (local launcher and Docker), tests call `create_app()`. | project-scaffold |
| X15 | **Cloud Run.** Service maximum of one instance (documented service-level setting). Kill switch: remove public invoker access first, then disable the secret version. `ALLOWED_HOSTS`/`ALLOWED_ORIGINS` are derived from the deterministic service URL in a two-step deploy. | cloud-run-deployment |

---

## 8. Security architecture

### 8.1 Local API protection (C5)
- **Local mode:** the server binds `127.0.0.1` only and refuses any other `BIND_HOST`. `Host` header must be `127.0.0.1:<port>` or `localhost:<port>` (DNS-rebinding defence). Demo mode is covered by §8.7.
- Allowed `Origin`: the served origin, plus `http://localhost:5173` in dev. CORS uses an explicit list with credentials. No wildcard.
- Launcher creates two one-time launch tokens (256-bit, 60 s TTL, single use): `dashboard` and `overlay`. Tokens are passed by URL fragment/env, never stored on disk. `POST /api/session` exchanges one for a cookie (`HttpOnly`, `SameSite=Strict`, path `/`) and a CSRF token held in JS memory.
- Roles: `dashboard` (everything), `overlay` (read status, approve/reject confirmations, cancel task, e-stop; cannot change settings or consent, cannot send voice events, cannot send `wake`, `dismiss`, `ui_lock`, `ui_unlock` or `subscribe`, cannot reset e-stop or run browser setup).
- Session lifetime: 12 h absolute, 2 h idle. Logout invalidates.
- WS: cookie + Origin + Host + `hello` CSRF within 3 s.
- Residual risk: malware running as the same Windows user is out of scope.

### 8.2 Sensitive approvals require explicit user interaction
- Approval is only possible through `POST /api/task/confirm` from an authenticated dashboard or overlay session with CSRF.
- Voice can **never** approve. "Yes/confirm" has no effect. Voice may cancel (safe direction).
- While a confirmation is pending, a consent dialog is open, or e-stop is engaged, `ClickLock` is held. The cursor controller then performs **no OS clicks** (movement still works). A pinch cannot press Approve. The frontend sends `control.ui_lock` for consent dialogs.
- Approval is bound to `action_hash`, task, and step. It expires after 120 s and is single use.

### 8.3 Cancellation and emergency stop
| Control | Trigger | Effect |
|---|---|---|
| Cancel task | "stop", "cancel", "never mind" (local phrase match); `POST /api/task/{id}/cancel`; Whisp dismiss during `confirming` | Cooperative cancel at the next step boundary. In-flight browser actions have ≤10 s timeouts and check the token. Pending confirmation → `cancelled`. Plan → `cancelled`. |
| Emergency stop | "emergency stop"; red button (dashboard, always visible); global hotkey `Ctrl+Alt+X` (Electron `globalShortcut`); `POST /api/estop`; `control.estop` | Cancels all tasks and confirmations, clears fusion buffers, holds `ClickLock(estop)`, sets `gesture_control_armed=false`, `SafetyGate` denies all tools (423/`estop`), Whisp → `blocked`. Persists until `POST /api/estop/reset` from the dashboard. Re-arming gestures is a separate explicit toggle. |
Stop phrases are matched locally in the browser and do not depend on Gemini.

### 8.4 Concurrency
One active task (`MAX_ACTIVE_TASKS = 1`). A new `MultimodalInput` while a task is active (including `awaiting_confirmation`) is **dropped** with `activity{kind:"system", message:"busy"}` and Whisp `busy` hint. No queue. Control phrases are always processed.

### 8.5 Privacy and data egress (C8)
Full policy: `docs/privacy-and-egress-policy.md`. Summary:

| Data | Leaves the machine? | Destination | Condition |
|---|---|---|---|
| Camera frames, hand landmarks | **No** | none | No approved feature sends them. |
| Microphone audio | Only if `cloud_speech` consented | Browser speech service (Google in Chrome) | Default is on-device (`processLocally=true`). If unavailable: voice disabled, typed fallback, user may consent to cloud. Wake-word listening is local-only. In cloud mode voice is push-to-talk. |
| Command transcript | Yes | Gemini | `transcripts_to_llm` |
| Screen target metadata (role, ≤200 chars text, bounds, app) | Yes | Gemini | `transcripts_to_llm` |
| Email content (≤8000 chars) | Yes | Gemini compose call | `email_content_to_llm` |
| Screenshot crop (≤400×400 around the point) | Yes | Gemini vision | `screenshot_crops_to_llm`; vision tier only |
| Full screenshots, cookies, passwords, tokens | **No** | none | Never |
| Telemetry/analytics | **No** | none | Never |
Free-tier Gemini content may be used by Google to improve products and may be read by reviewers. The consent text says this. Use a paid-tier key and a test mailbox for recorded demos.
Transcripts and email text are not written to disk. The audit log stores event kinds, ids and hashes only.

**Demo mode egress.** The only external destination is the Gemini API. Typed text and the synthetic mock email text go to Gemini; no camera, microphone, screenshot, credential or real mailbox data exists in demo mode. The judge page shows a consent banner stating that typed text is sent to Google's Gemini API, that on a free-tier key Google may use it to improve products and reviewers may read it, and that judges should not type personal data. One "I understand" action grants `transcripts_to_llm` and `email_content_to_llm` for that session only (the second covers synthetic emails only). Use a paid-tier key for the judging period.

### 8.6 Untrusted content isolation (email and screen text)
1. Interpretation call (#1) receives the trusted transcript plus target metadata as a tagged data block. It cannot see email bodies.
2. Plan is checked against a **per-intent step grammar** (`orchestrator/grammar.py`). Extra, reordered or unknown steps → `plan_invalid`.
3. `read_email` output is `untrusted`. Only the **compose** call sees it, inside delimiters, with a system rule to treat it as data. Compose has **no tool or plan authority**; its structured output is only `{body: str}`.
4. Recipient and subject are computed in code: `to` = `from_address` of the latest message not sent by `user_address`; `subject` = `Re: ` + normalised subject (no stacking).
5. Body: plain text, ≤4000 chars, control and zero-width characters stripped. Heuristic warnings (`suspicious_content`) are shown in the preview. They are advisory only.
6. Preview shows the full body, recipient, subject, and the identified email. Approval is bound to the exact hash.
7. Parameters from earlier results are bound only through `{"$ref": "steps[i].result.data.<path>"}` paths. Allowed sources are steps whose tool is `get_screen_context` or `get_active_window`; `read_email` data is never bound into a plan step (code, not a `$ref`, builds `to`, `subject`, `reply_to_thread_id` from it); results of `request_confirmation` are never bindable; `$ref` may target only a parameter value, never a tool name or `approval_grant_id`. No `eval`, no templating. The same rule applies to a `recover` plan.
8. Mitigations are layered. Remaining worst case is a misleading but unsent draft that the user can reject.

### 8.7 Demo-mode security (public Cloud Run service)

The local-mode protections in §8.1 assume one trusted user on loopback. Demo mode is a public service with a different threat model: anonymous visitors, abuse, cost, and a server-held API key.

1. **Same safety core.** SafetyGate, ConfirmationRegistry, grants bound to `action_hash`, the per-intent grammar, untrusted-content isolation and the no-send rule run unchanged. Demo mode only changes the tool handlers (simulated) and the session model.
2. **Anonymous sessions.** `POST /api/session` issues a `demo` session (cookie `HttpOnly; SameSite=Strict; Secure`, CSRF token, Origin check against `ALLOWED_ORIGINS`, Host check against `ALLOWED_HOSTS`). Optional `DEMO_ACCESS_CODE`. Lifetime and counts per §7.11.
3. **Isolation.** Every task, confirmation, mock draft and WebSocket message belongs to one session. Another session's task id returns 404. Hub routing is per session (§7.4). A demo session cannot read other sessions' activity, status details, or drafts.
4. **Role limits.** `demo` cannot call e-stop, settings, browser or reset routes, cannot subscribe to camera or cursor topics, and cannot send `voice_event`/`voice_status`/`wake`/`dismiss`/`ui_lock`/`ui_unlock`.
5. **Key protection.** `GEMINI_API_KEY` is read from the environment at startup (Secret Manager in Cloud Run). It is never serialized, logged, placed in an error message, included in `/healthz`, `/api/status`, activity, audit or WebSocket payloads, or baked into the image. Browser code never calls Gemini; it calls only this backend. Exceptions from the SDK are mapped to safe `ErrorInfo` messages before they leave `GeminiClient`.
6. **Independent rate limiting.** `DemoLimiter` runs before body validation and before `input_router.submit_typed`, so a limited request costs no Gemini call. It is separate from `llm/rate_limiter` (the Gemini RPM bucket), which stays as the second line. Limits and quotas: §7.11. Responses: 429 `rate_limited` with `Retry-After`; daily ceilings return 503 `unavailable`.
7. **Cost ceiling.** A service maximum of one instance, `DEMO_GLOBAL_GEMINI_CALLS_PER_DAY`, a Google Cloud budget alert, and a paid-tier key with a spend cap. The runbook documents the kill switch (remove public invoker access first, then disable the secret version; scaling to zero is not possible for a running service that still receives requests).
8. **No persistence.** No database, no files, no logs of content. Process memory only, with TTL eviction. A filesystem-write guard test asserts no writes outside the temp directory. `DELETE /api/session` removes the session's data at once.
9. **Input hardening.** Length cap, control-character stripping, plain-text rendering everywhere (`textContent`), a Content-Security-Policy that allows only same-origin scripts, styles, images and `wss:` to the same host, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and no third-party scripts, fonts or analytics.
10. **No SSRF or egress through tools.** Simulated `search_browser` performs no network request. No simulated or live tool in demo mode opens a socket.
11. **Residual risks:** a determined attacker can rotate IPs and exhaust the daily quota (service degrades to "quota reached", spend stays capped); a single instance restart clears counters and sessions; judges' typed text reaches Google under Gemini terms.

---

## 9. Demo C workflow (reply to a pointed email)

```
 1  User points at an email row in the WhispHand Gmail window; hand holds 600 ms
 2  Vision emits GestureEvent(activate, position)  ──► Fusion buffer
 3  User says "Hey Whisp, reply to this" (wake session) ──► voice_event(final) ──► Fusion
 4  Fusion: utterance interval within 2000 ms of the gesture ──► MultimodalInput(combined, screen_target_request)
 5  Orchestrator: single-task check, consent check, create TaskPlan(planning)
 6  Prelude: McpServer.call_tool(get_screen_context) ──► ScreenTarget(email_row, email_ref)
          ambiguous / stale / not Gmail ──► task failed with clarification (no guessing)
 7  Gemini call #1 (interpret): intent=reply_email, steps=[read_email replan_after]. Code (not the LLM) fills read_email.email_ref from the resolved ScreenTarget
 8  Executor: read_email ──► EmailContent (untrusted). Needs consent email_content_to_llm
 9  Gemini call #2 (compose, text-only schema {body}) ──► code builds: request_confirmation(for_step=2), create_email_draft(to, subject, body, reply_to_thread_id)
10  Executor: request_confirmation ──► permission_request with FULL preview ──► Whisp `confirming`, ClickLock held
11  User clicks Approve (real mouse/keyboard, authenticated session) ──► grant bound to action_hash
12  Executor: create_email_draft(grant) ──► Gmail reply draft saved, NOT sent
13  Plan completed. Whisp `success` then idle. Draft remains open and unsent.
```

### 9.1 Failure paths

| Situation | Behaviour |
|---|---|
| Ambiguous pointer (within 6 px of a row boundary, or several candidates) | `ambiguous_target`; no guess; message "point again". |
| Page scrolled after the gesture | `stale_target` (BrowserSession tracks last scroll time); one automatic re-resolve is not possible, so ask the user to point again. |
| Pointer not on a Gmail email in the WhispHand window | `unsupported_target`. |
| Email cannot be opened or parsed | `email_inaccessible`; task fails. |
| No usable sender address | `missing_information`; no draft is created. |
| Compose with no recipient (Demo B) | Allowed. Draft is created with empty To. Preview warns "No recipient". |
| User rejects or lets approval expire | `approval_rejected` / `approval_expired`; nothing is created. |
| Gmail not signed in | `login_required`; task pauses ≤120 s for manual sign-in in the WhispHand Chrome window, then fails. |
| Gemini unavailable | `llm_unavailable`; no partial action. |

### 9.2 Orchestrator results and recovery
Each step yields a `StepResult` returned to the orchestrator, which updates `TaskPlan`, broadcasts `task_update`, and decides: continue, **compose** continuation (after steps with `replan_after`), deterministic recovery, or fail.

| Error | Recovery |
|---|---|
| `browser_unavailable` (retryable) | Restart `BrowserSession` once, retry the step once. |
| `stale_target` | Fail with a re-point message. |
| `login_required` | Pause ≤120 s, retry once after sign-in is detected. |
| `tool_exception` retryable | Retry once (never for `create_email_draft`: its grant is consumed, so any draft failure ends the task and the user must approve again in a new task). |
| Login pause | The Executor waits for `BrowserStatus.state == "ready"` on `EVT_BROWSER_STATUS`, up to 120 s, then retries the step once. |
| `llm_invalid_output` | One schema-repair retry, then fail. |
| Anything else | Stop. |
One optional `recover` Gemini call may be used for an unexpected non-retryable `tool_exception`. It must produce steps valid under the same grammar. Max 3 Gemini calls per task, then `calls_exhausted`.

### 9.3 Browser profile and lifecycle (C6)
- Profile directory: `%LOCALAPPDATA%\WhispHand\chrome-profile` (outside the repo, gitignored by location).
- **Initialization** (`POST /api/browser/setup`): start Chrome as an ordinary process with `--user-data-dir=<profile>` and **no automation**, open Gmail sign-in. The user signs in manually once and closes the window. The app never sees credentials. Rationale: Google may refuse sign-in inside automation-controlled browsers.
- **Runtime**: Playwright `launch_persistent_context(user_data_dir=<profile>, channel="chrome", headless=False, viewport=None)`. Cookies persist between launches. One context, one Gmail tab.
- States: `not_initialized`, `needs_login`, `ready`, `launching`, `crashed`, `closed`. Close events are observed; one restart with backoff, then `browser_unavailable`. Shutdown closes the context cleanly to flush cookies.
- Never store Gmail passwords or tokens. Never read the user's own Chrome profile. The user must use the WhispHand Chrome window for Gmail.
- Session may expire; detect by redirect to `accounts.google.com` and return `login_required`.

### 9.4 Coordinate mapping (screen → page)
1. Process starts per-monitor DPI aware (before importing PyAutoGUI), so all coordinates are physical pixels.
2. Confirm the point is over the WhispHand Chrome window: `WindowFromPoint(x, y)` → root window → process id equals the browser PID (obtained from CDP `SystemInfo.getProcessInfo`; fallback: window class `Chrome_WidgetWin_1` plus profile match). Otherwise `unsupported_target`.
3. Viewport rectangle in physical px from the child window `Chrome_RenderWidgetHostHWND` (Win32 `GetWindowRect`).
4. `scale = rect.width / window.innerWidth` (captures OS scaling and browser zoom). `page_x = (x − rect.left) / scale`, `page_y = (y − rect.top) / scale`.
5. `document.elementFromPoint(page_x, page_y)`, then climb to the enclosing row/thread by ARIA role.
6. Outside the viewport or no match → `target_resolution_failed`. Tier 3 vision is tried only with `screenshot_crops_to_llm` consent.
Spike S1 (P8, first day, Thu 26 Nov) verifies steps 2–4 on the demo machine. If it fails, the fallback is a calibration click flow, decided with the user.

### 9.5 Gmail automation constraints
Locators use roles and aria-labels. Non-ARIA attributes (for example sender `email` attributes) may be used only for identity and live in `gmail.py` constants. Body text is entered with `fill`, never with keyboard shortcut sequences. The Gmail helper exposes only whitelisted actions (`open_inbox`, `locate_row`, `open_thread`, `read_thread`, `open_reply`, `open_compose`, `fill_*`, `wait_draft_saved`). No Send locator or `Ctrl+Enter` exists in code.

### 9.6 Demo-mode workflows (simulated tools, judge page)

The page shows a mock inbox of synthetic emails (`example.com` addresses only, including one email that contains prompt-injection text). The same orchestration, preview and approval code runs as in live mode.

**Reply to a selected email (Demo C, simulated):**
```
 1  Judge accepts the consent banner (grants transcripts_to_llm, email_content_to_llm for the session)
 2  Judge clicks an email row = simulated pointing; types "reply to this" (or clicks a prompt chip)
 3  POST /api/task {text, selected_email_id} ──► simulated activate gesture + typed voice event ──► MultimodalInput(combined)
 4  Prelude: get_screen_context (simulated) ──► ScreenTarget(email_row)
 5  Gemini call 1 (interpret) ──► reply_email plan [read_email]
 6  read_email (simulated) ──► fixture EmailContent (untrusted)
 7  Gemini call 2 (compose, {body} only) ──► code builds to, subject, thread id
 8  request_confirmation ──► permission_request with FULL preview ──► judge page shows reply, recipient, subject, warnings
 9  Judge clicks Approve (trusted click) ──► grant bound to action_hash
10  create_email_draft (simulated) ──► mock draft saved to the session's Drafts panel, labelled "not sent"
```
**Compose (Demo B, simulated):** "draft an email to my professor asking for an extension" → interpret (steps: `open_application(gmail)`, `request_confirmation`, `create_email_draft`) → preview with an empty recipient warning → approve → mock draft.
**Search:** "search for Cloud Run pricing" → simulated `search_browser` result (no network), no approval needed (write class, no grant).
Failure paths use the same codes as §9.1 (`missing_information`, `approval_rejected`, `approval_expired`, `consent_required`, `rate_limited` at HTTP level).

---

## 10. Spec inventory

| Spec | Phase(s) | Owns |
|---|---|---|
| `project-scaffold` | P1 | Tooling, config and mode switches, event bus, WS hub, launcher, shared types, type sync, `pyproject` groups, agents/hooks |
| `security-permissions` | P2 | Sessions (local and demo issuance), gate, confirmation, e-stop, click lock, consent, egress, audit |
| `execution-layer` | P2 (McpServer core, tool registry, tool mode), P8 (live handlers, browser, Gmail, coordinates) | MCP server, live tools, browser session |
| `ai-orchestrator` | P3 | Gemini client, planner, grammar, executor, compose, task manager, `POST /api/task` wiring |
| `demo-mode` | P3 (simulated tools, data), P4 (limits, isolation, judge page) | Simulated handlers, mock mailbox, DemoLimiter, per-session store, judge page, adapter |
| `cloud-run-deployment` | P4 (first deploy), P9 (final deploy) | Dockerfile, requirements export, deploy runbook, smoke test |
| `voice-engine` | P5 | Speech capture, wake word, voice gateway, intent catalog |
| `frontend-experience` | P5 (dashboard shell, presence, ghost, card window), P8–P9 (live integration) | Dashboard, ghost, card window, presence controller |
| `gesture-engine` | P6 | Vision module |
| `multimodal-fusion` | P7 | Event sync, `MultimodalInput`, switch to `INPUT_PATH=fusion` |

---

## 11. Risks and testing

### 11.1 Risks
| # | Risk | Mitigation |
|---|---|---|
| R1 | Gmail target mapping fails on the demo machine | Spike S1 first thing in P8 (Thu 26 Nov); DOM-first; calibration fallback; vision tier with consent. |
| R2 | Pairing misses because speech finalization is slow | Interval-distance rule; fixture tests at 1999/2000/2001 ms; log timestamps in demos. |
| R3 | On-device speech unavailable or wake word unreliable | Availability check, language pack install, typed fallback, push-to-talk. Dashboard tab must stay open. |
| R4 | Gmail DOM drift | aria/role locators, selectors isolated in `gmail.py`, static fixture page. |
| R5 | Cursor jitter | EMA, dead-zone, active-region mapping. |
| R6 | Gemini quota and latency | ≤3 calls per task, rate limiter, circuit breaker, mocks in CI, paid tier for the demo. |
| R7 | Prompt injection through email | §8.6 layers. |
| R8 | Schedule has no slack (§12) | Priority cut line. |
| R9 | Accidental approval by gesture | ClickLock, voice cannot approve, authenticated UI only. |
| R10 | Electron overlay click-through or focus problems | Passive by default, interactive only in `confirming`, dashboard card as fallback. |
| R11 | Google blocks sign-in in the automation-controlled browser | Initialize the profile in a normal Chrome process. |
| R12 | Public demo is abused or runs up Gemini cost | `DemoLimiter`, daily call ceiling, service maximum of one instance, budget alert, paid key with cap, kill switch (§8.7, X15). |
| R13 | Demo mode diverges from live behaviour and misleads judges | Same gate, grammar, orchestrator and preview code; simulated handlers share return shapes and pure helpers; labelled "simulated" in the UI. |
| R14 | Three UI code bases (React dashboard, plain ghost/card, plain demo page) cost time | Shared assets only; demo page first; dashboard and ghost polish are first on the cut line. |
| R15 | Cloud Run client IP or WebSocket behaviour differs from assumptions | Verify `X-Forwarded-For` hops and WebSocket timeouts at the first deploy (P4); smoke test covers both. |
| R16 | Deadline timezone mistake | Deadline is Fri 4 Dec 2026 2 PM PT = Sat 5 Dec 03:30 IST. Internal target: submit Fri 4 Dec by 12:00 IST. |

### 11.2 Testing strategy
pytest + Hypothesis for backend, Vitest for frontend components and hooks (add to the frontend dev dependencies at scaffold), a local fixture page `gmail_like.html` for Playwright. CI uses mocks only: no network, no camera, no Gemini, no real Gmail. Manual live checks are listed in the demo script.

### 11.3 Acceptance matrix

| ID | Verifiable behaviour | Owning spec | Test |
|---|---|---|---|
| AT-01 | Voice-only command without deictic wording is emitted in ≤100 ms with no gesture wait | multimodal-fusion | fake-clock unit test |
| AT-02 | 10,000 `move` events produce 0 `MultimodalInput` and 0 Gemini calls | gesture-engine, multimodal-fusion | property test |
| AT-03 | A pointing gesture and a voice utterance within 2000 ms produce exactly one `combined` input and one task; 2001 ms does not | multimodal-fusion | boundary tests + Hypothesis |
| AT-04 | One confirmation registry, one confirm route; no tool runs without a valid grant | security-permissions | structural test + property test |
| AT-05 | No session → 401; bad Origin/Host/CSRF → 403; overlay cannot change consent; WS without `hello` is closed | security-permissions | TestClient tests |
| AT-06 | `create_email_draft` is not invoked until approval; preview contains the full body; hash mismatch is denied | ai-orchestrator, security-permissions | integration test |
| AT-07 | No send tool exists; gate denies send names; fixture "Send" click counter stays 0 across all flows | execution-layer, security-permissions | fixture + property test |
| AT-08 | Without consent no recognition starts with cloud processing; backend drops `speech_cloud` events | voice-engine, security-permissions | mocked SpeechRecognition + backend test |
| AT-09 | Cancel stops a running task; e-stop cancels confirmations, denies tools, locks clicks, disarms gestures | ai-orchestrator, security-permissions, gesture-engine | integration tests |
| AT-10 | Step results update the plan; a retryable failure is retried once; compose continuation uses read results; call cap enforced | ai-orchestrator | integration tests with mocked Gemini and tools |
| AT-11 | Whisp transition table (all valid and invalid transitions, timeouts); ghost window options; ghost click-through and non-focusable in every state; card window interactive only in `confirming` | frontend-experience | unit + component tests |
| AT-12 | Injection email cannot change recipient, add steps, or bypass approval | ai-orchestrator, execution-layer | fixture email test |
| AT-13 | Demo C headless end to end on fixture page with mocked Gemini | ai-orchestrator | e2e test |
| AT-14 | Gesture click is suppressed while a confirmation is pending | gesture-engine, security-permissions | unit test |
| AT-15 | No credentials or profile data are written inside the repo; `.env` and profile are ignored | project-scaffold, execution-layer | scan test |
| AT-16 | `POST /api/task {text}` creates exactly one typed `voice_only` input through the same orchestrator pipeline; empty or over-length text is 422; busy is 409; non-deictic text does not wait for a gesture; `selected_email_id` is 422 in local mode | ai-orchestrator, multimodal-fusion, demo-mode | API tests with fakes |
| AT-17 | Demo mode forces simulated tools, aborts on `TOOL_MODE=live`, imports no hardware module, installs no hardware package | demo-mode, cloud-run-deployment | import-graph test + image inspection |
| AT-18 | The Gemini key is absent from every static file, response, WebSocket message, log line, error message and image layer | demo-mode, cloud-run-deployment, security-permissions | scan and canary-value tests |
| AT-19 | Per-session, per-IP, global and daily limits return 429/503 before any Gemini call (fake Gemini records zero calls); limits are independent of `GEMINI_MAX_RPM`; client IP uses `TRUSTED_PROXY_HOPS` | demo-mode | unit + concurrency tests |
| AT-20 | No persistence and session isolation: no writes outside temp, TTL eviction, other session's task is 404, WebSocket messages never cross sessions | demo-mode, security-permissions | unit + integration tests |
| AT-21 | Demo reply flow: full preview before any draft, approval by trusted click only, mock draft stored unsent, injection email cannot change recipient, no send path exists | demo-mode, ai-orchestrator | e2e test with mocked Gemini |
| AT-22 | Container: image builds from the committed `requirements.txt`; `requirements.txt` equals a fresh `uv export`; non-root; `/healthz` ok; honours `$PORT`; binds 0.0.0.0 only in demo mode | cloud-run-deployment | build + drift test |
| AT-23 | Ghost: size within 120–160 px, centred on the display containing the cursor, shown only after wake, click-through, hidden at idle; card window separate | frontend-experience | unit tests with a fake Electron screen API |
| AT-24 | Deployed service smoke test: health, consent, task flow with approval, 429 on burst, no key in any response | cloud-run-deployment | scripted smoke test + manual check |

---

## 12. Implementation order and schedule

### 12.1 Dependency order (approved sequence)

| Phase | Name | Specs involved |
|---|---|---|
| P1 | Project scaffold and development environment | `project-scaffold` |
| P2 | Security architecture and tool registry (McpServer core, tool mode, policy, gate, confirmation, sessions) | `security-permissions`, `execution-layer` (core only) |
| P3 | Orchestrator and Gemini planner with simulated tools | `ai-orchestrator`, `demo-mode` (simulated handlers, fixtures) |
| P4 | Browser demo and preview/approval flow, Cloud Run deployment | `demo-mode`, `cloud-run-deployment`, `security-permissions` (demo issuance) |
| P5 | Voice integration (with the local dashboard shell, presence controller, ghost and card window) | `voice-engine`, `frontend-experience` |
| P6 | Gesture integration | `gesture-engine` |
| P7 | Multimodal fusion, then `INPUT_PATH=fusion` for typed and voice input | `multimodal-fusion` |
| P8 | Live desktop execution and Gmail (browser session, coordinates, Gmail helper, live tools, live integration) | `execution-layer`, `frontend-experience` (live integration) |
| P9 | Testing, deployment and submission | all, `cloud-run-deployment` (final deploy) |

Dependencies: P2 needs P1. P3 needs P2 (gate, registry, McpServer core). P4 needs P3. P5 needs P2 (sessions, consent) and benefits from P3 (task events for presence). P6 needs P2 (click lock, settings). P7 needs P5 and P6 for real inputs, but its code depends only on P1 models. P8 needs P2, P3, P7. P9 needs everything. **The demo (P3 to P4) is independently functional and never depends on P5 to P8.**

### 12.2 Schedule to the real deadline

**Deadline: Fri 4 Dec 2026, 2:00 PM PT (PST, UTC−8) = 22:00 UTC = Sat 5 Dec 2026, 3:30 AM IST.** Internal submission target: **Fri 4 Dec by 12:00 IST**, about 15.5 hours before the deadline. Feature freeze: end of Tue 1 Dec. Nothing is implemented yet. Today is Wed 11 Nov 2026 (specification alignment only). The plan assumes work every day from Thu 12 Nov.

| Date | Day | Phase | Deliverable | Tests |
|---|---|---|---|---|
| Thu 12 Nov | 1 | P1 | Repo layout, uv `pyproject.toml` with core/`local`/`dev` groups, pnpm workspace, config and mode switches, event bus, WS hub, shared types and data-only models with TS mirror and snapshot test, launcher stub, `.env.example`, `.gitignore`, Gemini model selection, custom agents and hooks | AT-15 |
| Fri 13 Nov | 2 | P2 | SessionManager (launch token, cookie, CSRF, Origin/Host, roles, WS hello), SafetyGate policy, McpServer core (`call_tool`, parameter models, handler table, tool mode, structural single-door test), consent store | AT-04, AT-05 |
| Sat 14 Nov | 3 | P2 | ConfirmationRegistry, grants and `action_hash`, preview builder, EmergencyStop, ClickLock, EgressGuard, audit log | AT-04, AT-05, AT-09 (security half) |
| Sun 15 Nov | 4 | P3 | `GeminiClient` (configuration, limiter, breaker, preflight, `interpret`, `compose_reply`, `recover`), simulated handlers and mock mailbox, state models and TaskManager | AT-10 (partial) |
| Mon 16 Nov | 5 | P3 | Planner, grammar, executor, step results, `input_router` (`direct` path) with the pure `build_input` helper from `multimodal-fusion`, `POST /api/task`, `GET /api/task/{id}` | AT-16 |
| Tue 17 Nov | 6 | P3 | Compose continuation, approval flow end to end with simulated tools, recovery, cancellation, injection tests | AT-06, AT-09, AT-10, AT-12, AT-13 (simulated) |
| Wed 18 Nov | 7 | P4 | Demo mode guard, DemoLimiter, per-session store and routing, anonymous demo session issuance (Security, wired to the limiter), demo page (consent, inbox, task box, progress) | AT-17, AT-19, AT-20 |
| Thu 19 Nov | 8 | P4 | Preview and approval UI, drafts panel, Dockerfile, `requirements.txt` export, first Cloud Run deploy and smoke test | AT-18, AT-21, AT-22, AT-24 |
| Fri 20 Nov | 9 | P5 | Dashboard shell on the WebSocket (status cards, activity log, controls), `useSpeechAvailability`, `useWakeWord`, stop phrases | — |
| Sat 21 Nov | 10 | P5 | `useVoice`, `voice_gateway`, typed fallback, consent dialogs and ClickLock, cloud-speech consent, presence controller, dashboard PermissionModal | AT-08 |
| Sun 22 Nov | 11 | P5 | Ghost and card window (plain HTML/CSS/JS), Electron shell, `Ctrl+Alt+X` | AT-11, AT-23 |
| Mon 23 Nov | 12 | P6 | Camera, MediaPipe, cursor mapping, smoothing, arming | — |
| Tue 24 Nov | 13 | P6 | Gesture state machine, pointing and click events, click lock, camera relay | AT-02 (vision half), AT-09 (gesture part), AT-14 |
| Wed 25 Nov | 14 | P7 | Fusion event synchronizer, deictic hold, `INPUT_PATH=fusion` in both modes, simulated pointing through Fusion | AT-01, AT-02, AT-03 |
| Thu 26 Nov | 15 | P8 | Spike S1, BrowserSession, profile setup flow, login detection | S1 result |
| Fri 27 Nov | 16 | P8 | Coordinates, DOM tier, `get_active_window`, desktop helpers | — |
| Sat 28 Nov | 17 | P8 | `gmail.py`, `read_email`, `create_email_draft`, fixture page | AT-07, AT-12, AT-15 |
| Sun 29 Nov | 18 | P8 | `TOOL_MODE=live` through McpServer, live orchestrator run, recovery table, crash and login handling | AT-13 (live) |
| Mon 30 Nov | 19 | P8 | Live Demo C and Demo B on the demo machine, dashboard and ghost live integration | manual checklist |
| Tue 1 Dec | 20 | P9 | End-to-end Demos A, B, C and demo-mode run, bug fixing, **feature freeze at end of day** | full suite |
| Wed 2 Dec | 21 | P9 | Hardening, clean-machine run, abuse and load checks on the deployed demo, final Cloud Run deploy | AT-19, AT-24 |
| Thu 3 Dec | 22 | P9 | README, demo video, evidence, submission text, buffer | — |
| Fri 4 Dec | 23 | Submit | Final smoke test, submit by 12:00 IST | — |

**Load warning (review finding).** Fri 13, Sat 14, Sun 15, Mon 16, Wed 18, Thu 19 and Sun 22 Nov are each at or above what one person can finish in a day. Overflow rules, applied in this order: (1) the first Cloud Run deploy and smoke test may move to Fri 20 morning, which pushes the dashboard typed-command box from Fri 20 to Sat 21; (2) on Sun 22 the static ghost and card window are built first and animation is dropped; (3) the demo page's polish moves behind its approval flow; (4) if Tue 17 Nov ends without AT-06, AT-10, AT-12 and AT-13 (simulated) green, nothing from P5 starts until they are. Go/no-go checkpoints against the cut line: end of Sat 14, Tue 17, Thu 19, Sun 22 Nov and Tue 24 Nov.

Buffer: Thu 3 Dec afternoon and Fri 4 Dec morning. The days are planned at roughly one working day each; a phase that overruns is cut by the line below, not by moving the freeze.

**Cut line (cut from the bottom first):** dashboard and ghost polish and animation; camera preview panel; vision tier; live-Gmail Demo C (fall back to demo mode plus the fixture-driven local run, and say so in the submission); local dashboard breadth. **Never cut:** demo mode with preview and approval, consent, rate limiting and key protection, e-stop (local), the no-send guarantee, Demos A and B in local mode.

---

## 13. Open items and decisions

### 13.1 Decisions made in v2 and v2.1 while aligning the specs (change only through this plan)
- Shared types and data-only models are created in P1; closed event-bus topic table (§7.10).
- `request_confirmation` receives `for_step_tool` and `for_step_parameters` from the Executor; `get_screen_context` takes `captured_at`.
- Pointing episodes (§2.2). Gesture cursor positions are clamped 2 px inside the screen so PyAutoGUI's corner fail-safe stays enabled and is never triggered by normal use.
- Consent-denied egress maps to `consent_required`.
- Interim `INPUT_PATH=direct` until P7 (D16). `session_id` annotations on `VoiceEvent` and `MultimodalInput` for demo isolation.
- Ghost 140 px default (120–160), centred on the active monitor's work area; Approve/Reject lives in a separate card window and in the dashboard modal.
- Demo page, ghost and card window are plain HTML/CSS/JS; Electron main process is plain JavaScript.
- `requirements.txt` is core dependencies only, exported from `pyproject.toml`.

### 13.2 Items for the user to confirm or provide
1. **`selected_email_id`**: an optional, demo-only extension of `POST /api/task {text}` so a judge can "point" at a mock email by clicking it. Without it the endpoint matches your specification exactly.
2. **Gemini paid tier** (or accept free-tier data use) for the judging period, and a Google Cloud project with billing and a budget alert.
3. **Cloud Run region, `min-instances` (0 or 1), and whether to set `DEMO_ACCESS_CODE`.** Defaults: `--max-instances=1`, `--min-instances=0` until judging week.
4. **Chrome ≥ 139** on the demo machine for on-device speech; Spike S1 may need the calibration fallback.
5. **LICENSE** choice and the file format for the four `.kiro/agents` definitions.
6. **Gemini model id**: selected at P1 from the live model list.
