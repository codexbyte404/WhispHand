# Architecture Rules — WhispHand

> Always-included steering. `docs/architecture-plan.md` (v2.1) is authoritative. If a spec conflicts with it, the plan wins.

## Approved stack
- **Backend**: Python 3.11+, FastAPI, uvicorn, **google-genai**, FastMCP, Pydantic v2, pydantic-settings. Local-only extra: OpenCV, MediaPipe, PyAutoGUI, pywinauto, Playwright (Chrome channel), Pillow.
- **Dashboard (local)**: React 18 + TypeScript, Vite, Tailwind, Zustand, Framer Motion, native WebSocket, Web Speech API.
- **Ghost, card window and demo page**: plain HTML/CSS/JS, no framework, no bundler. **Electron shell**: plain JavaScript, window management only.
- **Tooling**: uv (primary Python dependency management, `pyproject.toml`), `requirements.txt` exported for Docker, pnpm, pytest, pytest-asyncio, Hypothesis, ruff, Vitest.
- **Deployment**: Docker, Google Cloud Run, Secret Manager, Artifact Registry.
- Not allowed: `google-generativeai`, CrewAI, OpenAI, extra auth/DB libraries, any provider-swap abstraction, Rust, third-party scripts or fonts in the demo page.

## Two runtime modes (`WHISPHAND_MODE`)
- `local`: Windows desktop. Binds 127.0.0.1 only. Launch-token sessions. Hardware modules loaded. `TOOL_MODE` simulated until P8, then live.
- `demo`: Cloud Run. Simulated tools only (forced). No hardware module is imported or installed. Anonymous demo sessions, independent rate limits, no persistence, per-session isolation. Real Gemini, real safety gate, real approval flow.
- The Gemini key is read from the environment only and never reaches a browser, log, image or response.

## Single pipeline
Gesture (meaningful only) + voice + typed → **Fusion** → `MultimodalInput` → **Orchestrator** → one Gemini interpretation call → `TaskPlan` → executor → safety gate → MCP tools.
- `POST /api/task {text}` builds a typed `voice_only` input via `core/input_router.submit_typed` (the single entry for final voice events, created in P3). `INPUT_PATH=direct` until P7, `fusion` afterwards. The Orchestrator receives the identical contract either way.
- Cursor movement is a separate in-process stream and never reaches Fusion, Orchestrator or Gemini.
- Voice engine captures only. No LLM call, no intent parsing, no `/api/voice/intent`.
- Voice-only commands are emitted immediately unless deictic with no buffered gesture, in which case Fusion holds up to 2000 ms.

## Layering
1. Vision emits only `activate` and `click` to Fusion.
2. Fusion is the only consumer of gesture and voice events (after P7) and uses no LLM.
3. The Orchestrator is the only caller of `McpServer.call_tool`.
4. `McpServer.call_tool` is the only path to a tool and calls `SafetyGate.evaluate`.
5. `GeminiClient` is the only module importing `google-genai`.
6. Security owns confirmation, sessions, e-stop, consent.
7. `PresenceController` owns Whisp state. The ghost renders it.
8. In demo mode no hardware module is imported.

## Ownership of models
Data-only models are created in P1 in their owning files, then extended by the owning spec: `fusion/models.py` (`GestureEvent`, `VoiceEvent`, `ScreenTargetRequest`, `ScreenTarget`, `EmailRef`, `MultimodalInput`), `voice/command_schema.py` (`ParsedIntent`), `orchestrator/state.py` (`PlannedStep`, `InterpretationResult`, `StepResult`, `TaskStep`, `TaskPlan`), `core/types.py` (`ErrorInfo`, `ToolInvocation`, `ToolResult`, `CancellationToken`, `ModuleStatus`, `BrowserStatus`, `ConsentState`), `security/` (security models). Changing a model means changing plan §7.2 first. TS mirrors in `frontend/src/types/index.ts`.

## Contracts (change only via the plan)
- Identifiers: uuid4 hex everywhere; `correlation_id` == `task_id`; `confirmation_id`; `step_index`; `grant_id`.
- REST: `/api/session`, `/healthz`, `/api/status`, `/api/task` (POST), `/api/task/confirm`, `/api/task/{id}`, `/api/task/{id}/cancel`, `/api/estop`, `/api/estop/reset`, `/api/settings`, `/api/settings/consent`, `/api/browser/status`, `/api/browser/setup`.
- WebSocket: `/ws/events` and `/ws/camera`, one envelope `{v, type, id, ts, correlation_id, payload}`. Closed event-bus topic set in plan §7.10.
- MCP tools (7): `get_active_window`, `get_screen_context`, `open_application`, `search_browser`, `read_email`, `create_email_draft`, `request_confirmation`. Same tools in both tool modes.
- Error codes: plan §7.7 (tools, tasks) and §7.3 (HTTP).

## Key algorithm decisions
- Correlation: deterministic 2000 ms inclusive window on the utterance interval, seconds converted to ms.
- Gesture mapping: normalized coordinates, active region, EMA smoothing, dead-zone, physical pixels (per-monitor DPI aware).
- Screen target (live): DOM tier through the dedicated Chrome profile, Win32 viewport rect, `scale = rect.width / innerWidth`. Vision tier only with consent (`GeminiClient.describe_region`). a11y tier is post-MVP.
- Plan safety: per-intent step grammar validates every Gemini plan. Email content never enters the interpretation call.
- Gemini: model id from config, timeouts, rate limiter, ≤3 calls per task, circuit breaker. Demo mode adds an independent `DemoLimiter`.

## Implementation order and dates
P1 scaffold → P2 security + tool registry → P3 orchestrator with simulated tools → P4 browser demo + Cloud Run → P5 voice (+ dashboard, ghost) → P6 gesture → P7 fusion → P8 live execution + Gmail → P9 test, deploy, submit. Deadline Fri 4 Dec 2026 2 PM PT = Sat 5 Dec 3:30 AM IST. Schedule in plan §12.

## Build conventions
- No placeholder implementations. No unrequested features.
- Update the plan first when a contract changes, then the affected specs.
