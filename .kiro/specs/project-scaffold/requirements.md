# Requirements Document

## Introduction

`project-scaffold` is phase P1 of WhispHand (Thu 12 Nov 2026, day 1 of the plan §12.2 schedule, no prerequisite phases). It delivers the repository layout and tooling (uv and pnpm roots at the repository root, plan X14), the single configuration table with startup guards, the closed-set event bus, the shared types and data-only models (including the security and LLM data models) with their TypeScript mirror and contract snapshot test, the WebSocket hub (with replay on `hello`), the FastAPI app assembly and its single static-mount table, the local launcher, the dashboard, overlay, demo and assets shells, Kiro agents and hooks, and first-run Gemini model selection. It contains no gesture, voice, fusion, execution, orchestration or security logic. Security behaviour (sessions, launch tokens, Origin/Host/CSRF, roles, security headers) is owned by `security-permissions` (P2) and plugs into the hooks defined here.

The authoritative contract is `docs/architecture-plan.md` (v2.1): §2.4, §3.5, §3.9, §3.10, §4, §5, §6, §7.1-7.4, §7.6 (rule 7), §7.7, §7.8, §7.10, §7.11, §7.12 (X1-X23), §8.1, §8.7, §9.3, §9.4, §11.3, §12. Privacy rules come from `docs/privacy-and-egress-policy.md`. The deadline is Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST; the earlier 23 Nov date is void.

Acceptance tests covered: AT-15 (no credentials or profile data inside the repo; `.env` and profile are ignored). P1 also covers the configuration and default tests and provides the machinery that later specs use for AT-02, AT-04, AT-05, AT-17, AT-18, AT-20 and AT-22 (event bus, hub routing, security hooks, no-network guard, contract snapshot, import-graph helper, requirements export and drift test). Those tests belong to their owning specs.

Names the plan does not define are listed in `design.md` under "Scaffold-only names" and in the report as open plan gaps. An interim rule is marked `Interim rule (gap G#)`. Gaps that plan v2.1 §7.12 (X1-X23) has settled are not repeated here.

## Glossary

- **Repo root**: the `WhispHand/` directory containing `pyproject.toml`, `uv.lock`, `requirements.txt`, `.kiro/`, `backend/`, `frontend/`, `overlay/`, `demo/`, `assets/`, `docs/`. `backend/` is an importable package run from the repo root (`backend.main:app`), plan X14, X23.
- **Mount table**: the single table of static mounts held by `create_app` (Requirement 12.5); no other code mounts a static path.
- **Data dir**: `%LOCALAPPDATA%\WhispHand`, holding runtime data in local mode (Chrome profile, `settings.json`, logs). Never inside the repo.
- **Mode**: `WHISPHAND_MODE`, either `local` (Windows desktop) or `demo` (Cloud Run), plan §2.4 and §7.11.
- **SecurityPort**: the interface through which `main.py`, the WS hub and the launcher call the security module (defined here, implemented in P2).
- **Launch token**: one-time 256-bit token issued by security with a 60 s TTL (plan §8.1), local mode only.
- **Hardware package**: opencv-python (`cv2`), mediapipe, pyautogui, pywinauto, playwright, pillow (`PIL`).
- **Contract models**: Pydantic models that cross a process boundary (plan §7.2) and have a TypeScript mirror.
- **Server-only field**: a model field that is never sent to a client (for example `session_id`).

## Requirements

### Requirement 1: Repository layout and hygiene

**User Story:** As a developer, I want a repo layout that matches the plan and never contains secrets or runtime data, so that I can publish the project safely (AT-15).

#### Acceptance Criteria

1. THE repository SHALL contain the directories and files of plan §5 that belong to P1: `.kiro/{specs,steering,agents,hooks}`, `docs/`, `backend/{core,tools,security,vision,voice,fusion,llm,orchestrator,execution,mcp_server,demo,tests}`, `frontend/`, `overlay/`, `demo/`, `assets/`, `.gitignore`, `.env.example`, `README.md`, `LICENSE`, and at the repo root `pyproject.toml`, `uv.lock` and `requirements.txt` (plan §5, X14; there is no `backend/pyproject.toml` and no `backend/uv.lock`). Python packages SHALL contain only an `__init__.py` unless this spec lists a module for them; module files owned by later specs SHALL NOT be created in P1.
2. THE `.gitignore` SHALL ignore at least: `.env`, `.env.*` (except `.env.example`), `.venv/`, `node_modules/`, `dist/`, `__pycache__/`, `*.pyc`, `.pytest_cache/`, `.ruff_cache/`, `.hypothesis/`, `coverage/`, `*.tsbuildinfo`, `*.log`, `logs/`, runtime data and local profile paths (`chrome-profile/`, `/settings.json`, `security_audit.log`, `WhispHand/` data-dir copies), and `Thumbs.db`. It SHALL NOT ignore `*.npy` unless a file larger than the large-file threshold is added later.
3. THE `.gitignore` SHALL NOT ignore `.kiro/` or any of its subfolders (the hackathon requires `.kiro/` to be committed), and `docs/kiro-evidence/` SHALL remain tracked. It SHALL NOT ignore `requirements.txt` or `uv.lock`.
4. THE `.env.example` SHALL contain placeholders only: an empty `GEMINI_API_KEY=` and an empty `GEMINI_MODEL=`, the mode keys (`WHISPHAND_MODE`, `TOOL_MODE`, `INPUT_PATH`), one comment line per key, and no real value. Every key in `.env.example` SHALL be a field of the settings class.
5. THE repo SHALL contain a `LICENSE` file whose license the user confirms before commit (an OSI-approved license is a hackathon requirement).
6. THE scan test (AT-15) SHALL fail when any of the following is tracked by git: `.env`, a path containing `chrome-profile`, `settings.json` at the repo root, `security_audit.log`, files named `Cookies`, `Login Data` or `Web Data`; or when any tracked text file matches a Google API key pattern or a private key header. It SHALL also fail when `.env` is not ignored, when `.kiro/` is ignored, or when a tracked file exceeds the large-file threshold without an allowlist entry.
7. IN local mode THE settings class SHALL default the data dir to `%LOCALAPPDATA%\WhispHand` and SHALL refuse to start when the resolved data dir is inside the repo root or inside a OneDrive-synced folder (plan §5, §9.3).

### Requirement 2: Python project, uv groups and requirements export

**User Story:** As a developer, I want one reproducible Python environment with core, local and dev dependency sets and a committed `requirements.txt` that cannot drift, so that the local app, CI and the Docker image all build from the same source.

#### Acceptance Criteria

1. THE `pyproject.toml` at the repo root SHALL declare `[project].dependencies` as the core set of plan §6: fastapi, uvicorn[standard], websockets, google-genai, mcp (FastMCP), pydantic v2, pydantic-settings, python-dotenv. It SHALL declare the optional extra `local` containing opencv-python, mediapipe, pyautogui, pywinauto, playwright and pillow. It SHALL declare the dependency group `dev` containing pytest, pytest-asyncio, hypothesis, ruff and httpx.
2. THE dependency set SHALL NOT contain `google-generativeai`, crewai, openai, psutil, any database driver or ORM, or any auth library; a test SHALL assert this against the parsed `pyproject.toml`. THE spec files and the repo SHALL contain no remaining reference to `google-generativeai` except in that test and in the ruff ban rule.
3. THE root `pyproject.toml` SHALL set `requires-python` to a range supported by the pinned mediapipe and opencv wheels (Python 3.11 or newer; the upper bound is verified at task time) and SHALL configure uv to treat the project as an application that is not built or installed as a package. THE repo SHALL commit `uv.lock` at the repo root.
4. THE README SHALL document these sync variants, run from the repo root: local (`uv sync --extra local`, core + `local` + `dev`), demo and CI (`uv sync`, core + `dev`, no hardware package), and runtime-only (`uv sync --no-dev`, core only). THE test suite SHALL run on the core + `dev` install only.
5. THE repo SHALL commit `requirements.txt` at the repo root, generated from the root `pyproject.toml` and `uv.lock` with the export command `uv export --no-dev --no-hashes --no-emit-project --locked -o requirements.txt` (core dependencies only: no `dev` group, no `local` extra, no project itself). Interim rule (gap G2): the plan fixes the contents but not the flags; hashes stay off unless `cloud-run-deployment` decides otherwise.
6. THE drift test (plan AT-22, export half) SHALL run the same export command into a temporary file and SHALL fail when its content differs from the committed `requirements.txt`, naming the command to regenerate it. It SHALL also assert that the committed file contains none of opencv-python, mediapipe, pyautogui, pywinauto, playwright, pillow, pytest, hypothesis, ruff, httpx and `google-generativeai`, and contains `google-genai`. IF `uv` is not installed, THEN the test SHALL be skipped with a reason. The Docker build that consumes the file belongs to `cloud-run-deployment`.
7. THE ruff configuration SHALL set the target Python version, a line length, and a rule set including import sorting and bugbear, and SHALL ban imports of `google.generativeai` everywhere and of `google.genai` outside `backend/llm/` (plan §7.8 rule 5).
8. THE pytest configuration SHALL set `asyncio_mode = "auto"`, `testpaths`, a `pythonpath` of the repo root so `backend.*` is importable, `--strict-markers`, and the markers `unit`, `property`, `integration`, `e2e` and `live`. Tests marked `live` SHALL be deselected by default.
9. THE test suite SHALL include an autouse fixture that blocks outbound network connections (any `socket` connect or DNS lookup to a non-loopback address raises) for every test not marked `live`, so CI cannot reach Gemini, Gmail or the camera.
10. THE commands `uv sync`, `uv run ruff check backend`, and `uv run pytest` SHALL work from the repo root.

### Requirement 3: Configuration table and startup guards

**User Story:** As a developer, I want every plan constant in one settings class with fail-fast startup guards, so that no module hard-codes a number, a misconfigured mode cannot start, and a test can prove the numbers match the plan.

#### Acceptance Criteria

1. THE `backend/config.py` SHALL define one pydantic-settings class that reads the process environment and a `.env` file at the repo root, with environment variables overriding the file. Environment variable names SHALL equal the upper-case field names with no prefix. Interim rule (gap G3): the dashboard dev flag is the scaffold-only field `APP_ENV`.
2. THE class SHALL define every key in the "Settings table" of `design.md` with the listed default. That table covers the plan §7.11 keys (`WHISPHAND_MODE`, `TOOL_MODE`, `INPUT_PATH`, `BIND_HOST`, `PORT`, `BACKEND_PORT`, `ALLOWED_HOSTS`, `ALLOWED_ORIGINS`, `GEMINI_API_KEY`, `TRUSTED_PROXY_HOPS`, `MAX_INPUT_CHARS`, `FUSION_GESTURE_TYPES`, `GESTURE_BUFFER_MAX`, `PARTITION_IDLE_MS`, `DEICTIC_PATTERNS`, `DESKTOP_ACTION_MAX_MS`, `GHOST_SIZE_PX`, `WAKE_IDLE_MS`, every `DEMO_*` key), the plan §6 Gemini keys, `SEARCH_URL_TEMPLATE`, `CORRELATION_WINDOW_MS`, the `POINT_*` values, `CONFIRMATION_TIMEOUT_S`, `GRANT_TTL_S`, `MAX_ACTIVE_TASKS` and `MAX_LLM_CALLS_PER_TASK`. A test SHALL assert each default against an expected table written independently in the test and equal to the plan. The values of `MAX_INPUT_CHARS` (500), `FUSION_GESTURE_TYPES` (`{activate, click}`), `GESTURE_BUFFER_MAX` (8), `PARTITION_IDLE_MS` (15000), `DESKTOP_ACTION_MAX_MS` (15000) and `WAKE_IDLE_MS` (8000) are exactly those of plan §7.11. `DEICTIC_PATTERNS` is declared as a configurable list of strings; its default list is defined by the `multimodal-fusion` spec design, which sets it in the task that creates the list, so the P1 test asserts only that the key exists and is a list. `TRUSTED_PROXY_HOPS` defaults to 1; the scaffold holds the key only, and the client-address rule that uses it (plan §7.6 rule 7) belongs to `security-permissions`. THE keys `GHOST_SIZE_PX`, `WAKE_IDLE_MS` and `DESKTOP_ACTION_MAX_MS` apply in local mode and are ignored in demo mode; `MAX_INPUT_CHARS` applies in local mode and `DEMO_MAX_INPUT_CHARS` in demo mode.
3. THE other modules SHALL read these constants from the settings object. A structural test SHALL fail when a module outside `config.py` assigns a module-level name equal to a settings field name.
4. IN local mode, WHEN `BIND_HOST` is anything other than `127.0.0.1` (including `0.0.0.0`, `::`, `localhost` and a LAN address), THE startup SHALL fail fast with a message naming the field and the rule.
5. IN demo mode, THE startup SHALL fail fast WHEN `TOOL_MODE` is not `simulated`, WHEN `ALLOWED_HOSTS` or `ALLOWED_ORIGINS` is empty, WHEN `GEMINI_API_KEY` is missing or empty, or WHEN `BIND_HOST` is neither `127.0.0.1` nor `0.0.0.0`. The message SHALL name the field and the rule and SHALL NOT print the key or any value derived from it.
6. THE startup SHALL refuse `TOOL_MODE=live` in demo mode always, and in local mode until the live handlers exist. Interim rule (gap G4): the config module holds the constant `LIVE_TOOLS_AVAILABLE = False`, which `execution-layer` sets to true in P8 together with the live handler table.
7. THE field `GHOST_SIZE_PX` SHALL default to 140 and SHALL clamp values outside 120 to 160 into that range instead of failing.
8. THE field `MAX_ACTIVE_TASKS` SHALL accept only the value 1.
9. THE field `GEMINI_MODEL` SHALL have an empty default and no model id SHALL appear in any source file outside test fixtures (plan §6).
10. WHEN an environment value is invalid, THE startup SHALL fail with a message naming the field and the rule, and SHALL NOT print the value of any secret field. The launcher and the app factory SHALL map a failed guard to exit code 4.
11. THE settings object SHALL be immutable after load and exposed through one cached accessor; tests SHALL construct settings explicitly instead of mutating the cache.
12. THE settings class SHALL expose derived values: `chrome_profile_dir`, `settings_path`, `audit_log_path` (matching plan §5, local mode), the effective listening port (`BACKEND_PORT` in local mode; `PORT` in demo mode), the effective `ALLOWED_HOSTS` and `ALLOWED_ORIGINS` (explicit lists in demo mode; in local mode the loopback hosts and the served origin, plus `http://localhost:5173` when `APP_ENV=dev`), and `cookie_secure` (false in local mode, true in demo mode). It SHALL NOT read or write `settings.json`; that file belongs to `security-permissions`.

### Requirement 4: Secrets and log redaction

**User Story:** As a user and as the demo operator, I want the Gemini key and launch tokens never to appear in logs or responses, so that running the app does not leak credentials.

#### Acceptance Criteria

1. THE field `GEMINI_API_KEY` SHALL be a secret string type; `repr`, `str`, `model_dump`, `model_dump_json` and any log of the settings object SHALL NOT contain its value.
2. THE application SHALL install a logging filter on the root logger that replaces registered secret values and strings matching a Google API key pattern with a fixed mask. THE filter SHALL expose `add_secret(value)` so security can register launch tokens, session ids and CSRF tokens. THE app factory SHALL register the configured `GEMINI_API_KEY` with the filter.
3. THE event bus and WS hub SHALL log only topic or message type, ids and sizes. They SHALL NOT log payload content, transcripts or email text.
4. THE launcher SHALL NOT log launch tokens, the Chrome command line, or the Electron environment, and SHALL NOT write tokens to disk. Uvicorn access logging SHALL be disabled.
5. A test SHALL run bus, hub, status, health and launcher flows with sentinel strings for the API key, a launch token and a transcript, capture all log output, and assert none of the sentinels appears.
6. A canary test SHALL set `GEMINI_API_KEY` to a sentinel, call `/healthz` and `/api/status` through the test client, serialize every hub envelope created in the test, and assert the sentinel and any substring of it longer than 8 characters appear in none of them.

### Requirement 5: Per-monitor DPI awareness (local mode only)

**User Story:** As a gesture and execution developer, I want the local process to be per-monitor DPI aware before any screen library loads, so that all coordinates are physical pixels (plan §9.4), without ever loading this code in demo mode.

#### Acceptance Criteria

1. THE function `ensure_dpi_aware()` in `backend/core/dpi.py` SHALL be called as the first executable statement of `backend/launcher.py` (a local-only entry point). THE `backend/main.py` SHALL call it inside `create_app` only when the mode is `local`, before any hardware module loader runs, and SHALL import `backend.core.dpi` lazily inside that branch so demo mode never imports it (plan §7.8 rule 10).
2. THE function SHALL request per-monitor-v2 awareness, fall back to per-monitor awareness, then to system awareness, SHALL be idempotent, and SHALL be a no-op on non-Windows platforms. IF every call fails, THEN it SHALL log a warning and return a result value that records the failure.
3. THE `backend/core/` package (except `dpi.py`, which uses only `ctypes`) and `backend/main.py` SHALL NOT import any hardware package.
4. A Windows-only test SHALL run a subprocess that calls `ensure_dpi_aware()` and asserts the thread DPI awareness context is per-monitor. A static test SHALL assert the call precedes every statement that could import a hardware package in `launcher.py`, and that `main.py` references `backend.core.dpi` only inside the local-mode branch.

### Requirement 6: Import discipline and the import-graph helper

**User Story:** As the demo-mode and deployment developer, I want a lazy-import convention and a reusable structural helper, so that the demo process provably loads no hardware package (AT-17) and the Docker image needs none.

#### Acceptance Criteria

1. THE following packages and modules SHALL import no hardware package, directly or transitively, anywhere in their code (top level or deferred): `backend/__init__.py`, `backend/core/` (except `dpi.py`, which uses only `ctypes` and is loaded in local mode only), `backend/fusion/`, `backend/voice/command_schema.py`, `backend/orchestrator/`, `backend/llm/`, `backend/security/`, `backend/mcp_server/`, `backend/demo/`, `backend/config.py`, `backend/main.py`, and `backend/execution/email_content.py`.
2. THE packages `backend/vision/` and `backend/execution/` (except `email_content.py`) MAY import hardware packages, but only code that is loaded when the mode is `local`. No module listed in criterion 1 SHALL import them at top level; local-mode loading SHALL happen through functions registered with the app lifecycle, never through a module-level import.
3. THE repo SHALL contain a structural helper `backend/tests/helpers/import_graph.py` with these functions: `hardware_packages()` returning the six package roots (`cv2`, `mediapipe`, `pyautogui`, `pywinauto`, `playwright`, `PIL`), `module_imports(module_path)` returning the imported root names with a flag for top-level or deferred, `reachable_backend_modules(entry)` returning the transitive closure of `backend.*` imports, and `find_forbidden(entries, forbidden)` returning every import chain from an entry to a forbidden package. THE helper SHALL be pure AST analysis (no import of the analysed code) so later specs and the Docker spec can reuse it (AT-17).
4. THE P1 test suite SHALL use the helper to assert that every module of criterion 1 that exists has no forbidden chain, and SHALL include a subprocess test that sets `WHISPHAND_MODE=demo`, imports `backend.main`, builds the app and asserts that none of the hardware package roots, `backend.core.dpi`, `backend.vision` or `backend.execution.browser` appears in `sys.modules`.
5. THE helper SHALL be unit tested with small fixture modules (a clean chain, a deferred import, a transitive chain through a sibling module, and a from-import form).

### Requirement 7: In-process event bus

**User Story:** As a module developer, I want a thread-safe publish/subscribe bus with the closed topic set of the plan, so that the camera capture thread can emit events to asyncio consumers without blocking and no module invents a topic.

#### Acceptance Criteria

1. THE `EventBus` in `backend/core/event_bus.py` SHALL define exactly the topics of plan §7.10, with the constants and topic strings of the "Event bus topics" table of `design.md` (which reproduces the plan table): `EVT_GESTURE`, `EVT_CURSOR_STATE`, `EVT_VOICE`, `EVT_VOICE_CONTROL`, `EVT_FUSION_HOLD`, `EVT_MULTIMODAL_INPUT`, `EVT_FUSION_CLEAR`, `EVT_TASK_CANCEL`, `EVT_TASK_UPDATE`, `EVT_ACTIVITY`, `EVT_CONFIRMATION_REQUESTED`, `EVT_CONFIRMATION_RESOLVED`, `EVT_ESTOP`, `EVT_CLICK_LOCK_CHANGED`, `EVT_SETTINGS_CHANGED`, `EVT_MODULE_STATUS`, `EVT_BROWSER_STATUS`, `EVT_DESKTOP_ACTION`. Publishing or subscribing to any other topic SHALL raise `ValueError`. A test SHALL compare the constant-to-string map against a copy of the plan table written independently in the test.
2. THE `publish` method SHALL be callable from any thread, SHALL return without waiting for handlers, and SHALL deliver to handlers on the asyncio event loop bound at startup using `loop.call_soon_threadsafe`.
3. THE bus SHALL preserve publish order per topic for each subscriber.
4. WHEN a handler raises, THE bus SHALL log the topic and exception type only and SHALL continue delivering to the other handlers and later events.
5. WHEN `publish` is called before a loop is bound, THE bus SHALL raise `BusNotRunning`. WHEN it is called after the bus is closed, THE bus SHALL drop the event and increment a counter. Neither case SHALL block.
6. THE bus SHALL support synchronous and `async def` handlers; async handlers SHALL be scheduled as tasks on the loop.
7. A test SHALL publish from a non-event-loop thread (including 10,000 events from a worker thread) and assert delivery on the loop thread, in order, with no loss.
8. THE bus SHALL pass payloads by reference without inspecting them. THE payload shapes of plan §7.10 (including X18) are documented in the "Event bus topics" table of `design.md`: `EVT_TASK_CANCEL` carries `{task_id, all, reason, session_id}`, `EVT_DESKTOP_ACTION` carries `{active, task_id}`, `EVT_CONFIRMATION_REQUESTED` and `EVT_CONFIRMATION_RESOLVED` carry `correlation_id` and `session_id`, and a consent change publishes `EVT_SETTINGS_CHANGED` with the key `consent.<flag>` and `session_id`. The per-session routing convention for `EVT_TASK_UPDATE`, `EVT_ACTIVITY`, `EVT_CONFIRMATION_REQUESTED` and `EVT_CONFIRMATION_RESOLVED` is enforced by the hub (Requirement 10.12), not by the bus.

### Requirement 8: Shared types and data-only models

**User Story:** As a developer of any later spec, I want every plan §7.2 model to exist from P1 in its owning file, so that P2 to P8 import them instead of redefining them.

#### Acceptance Criteria

1. THE `backend/core/types.py` SHALL define `ErrorInfo`, `ToolInvocation`, `ToolResult`, `CancellationToken`, `ModuleStatus`, `BrowserStatus` and `ConsentState` with exactly the fields, types and literals of plan §7.2. `ToolInvocation` SHALL include `for_step_tool`, `for_step_parameters` and `for_step_context` (display-only data for the preview, never part of `action_hash`; all three are set only by the Executor, only for `request_confirmation`). `ModuleStatus` SHALL live here, not in a status module.
2. THE `ErrorInfo.code` field SHALL be the closed set of plan §7.7 (`ErrorCode`, defined in `core/types.py`). `orchestrator/state.py` imports `ErrorInfo` from `core/types.py`. Interim rule (gap G5): the plan does not name the file holding `ErrorCode`; it is `core/types.py`.
3. THE following models SHALL be created as data-only code (fields, types, defaults, validators of shape only; no behaviour) in their owning files: `fusion/models.py` (`GestureEvent`, `VoiceEvent`, `ScreenTargetRequest`, `ScreenTarget`, `EmailRef`, `MultimodalInput`), `voice/command_schema.py` (`ParsedIntent`), `orchestrator/state.py` (`PlannedStep`, `InterpretationResult`, `StepResult`, `TaskStep`, `TaskPlan`).
4. THE models `GestureEvent`, `VoiceEvent` and `MultimodalInput` SHALL include the `session_id: str | None` server-side annotation of plan §7.2 with default `None`.
5. THE `CancellationToken` SHALL expose `cancelled`, `reason` (`"cancel"`, `"estop"` or `None`), `wait(timeout_s)` returning True if cancelled during the wait, and `cancel(reason) -> None` (idempotent; plan §7.2 says it is called by the TaskManager only), backed by a thread-safe event.
6. THE security models of plan §7.2 SHALL be created in P1 as data-only code in `backend/security/models.py` (plan X14): `ConfirmationPreview`, `PendingConfirmation` and `ConfirmationOutcome`, with the fields and literals of plan §7.2. THE LLM data model `VisionResult` (`description`, `role`, `text` of at most 200 characters, `confidence`; plan §3.5, X11) SHALL be created data-only in `backend/llm/models.py`. No other model is added to either file in P1; `security-permissions` and `ai-orchestrator` add logic and any further model by changing the plan first. Behavioural types (`SafetyGate`, `ConfirmationRegistry`, `EgressGuard`, `GeminiClient` and their result types) SHALL NOT be created in P1. `mcp_server/params.py` is not created in P1 (execution-layer, P2).
7. THE model modules SHALL import only `pydantic`, the standard library and each other along the plan's ownership (`fusion/models.py` may import `voice/command_schema.py` and `core/types.py`; `orchestrator/state.py`, `security/models.py` and `llm/models.py` may import `core/types.py`), and SHALL contain no I/O and no hardware import.
8. THE `frontend/src/types/index.ts` SHALL mirror every model of criteria 1 and 3 (Requirement 9), plus `ConfirmationPreview`, `PendingConfirmation` and `ConfirmationOutcome` of criterion 6 and the `PermissionRequestPayload` of plan §7.4 (`{confirmation_id, step_index, tool, preview: ConfirmationPreview, expires_at}`, a scaffold-owned wire model registered next to `WsEnvelope`) that the dashboard approval modal needs. `VisionResult` is server-side only and is not mirrored. Interim rule (gap G17): the plan does not say which `PendingConfirmation` fields reach a client; the P1 mirror follows the plan §7.2 shape in full, and `security-permissions` marks any server-only field (for example `action_hash`) in the registry in P2.
9. A test SHALL assert for each model that the field names, optionality and literal values equal an independently written table copied from plan §7.2.
10. THE `backend/core/types.py` SHALL also define the protocol `TaskOwners` with `register(task_id, session_id)`, `owner_of(task_id)` and `forget(task_id)` (plan X1; owner key `None` in local mode, X17) and the callable type `SessionPurgeHook` (a callable taking a `session_id`, plan X1). Both are definitions only (no implementation): the TaskManager implements `TaskOwners` and `SessionManager.register_purge_hook` consumes `SessionPurgeHook`. Neither is mirrored in TypeScript or registered as a contract model. Interim rule (gap G17): the plan does not state what `owner_of` returns for an unknown task; `ai-orchestrator` decides and records it in the plan.

### Requirement 9: Contract-sync policy and snapshot test

**User Story:** As a developer, I want the TypeScript types to follow the Pydantic models, with a test that fails on drift, so that backend and frontend cannot silently diverge.

#### Acceptance Criteria

1. THE policy SHALL be: Pydantic models in the owning modules (plan §7.2) are the source of truth; `frontend/src/types/index.ts` is a hand-maintained mirror; changing a model requires changing plan §7.2 first (steering `architecture.md`).
2. THE repo SHALL contain a contract registry (`backend/tests/contracts/registry.py`) that lists contract models by name with their import path, owning spec and any server-only fields, and a checked-in JSON Schema snapshot (`backend/tests/contracts/schema_snapshot.json`) generated from the registered models.
3. THE snapshot test SHALL regenerate the JSON Schema of every registered model whose module exists, and SHALL fail when it differs from the checked-in snapshot. THE failure message SHALL name the model and the changed fields and SHALL state how to update the snapshot deliberately (an environment variable that rewrites the file, plus a reminder to update plan §7.2 and the TS mirror).
4. THE mirror test SHALL parse `frontend/src/types/index.ts` and SHALL fail when the set of field names of a mirrored interface differs from the set of property names in the model's JSON Schema minus the registered server-only fields (name check; optionality and literal values where cheaply parseable). The server-only fields are `GestureEvent.session_id`, `VoiceEvent.session_id` and `MultimodalInput.session_id`, per plan §7.2 ("never sent to a client").
5. WHEN a registered model's module does not exist yet, THE test SHALL report it as pending with the owning spec, not as a failure. WHEN the module exists but the snapshot has no entry, THE test SHALL fail.
6. THE P1 models of Requirement 8 (including `security/models.py` and `llm/models.py`) and the scaffold-owned models (the WS envelope, the `PermissionRequestPayload` and the status response) SHALL be registered in P1, and mirrored in TypeScript where Requirement 8.8 says so (`VisionResult` is registered as server-side only, not mirrored); each later spec SHALL register its models in the task that creates them.
7. THE checker SHALL have its own unit tests using small test-only models: a renamed field, an added field, a removed field, a server-only field present in the model but absent in the mirror, and a mirror with a missing field SHALL each be classified correctly.

### Requirement 10: WebSocket hub, envelope and per-session routing

**User Story:** As a frontend developer, I want every WebSocket message wrapped in one envelope and routed to the right sockets, so that the dashboard, overlay and demo page parse a single format and demo sessions never see each other's data.

#### Acceptance Criteria

1. EVERY JSON message the hub sends SHALL be an object with exactly the keys `v`, `type`, `id`, `ts`, `correlation_id`, `payload`, where `v` is the integer 1, `id` is a uuid4 hex string (32 characters, no dashes), `ts` is a float of unix seconds, `correlation_id` is a string or null, and `payload` is an object (plan §7.4, §7.1).
2. THE hub SHALL reject an outbound `type` that is not in the server-to-client or both-direction types of plan §7.4 with `ValueError`, and SHALL reject a non-object payload.
3. THE hub SHALL authenticate every connection to `/ws/events` by calling `SecurityPort.authenticate_ws`, which includes the `hello` handshake. The hub SHALL close the socket with the code carried by a rejection result and SHALL NOT register it: 4401 for unauthenticated or `hello` timeout, 4403 for forbidden (wrong CSRF token or role in `hello`, Origin, Host), per plan X6. The hub SHALL contain no cookie, Origin, Host, CSRF or token logic (the `hello` within 3 s is enforced by security). The binary `/ws/camera` route is `vision/camera_route.py` owned by `gesture-engine` (plan §3.10, X12) and is not created in P1; it calls `SecurityPort.authenticate_ws(ws, "camera")` and `WsHub.is_subscribed` (criterion 19).
4. THE hub SHALL keep, per connection, the role, the session id and the set of subscribed topics returned by security, and SHALL support delivery to all connections, to connections with a given role, to connections subscribed to a given topic (`cursor_state` and `camera` are delivered only to subscribed connections), and to connections of one session.
5. WHEN a client message arrives, THE hub SHALL parse it as an envelope; a message that is not a JSON object with `v == 1`, a string `type` and an object `payload`, or that exceeds `WS_MAX_MESSAGE_BYTES`, SHALL close the connection with code 1007.
6. THE hub SHALL dispatch inbound messages by `type` to handlers registered with `register_handler(type, handler, roles)`; a message from a role not in `roles`, or of an unregistered type, SHALL be dropped and counted without a reply. A `demo` role connection SHALL be allowed to send only `hello`, `control` and `ping`/`pong` (plan §7.4); the hub SHALL drop any other type from it. The `control` action check (only `cancel_task` for `demo`) belongs to the security handler.
7. THE hub SHALL answer inbound `ping` with a `pong` envelope.
8. THE hub SHALL provide `broadcast_threadsafe(...)` for callers on other threads, implemented with `loop.call_soon_threadsafe`.
9. THE hub SHALL give each connection a bounded send queue of `WS_SEND_QUEUE_MAX` messages; WHEN the queue overflows, THE hub SHALL close that connection with code 1013 and SHALL NOT slow other connections.
10. THE hub SHALL keep, per connection, the topics set by the `control.subscribe` handler (values `cursor_state` and `camera`, plan §7.4) and SHALL NOT send camera frames itself (criterion 3).
11. WHEN the app shuts down, THE hub SHALL close all connections with code 1001.
12. THE hub SHALL deliver `task_update`, `permission_request`, `confirmation_resolved`, `activity` and `error` (plan §7.4 per-session routing) as follows. In demo mode, a bus payload that carries `session_id` goes only to sockets of that session, and a payload without `session_id` SHALL be dropped and counted (never broadcast). In local mode every bus payload uses `session_id = None` (plan X17: the dashboard and the overlay are one owner), and a payload goes to all sockets whose role may receive the type; routing in local mode does not use `session_id`. THE counter of dropped payloads SHALL be exposed in the hub stats.
13. THE hub SHALL remove `session_id` from every payload before it is serialized to a client; the removal SHALL NOT mutate the object published on the bus.
14. THE hub SHALL provide an admission hook, called after authentication with the session and the number of sockets that session already holds, which can refuse a new socket. THE default behaviour in demo mode SHALL refuse a socket beyond `DEMO_MAX_WS_PER_SESSION` by closing it with code 1008 (plan X6, policy violation).
15. THE hub SHALL subscribe to the bus topics and forward them with the mapping of the "Bus to WebSocket mapping" table in `design.md`: `EVT_GESTURE` to `gesture_event`, `EVT_CURSOR_STATE` to `cursor_state`, `EVT_TASK_UPDATE` to `task_update`, `EVT_ACTIVITY` to `activity`, `EVT_CONFIRMATION_REQUESTED` to `permission_request`, `EVT_CONFIRMATION_RESOLVED` to `confirmation_resolved`, and `system_status` as follows (plan §7.4: there are no separate WebSocket types for module status, settings, consent, click lock, e-stop or browser status). THE `system_status` payload SHALL be the full `GET /api/status` body (Requirement 12.3): `version`, `modules`, `settings`, `consent`, `estop`, `browser` and `speech_mode`. THE hub SHALL rebuild it with the status aggregator and re-send it on `EVT_MODULE_STATUS`, `EVT_SETTINGS_CHANGED`, `EVT_CLICK_LOCK_CHANGED`, `EVT_ESTOP` and `EVT_BROWSER_STATUS`. In demo mode a trigger whose payload carries a `session_id` (for example a consent change, plan X18) re-sends it only to that session, and any other trigger re-sends it to every demo session with that session's own snapshot; in local mode it goes to all `dashboard` and `overlay` sockets. A `demo` connection SHALL receive `system_status`, `task_update`, `permission_request`, `confirmation_resolved`, `activity`, `error` and `pong` of its own session, and SHALL never receive `gesture_event`, `cursor_state`, `whisp_state` or camera frames (plan §7.4).
16. THE hub SHALL be the only sender of `/ws/events` messages and SHALL forward gesture and cursor data to the UI only, never into Fusion (plan §7.4). `whisp_state` SHALL be sent through the hub's public `broadcast` by `PresenceController` (owned by `frontend-experience`); the hub SHALL NOT compute it.
17. A test SHALL assert the exact key set and value types of the envelope for every outbound message type, that unauthenticated sockets never receive a broadcast, the close codes of criteria 3, 5 and 14, the per-session routing and the dropped-and-counted rule in both modes, the `system_status` content and its re-send on each of the five triggers, the replay of criterion 18, `is_subscribed`, `send_to_session` (criterion 20), and that `session_id` never appears in serialized output.
18. AFTER a successful `authenticate_ws` (which includes `hello`), THE hub SHALL replay to that socket (plan §7.4, X16): the current `system_status`, the latest `task_update` of the session's active or most recent task, and any pending `permission_request` with its original `expires_at` (a request whose `expires_at` has passed is not replayed). There is no other replay. THE hub SHALL keep these three items per session in a bounded cache fed from the bus (one `task_update` slot, one pending `permission_request` slot, one `system_status` slot per session; a `confirmation_resolved` for the pending request clears its slot) and SHALL delete the cache entry of a session when the session is purged, by registering a `SessionPurgeHook` through `SecurityPort.register_purge_hook`. In local mode the cache key is the owner key `None` (plan X17). THE cache SHALL hold only what the hub already sends to that session and SHALL NOT be written to disk.
19. THE hub SHALL provide `is_subscribed(session_id, topic) -> bool` (plan §3.10), true when at least one open socket of that session has subscribed to `topic` through `control.subscribe`.
20. THE hub SHALL provide `send_to_session(session_id, type, payload, correlation_id=None)` (plan X22) as the only way a module other than the topic-driven hub paths sends an `/ws/events` message (used later by `voice_gateway` for the partial-transcript echo, which has no bus topic). In local mode, `session_id None` SHALL send to all `dashboard` sockets. In demo mode it SHALL send only to the sockets of that session, and `None` SHALL be dropped and counted like a bus payload without `session_id` (criterion 12). The message SHALL go through `make_envelope` (type allow-list, `session_id` stripped from a copy) and through the same size check and bounded send queue as every other outbound message (an oversize payload raises `ValueError`; a full queue closes that socket with 1013). It SHALL deliver to no socket of another session.
21. THE hub SHALL NOT route typed text. Typed text enters only through `POST /api/task` (plan X19); the hub registers no typed-command handler and no scaffold code sends or accepts typed text as a WebSocket `voice_event`.

### Requirement 11: Security integration points

**User Story:** As the security developer, I want defined hooks in `main.py` and the hub, so that P2 can plug sessions, checks and security headers in without changing scaffold code.

#### Acceptance Criteria

1. THE `backend/core/security_port.py` module SHALL define the `SecurityPort` protocol with the members listed in `design.md`: `install(app)`, `require_session`, `require_role(*roles)`, `authenticate_ws(ws, channel)` (returning a session or a rejection with close code 4401 or 4403), `issue_launch_token(role)`, `register_purge_hook(fn)` (a `SessionPurgeHook`, plan X1; `FailClosedSecurity` accepts and never calls it) and `status()`.
2. THE `FailClosedSecurity` default SHALL answer every session check with HTTP 401 and the plan §7.3 error body with code `unauthenticated`, every WebSocket authentication with a rejection carrying close code 4401, and SHALL raise `SecurityNotInstalled` from `issue_launch_token`.
3. THE `create_app` function SHALL call `security.install(app)` before any router or static mount is added, so security middleware is outside every route and static file, and SHALL attach `Depends(security.require_session)` to every router under `/api`.
4. THE `main.py` SHALL contain no token, cookie, CSRF, Origin or Host validation logic and no security-header logic.
5. A test SHALL inject a fake `SecurityPort`, enumerate all registered routes, and assert that each `/api` route has the session dependency, that `/healthz` has none, and that the fake's `install`, `require_session` and `authenticate_ws` are each called.
6. THE `backend/core/` package SHALL NOT import from `backend/security/`; `backend/security/` imports the port and core modules.
7. THE `SecurityPort` SHALL be the same instance for the app and the launcher, so launch tokens and sessions use one session manager.

### Requirement 12: App assembly, health, mounts and middleware hooks

**User Story:** As a developer, I want a FastAPI app factory with a defined lifecycle, mode-specific mounts and named middleware hook points, so that later specs register their modules without editing the core.

#### Acceptance Criteria

1. THE `backend/main.py` SHALL expose `create_app(settings=None, security=None)` returning a FastAPI app, and SHALL define the module-level `app = create_app()` (plan X23). Uvicorn (the local launcher and the Docker command) SHALL run `backend.main:app` without `--factory`; tests SHALL call `create_app()` with explicit settings. Importing `backend.main` SHALL NOT start hardware, threads, sockets, subprocesses or network access: creating the module-level app object is the only import-time work, and all startup work (log filter, data dir, loop binding, hooks, mode loaders) stays in the lifespan. Its lifespan SHALL on startup install the log filter, ensure the data dir exists (local mode only), bind the event bus and hub to the running loop, create the status aggregator, and run registered startup hooks in order; on shutdown run shutdown hooks in reverse order, close the hub, and close the bus. The startup guards of Requirement 3 SHALL run before the app object is returned.
2. THE app SHALL expose an unauthenticated `GET /healthz` returning exactly `{"status": "ok", "mode": <mode>, "version": <version>}` and nothing else (no counters, no secrets, no user data), in both modes (plan §7.3).
3. THE `GET /api/status` route SHALL return `{version, modules, settings, consent, estop, browser, speech_mode}` (plan §7.3, X5) where `modules` contains exactly the seven keys `gesture`, `voice`, `fusion`, `orchestrator`, `security`, `execution`, `llm`, each a `ModuleStatus {state, detail, since}`; `settings` is the settings object `{camera_enabled, mic_enabled, gesture_control_armed, wake_word_enabled, speech_mode}` owned by `security-permissions` (plan §7.6); `estop` is `{engaged, since, source}`. THE status aggregator SHALL build this body and the hub SHALL send the identical body as `system_status` (Requirement 10.15). `settings`, `consent`, `estop`, `browser` and `speech_mode` SHALL be null until their owning module registers a provider, and the dashboard store SHALL read settings from `system_status`.
4. THE status aggregator SHALL accept `register_provider(module, callable)` and `register_extra(field, callable)` for the fields `settings`, `consent`, `estop`, `browser` and `speech_mode`; extras take the `session_id` so that demo-safe values and that session's own consent can be returned (plan §7.3); a module without a provider SHALL report state `off` with detail `not_installed`; `security` SHALL report `SecurityPort.status()`; WHEN a provider raises, THE aggregator SHALL report that module as `error` with the exception class name as detail and the route SHALL still return 200. In demo mode, hardware-backed modules without a provider therefore report `off` with `not_installed`.
5. THE app SHALL serve static content from one mount table owned by `create_app` (plan X7), filled by mode: in local mode the built dashboard `frontend/dist` at `/` with single-page fallback (the Vite build uses `assetsDir = "app"`), `overlay/renderer/` at `/overlay/`, and `assets/` at `/assets/`; in demo mode the judge page `demo/` at `/` (index fallback) and `assets/` at `/assets/`. A path that is not in the table for the current mode SHALL return 404. No mount SHALL shadow `/api`, `/ws` or `/healthz`. THE scaffold SHALL own the only mounting mechanism: `mount_static` is the one function that serves a directory, and a table entry has a path, a directory and an owner. In demo mode the entry for `/` is declared by the scaffold and served from `demo/`; the `demo-mode` spec supplies the content and its `install(app, mounts)` hook (called by `create_app` after `security.install`, lazily imported, absent in P1). `install` SHALL only register files and hooks it is given: it may add entries for paths that are not yet in the table through `mounts.add(path, directory, owner)` and may add lifecycle hooks, and a second entry for an existing path SHALL raise `MountConflict` at startup. No spec other than the scaffold calls `app.mount` or constructs a static-file handler.
6. IN local mode THE app SHALL reject any HTTP or WebSocket request whose client address is not loopback with HTTP 403 or WebSocket close code 1008, using a guard independent of security. THIS guard (`LoopbackGuard`) is the startup-time implementation of the bind rule of plan §8.1 (the server binds `127.0.0.1` only) as a backstop for a server started with another host; it is not a new contract and does not replace the Host check of security. IN demo mode THE guard SHALL NOT be installed (Cloud Run clients are not loopback); client addressing and Host/Origin checks belong to security.
7. THE app SHALL reject request bodies larger than `MAX_REQUEST_BODY_BYTES` with HTTP 413 before routing.
8. THE app SHALL define these middleware hook points, in outer-to-inner order: loopback guard (local only), body limit, then `security.install(app)`, which is where `security-permissions` adds Host/Origin/CSRF/CORS handling, the error-body mapping, and the response security headers (Content-Security-Policy, `X-Content-Type-Options`, `Referrer-Policy`, plan §8.7 item 9). The scaffold SHALL NOT implement those headers. Interim rule (gap G14): the hook point is `SecurityPort.install`; the plan names no hook name.
9. THE app SHALL define no REST route or WebSocket type outside plan §7.3 and §7.4. THE only routes created by P1 are `GET /healthz`, `GET /api/status` and the WebSocket endpoint `/ws/events`. The `/ws/camera` route is created by `gesture-engine` (`vision/camera_route.py`, plan §3.10, X12), and the REST routes of plan §7.3 other than these are created by their owning specs.
10. THE app SHALL expose `app.state.lifecycle.add(name, startup, shutdown)` and `app.state.mode_loaders` through which local-mode hardware modules are registered by later specs. In demo mode the loaders list SHALL be ignored and nothing from it SHALL be imported.
11. IN demo mode THE app SHALL be built with `/docs`, `/redoc` and `/openapi.json` disabled (plan X7), so those paths return 404 and no OpenAPI schema is served; in local mode the framework defaults apply. A test SHALL assert the three paths return 404 in demo mode and are not routes of the app.
12. THE file `backend/core/input_router.py` is reserved: it is created in P3 and owned by `ai-orchestrator` (plan §2.4, §3.10, X9). P1 SHALL NOT create it, and no P1 module SHALL import it; the hub, bus and status code receive the typed-input path only through the routes and bus topics of their owners.

### Requirement 13: Launcher (local mode only)

**User Story:** As a user, I want one command to start the backend, the dashboard and the overlay shell on my Windows machine, so that I can run the local demos without managing processes.

#### Acceptance Criteria

1. THE command `uv run python -m backend.launcher`, run from the repo root, SHALL start the backend, open the dashboard in Chrome, and start the Electron overlay when it is installed.
2. THE launcher SHALL run in this order: `ensure_dpi_aware()`, load and validate settings (mode must be `local`), run prerequisite checks, verify the port is free, start uvicorn in the same process bound to `127.0.0.1`, wait until the server reports started (up to `LAUNCHER_READY_TIMEOUT_S`), request two launch tokens (`dashboard`, `overlay`) from `SecurityPort.issue_launch_token`, open the dashboard, start the overlay, then wait.
3. THE launcher SHALL request the tokens only after the server is ready and immediately before starting the consumers, so the 60 s TTL starts when they are needed.
4. THE dashboard SHALL be opened in Chrome at the served origin with the dashboard token in the URL fragment (`#launch=<token>`); THE overlay SHALL receive the other token, the base URL and the effective `GHOST_SIZE_PX` (plan X13) only through environment variables set for the Electron process, never through its command line.
5. WHEN `SecurityPort.issue_launch_token` raises `SecurityNotInstalled` (before P2), THE launcher SHALL log one notice, start the shell without tokens, and open the plain URL. This SHALL be the only token-less path.
6. THE launcher SHALL support the flags `--no-overlay`, `--no-dashboard`, `--dev` (run the Vite dev server and open `http://localhost:5173`) and `--port`.
7. WHEN the user presses Ctrl+C or the console closes, THE launcher SHALL set the server to exit, terminate the overlay (killing it after `OVERLAY_TERMINATE_GRACE_S`), run lifespan shutdown, and exit with code 0. WHEN the backend stops unexpectedly, THE launcher SHALL terminate the overlay and exit with code 1. WHEN only the overlay exits, THE backend SHALL keep running.
8. THE launcher SHALL NOT close the user's Chrome dashboard tab or window on shutdown.
9. THE launcher SHALL use the exit codes in the "Launcher exit codes" table of `design.md`.
10. DEMO mode SHALL have no launcher. THE launcher SHALL exit with code 4 and a message when `WHISPHAND_MODE=demo`. The container runs uvicorn directly with the command defined by `cloud-run-deployment`; this spec defines only the entry point `backend.main:app` (module-level `app = create_app()`, plan X23), run WITHOUT `--factory`.
11. THE launcher tests SHALL use fakes for uvicorn, Chrome and Electron processes and SHALL assert the call order, the token placement, the exit codes and the shutdown sequence.

### Requirement 14: Prerequisites and environment edge cases

**User Story:** As a Windows user with a OneDrive-synced repo, I want clear messages when something is missing or blocked, so that I can fix it without reading code.

#### Acceptance Criteria

1. WHEN the backend port is in use, THE launcher SHALL exit with code 2, name the port, and suggest `--port`. It SHALL NOT pick another port silently, because the allowed Origin list depends on the port. The port check SHALL NOT use `SO_REUSEADDR`.
2. WHEN Chrome is not found, THE launcher SHALL exit with code 3 with install instructions unless `--no-dashboard` is set. WHEN Chrome is older than `MIN_CHROME_MAJOR` (139), THE launcher SHALL continue and log a warning that on-device speech is unavailable and typed commands are the fallback.
3. WHEN Electron is not installed (no `overlay/node_modules` Electron binary), THE launcher SHALL skip the overlay with a one-line notice and the dashboard SHALL work normally.
4. WHEN `uv` or `pnpm` is missing, THE prerequisite checker SHALL report which one, give the install command, and exit with code 5 when invoked as a standalone check. THE launcher SHALL require `pnpm` only for `--dev`.
5. THE prerequisite checker SHALL be a standard-library-only script (`python backend/tools/prereqs.py`) so it works before dependencies are installed. It SHALL check Python 3.11+, uv, pnpm, Node, Git, Chrome version, Electron binary presence, the Windows `LongPathsEnabled` setting, and whether the repo path is inside OneDrive.
6. WHEN the repo path is inside OneDrive, THE checker SHALL print an informational notice about sync of `.venv` and `node_modules`; WHEN the data dir is inside OneDrive, THE settings validation SHALL fail (Requirement 1.7).
7. WHEN `LongPathsEnabled` is not 1, THE checker SHALL warn and print the registry and `git config core.longpaths` steps for the user to apply. THE scaffold SHALL NOT change git or registry settings itself.
8. WHEN starting Chrome or Electron fails with an OS error (for example access denied or a file blocked by antivirus), THE launcher SHALL print a message that names the executable and suggests an antivirus exclusion for the repo folder, SHALL exit with code 3 for Chrome, and SHALL continue without the overlay for Electron.
9. WHEN `.env` is absent or `GEMINI_API_KEY` is empty in local mode, THE launcher SHALL continue and print one notice that task execution needs a key and the first-run model selection step; it SHALL NOT fail.

### Requirement 15: First-run Gemini model selection

**User Story:** As a developer, I want a first-run step that picks a currently available Flash-class model for my key, so that the project does not depend on a model id that may have been retired.

#### Acceptance Criteria

1. THE tool `python -m backend.tools.select_gemini_model` SHALL list the models available to the configured `GEMINI_API_KEY` using the Gemini REST models list over HTTPS, and SHALL NOT import `google-genai` (only `GeminiClient` may, plan §7.8 rule 5).
2. THE tool SHALL show only models that support content generation, mark Flash-class and Flash-Lite-class ids as recommended, and let the user choose by number or by `--model <id>`. IF no Flash-class model is listed, THEN it SHALL show all generation-capable models and ask for a choice.
3. THE tool SHALL record the chosen id as `GEMINI_MODEL=<id>` in the repo-root `.env`, creating the file if needed, preserving every other line, and writing atomically. It SHALL NOT print or log the key, and SHALL send it only in an HTTP header.
4. THE tool SHALL handle a missing key, a 401 or 403 response, a network failure and an empty model list with a clear message and a non-zero exit code, without printing the key or response bodies that echo it.
5. THE README and `docs/kiro-usage.md` SHALL state that model ids and free-tier quotas change, that the tool must be re-run when the startup preflight (owned by `ai-orchestrator`) reports the model missing, and that a paid tier is advised for the final demo and the judging period (plan §6, §13.2).
6. THE parser, the `.env` writer and the error mapping SHALL be unit tested with canned responses and no network access.
7. NO model id SHALL be hard-coded in `config.py`, specs or application code.

### Requirement 16: pnpm workspace and dashboard shell

**User Story:** As a frontend developer, I want a pnpm workspace with a Vite dashboard shell, a dev proxy and one Vitest setup that also runs plain-JS tests, so that later specs only add components and modules.

#### Acceptance Criteria

1. THE repo root SHALL contain `package.json` (private, scripts and root dev dependencies vitest and jsdom only), `pnpm-workspace.yaml` listing `frontend` and `overlay`, and one root Vitest configuration with two projects: `dashboard` (jsdom, `frontend/src/**/*.test.{ts,tsx}`) and `plain` (jsdom, `tests/js/**/*.test.js`, covering `overlay/renderer/` and `demo/` modules). Interim rule (gap G15): the plan §5 tree lists the root `package.json` and `pnpm-workspace.yaml` but neither `vitest.config.ts` nor `tests/js/`; JS tests live outside `demo/` and `overlay/renderer/` because the backend serves those folders as static content.
2. THE `frontend/package.json` SHALL declare react 18, react-dom, zustand, framer-motion, tailwindcss (v3, to match `tailwind.config.js` of plan §5), vite, typescript, and dev dependencies vitest, jsdom and @testing-library/react, and SHALL define the scripts `dev`, `build`, `typecheck` and `test`.
3. THE dashboard SHALL be one route: `src/main.tsx` renders `routes/Dashboard.tsx`. THE frontend SHALL contain no Overlay route, no `Overlay.tsx` and no router library.
4. THE Vite dev server SHALL proxy `/api` and `/ws` (with WebSocket upgrade) to `http://127.0.0.1:<BACKEND_PORT>` with `changeOrigin` enabled, listen on `localhost:5173` only, and the build SHALL set `assetsDir` to `app` (Requirement 12.5).
5. THE shell SHALL show the product name and a connection line ("waiting for session") and SHALL NOT read, store or log the `#launch=` fragment; that belongs to `frontend-experience`.
6. THE `frontend/src/types/index.ts` SHALL define TypeScript mirrors of the Requirement 8 models (as listed in 8.8), the WS envelope, the `PermissionRequestPayload` and the status response (including `settings`), with an `isWsEnvelope` guard.
7. THE Vitest setup SHALL run with `pnpm test` from the root and `pnpm --dir frontend test`; there SHALL be at least one test for the Dashboard shell and one for the envelope guard.
8. THE `pnpm --dir frontend build` output SHALL be servable by the backend at `/` (Requirement 12.5), and `pnpm --dir frontend typecheck` SHALL pass with `strict` enabled.

### Requirement 17: Overlay Electron shell

**User Story:** As the frontend developer, I want a plain-JavaScript Electron package that loads the overlay renderer, so that the ghost and card window can be added without changing the launch mechanism.

#### Acceptance Criteria

1. THE `overlay/package.json` SHALL list `electron` as a dev dependency of the overlay package only, with `"main": "main.js"` and a `start` script, and SHALL have no build step, no TypeScript and no bundler. THE repo SHALL contain no `main.ts`, `preload.ts` or React overlay route.
2. THE `overlay/main.js` SHALL read `WHISPHAND_BASE_URL` and `WHISPHAND_LAUNCH_TOKEN`, open one ordinary window that loads `<WHISPHAND_BASE_URL>/overlay/ghost.html`, and quit when the window closes. It SHALL NOT implement frameless, transparent, always-on-top, click-through, tray or global hotkey behaviour; those belong to `frontend-experience`.
3. THE `overlay/preload.js` SHALL expose the token and base URL to the renderer through `contextBridge` only; THE token SHALL NOT appear in the URL, the command line or any log.
4. THE `overlay/renderer/` folder SHALL contain a minimal `ghost.html` and a plain ES-module `common.js` with a bridge reader function; both use no framework and no third-party script.
5. THE overlay package SHALL be optional: the repo works with the Electron dependencies uninstalled (Requirement 14.3).
6. THE pnpm configuration SHALL allow the Electron install script to run (explicit allowlist of the `electron` build script), and the README SHALL document the symlink workaround (`node-linker=hoisted`) for OneDrive failures.

### Requirement 18: Demo page and assets shells

**User Story:** As the demo-mode and frontend developer, I want plain HTML/CSS/JS shells for the judge page and the shared assets, so that later specs fill them without adding a framework or a build step.

#### Acceptance Criteria

1. THE `demo/` folder SHALL contain `index.html`, `app.js` and `app.css`, plain HTML/CSS/JS, no framework, no bundler, no third-party script, font or analytics, and loading only same-origin files. THE shell SHALL show the product name and the label "simulated, nothing is sent"; its content is owned by `demo-mode`.
2. THE `assets/` folder SHALL contain `theme.css` (design tokens as CSS custom properties for the dark theme), `ghost/ghost.svg`, and `ghost/ghost-states.css` (class names for the states `listening`, `thinking`, `executing`, `confirming`, `success`, `error`, `blocked`; `idle` is hidden). Art and animation are refined by `frontend-experience`.
3. A plain-JS test under `tests/js/` SHALL import one exported function from `overlay/renderer/common.js` and one from `demo/app.js` under jsdom to prove the `plain` Vitest project works, and a static test SHALL assert that no HTML file in `demo/`, `overlay/renderer/` or `assets/` references an `http(s)://` URL or a CDN.
4. THE demo shell SHALL render dynamic text only with `textContent` (plan §8.7 item 9).

### Requirement 19: Kiro agents, hooks and evidence folders

**User Story:** As a hackathon participant, I want the Kiro custom agents, hooks and evidence folders in place from day one, so that Kiro usage is demonstrable.

#### Acceptance Criteria

1. THE folder `.kiro/agents/` SHALL contain four custom agents from the blueprint: `vision-engineer`, `agent-systems-engineer`, `qa-engineer`, `security-engineer`. Each SHALL state its purpose and scope only (see `design.md`), name the plan as the authority, and forbid editing `docs/architecture-plan.md`.
2. THE folder `.kiro/hooks/` SHALL contain hooks created with the `createHook` mechanism: Python lint on save, Python unit tests on save, frontend typecheck and tests on save, and a spec-sync reminder when `docs/architecture-plan.md` is saved.
3. THE hooks SHALL be non-destructive: they SHALL run only lint, typecheck and tests, SHALL use no network, SHALL set a timeout, and SHALL NOT modify files. THE spec-sync hook SHALL use an `agent` action that appends a reminder prompt.
4. THE docs SHALL include `docs/kiro-usage.md` (stub headings for specs, steering, hooks, agents, MCP, and what each phase used) and the folder `docs/kiro-evidence/` with a `README.md` describing what to save there.
5. THE agent files, hook files and evidence folder SHALL be tracked by git (Requirement 1.3).

### Requirement 20: Documentation and prerequisites checklist

**User Story:** As a new contributor or judge, I want a README and a prerequisites checklist, so that I can run the project on Windows or try the hosted demo in a few steps.

#### Acceptance Criteria

1. THE `README.md` SHALL follow the outline in `design.md`: what it is, the hosted demo link (filled in after the first deploy and marked "pending" until then), privacy summary, prerequisites, quick start with the uv sync variants, first-run Gemini model selection, Gmail profile setup pointer, running tests, project layout, the Cloud Run section (a pointer to `deploy/cloudrun.md` owned by `cloud-run-deployment`, stating that demo mode has no launcher), Kiro usage, demo pointers, troubleshooting, license.
2. THE prerequisites checklist SHALL list: Windows 10 or 11, Chrome 139 or newer, Python 3.11+ (upper bound per wheels), uv, pnpm, Node (LTS, for Vite and Electron), Git, Playwright Chrome channel (uses the installed Chrome; no browser download unless Chrome is missing), a Gemini API key, and the optional long-path setting.
3. THE README SHALL note that the repo lives in OneDrive on the development machine, that runtime data lives in `%LOCALAPPDATA%\WhispHand` outside OneDrive, and that `.venv` and `node_modules` may be slow to sync.
4. THE README SHALL contain the single local run command and the troubleshooting table for the edge cases of Requirement 14.
5. THE README SHALL NOT claim features that are not implemented and SHALL mark each phase's status against plan §12.

### Requirement 21: Verification

**User Story:** As the team, I want the scaffold verified by automated tests that need no network or hardware, so that later phases build on a green base.

#### Acceptance Criteria

1. THE backend suite SHALL include: config defaults test (equal to the plan), startup guard tests, forbidden dependency test, requirements drift test, secret redaction and canary test, event bus topic-set and cross-thread tests, data-only model tests, contract snapshot and mirror tests, hub envelope, routing, `system_status` and replay tests, security-port guard test, status aggregation test, mount-table and demo docs-disabled tests, import-graph tests, launcher fake-process tests, hygiene scan test (AT-15), and model-selection unit tests.
2. THE frontend suite SHALL include the Vitest tests of Requirements 16.7 and 18.3.
3. THE suite SHALL pass on a machine with no network, no camera, no Electron, no Chrome and no hardware package (the launcher is tested with fakes; the Windows DPI test is skipped on non-Windows; the drift test is skipped without uv).
4. THE phase SHALL end with `ruff check` clean, backend tests green, `pnpm test` and `pnpm --dir frontend typecheck` green, and a manual smoke run of the launcher recorded under `docs/kiro-evidence/`.
5. THE final task SHALL list, for each later spec, which scaffold hooks it must use (handoff notes), without implementing them.
