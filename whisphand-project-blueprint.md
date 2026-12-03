# SYNAPSE — Complete Engineering Blueprint

> **Kiroween 2026 Hackathon** · 14-Day Sprint · Nov 10–23, 2026
> Multimodal Computer Assistant with Voice + Gesture Control

---

## 1. What You're Actually Building

SYNAPSE is a **desktop AI assistant** that lets users control their computer through hand gestures and voice commands — and crucially, combines both inputs to understand context-dependent instructions like *"Reply to this"* (while pointing at an email).

### The Three Demo Workflows (Your Judging Criteria)

| Demo | What It Proves | Difficulty |
|------|---------------|------------|
| **A — Gesture Control** | Cursor movement, pinch-click, scroll via webcam | Medium |
| **B — Voice Control** | "Open Gmail and draft an email to my professor" | Medium |
| **C — Multimodal (Signature)** | Point at email + "Reply to this" → AI identifies target, drafts reply, user confirms | **Hard** |

Demo C is the make-or-break moment. Everything else is infrastructure for it.

---

## 2. Architecture Overview

```mermaid
flowchart TD
    subgraph Frontend["React + TypeScript Frontend"]
        Dashboard["Dashboard UI"]
        CameraPanel["Camera Feed Panel"]
        VoicePanel["Voice Panel"]
        AgentPanel["Agent Status Panel"]
        PermPanel["Permission Panel"]
    end

    subgraph InputLayer["Input Layer"]
        Webcam["OpenCV + MediaPipe\nHand Tracking"]
        Mic["Web Speech API\nVoice Recognition"]
    end

    subgraph Backend["FastAPI Backend"]
        GestureEngine["Gesture Engine\n(State Machine)"]
        VoiceEngine["Voice Engine\n(Intent Parser)"]
        FusionEngine["Multimodal Fusion\n(Event Synchronizer)"]
        Orchestrator["AI Orchestrator\n(Task Planner)"]
        ScreenCtx["Screen Context\n(pyautogui + a11y)"]
    end

    subgraph Execution["Execution Layer"]
        MCP["MCP Server\n(Tool Registry)"]
        Playwright["Playwright\n(Browser Automation)"]
        PyAutoGUI["PyAutoGUI\n(Desktop Control)"]
        Safety["Safety Agent\n(Permission Gate)"]
    end

    Webcam --> GestureEngine
    Mic --> VoiceEngine
    GestureEngine --> FusionEngine
    VoiceEngine --> FusionEngine
    FusionEngine --> Orchestrator
    ScreenCtx --> Orchestrator
    Orchestrator --> MCP
    MCP --> Playwright
    MCP --> PyAutoGUI
    Safety --> MCP
    Frontend <--> Backend
```

---

## 3. Tech Stack — Final Decisions

### Backend (Python 3.11+)

| Component | Technology | Why |
|-----------|-----------|-----|
| Web framework | **FastAPI** | Async, WebSocket support, fast |
| Hand tracking | **MediaPipe Hands** | Google's pre-trained, 21 landmarks, runs locally |
| Camera capture | **OpenCV (cv2)** | Standard, reliable webcam access |
| Cursor control | **PyAutoGUI** | Cross-platform mouse/keyboard automation |
| Speech-to-text | **Web Speech API** (browser-side) | Zero setup, works in Chrome, free |
| Intent parsing | **Gemini API** (or OpenAI) | LLM converts transcript → structured JSON |
| Browser automation | **Playwright** | Headful browser control, element selection |
| Screen context | **pyautogui** + **pywinauto** (Windows) | Window info, screenshot, UI element detection |
| MCP server | **FastMCP** (Python SDK) | Standard MCP protocol implementation |
| Testing | **pytest** + **Hypothesis** | Unit + property-based testing |
| Task orchestration | **CrewAI** or custom agent loop | Multi-agent task decomposition |

### Frontend (TypeScript)

| Component | Technology | Why |
|-----------|-----------|-----|
| Framework | **React 18** + **TypeScript** | Standard, fast development |
| Build tool | **Vite** | Fast HMR, modern bundling |
| Styling | **Tailwind CSS** | Rapid UI development |
| State management | **Zustand** | Lightweight, simple |
| WebSocket | **Native WebSocket** | Real-time backend communication |
| Camera display | **HTML5 Canvas** | Render processed frames with landmarks |
| Voice UI | **Web Speech API** | `SpeechRecognition` interface |
| Animations | **Framer Motion** | Smooth state transitions |

### Infrastructure

| Component | Technology |
|-----------|-----------|
| Package manager (Python) | **uv** |
| Package manager (JS) | **pnpm** |
| IDE | **Kiro** |
| Version control | **Git + GitHub** |
| CI testing | **GitHub Actions** (optional) |

---

## 4. Project Structure

```
synapse/
├── .kiro/                          # Kiro IDE configuration
│   ├── specs/                      # Kiro Specs (feature specifications)
│   │   ├── gesture-engine.md
│   │   ├── voice-engine.md
│   │   ├── multimodal-fusion.md
│   │   ├── ai-orchestrator.md
│   │   ├── execution-layer.md
│   │   └── security-permissions.md
│   ├── steering/                   # Kiro Steering rules
│   │   ├── product.md              # Product rules and constraints
│   │   ├── architecture.md         # Architecture decisions
│   │   └── security.md             # Security policies
│   ├── agents/                     # Kiro Custom Agents
│   │   ├── vision-engineer.md
│   │   ├── agent-systems-engineer.md
│   │   ├── qa-engineer.md
│   │   └── security-engineer.md
│   └── hooks/                      # Kiro Hooks (automation)
│       ├── on-vision-change.md
│       ├── on-agent-change.md
│       └── on-test-fail.md
│
├── backend/                        # FastAPI Python backend
│   ├── pyproject.toml
│   ├── main.py                     # FastAPI app entry point
│   ├── config.py                   # Settings and environment
│   ├── vision/                     # Computer Vision module
│   │   ├── __init__.py
│   │   ├── hand_tracker.py         # MediaPipe hand detection
│   │   ├── gesture_recognizer.py   # Gesture state machine
│   │   ├── cursor_controller.py    # Screen coordinate mapping
│   │   └── camera_manager.py       # Webcam lifecycle
│   ├── voice/                      # Voice processing module
│   │   ├── __init__.py
│   │   ├── intent_parser.py        # LLM-based intent extraction
│   │   └── command_schema.py       # Structured command models
│   ├── fusion/                     # Multimodal fusion module
│   │   ├── __init__.py
│   │   ├── event_sync.py           # Time-window event matching
│   │   ├── input_resolver.py       # Combined intent resolution
│   │   └── models.py               # Shared data models
│   ├── orchestrator/               # AI task orchestration
│   │   ├── __init__.py
│   │   ├── planner.py              # Task decomposition
│   │   ├── executor.py             # Plan execution engine
│   │   ├── agents.py               # Runtime agent definitions
│   │   └── state.py                # Task state tracking
│   ├── execution/                  # Computer action layer
│   │   ├── __init__.py
│   │   ├── browser.py              # Playwright browser control
│   │   ├── desktop.py              # PyAutoGUI desktop actions
│   │   └── screen_context.py       # Active window + screenshot
│   ├── mcp_server/                 # MCP tool server
│   │   ├── __init__.py
│   │   ├── server.py               # MCP server setup
│   │   └── tools.py                # Tool definitions
│   ├── security/                   # Permission and safety
│   │   ├── __init__.py
│   │   ├── permissions.py          # Action allowlist
│   │   ├── confirmation.py         # User confirmation flow
│   │   └── privacy.py              # Camera/mic privacy controls
│   └── tests/                      # Backend tests
│       ├── conftest.py
│       ├── test_gesture.py
│       ├── test_intent_parser.py
│       ├── test_fusion.py
│       ├── test_orchestrator.py
│       ├── test_security.py
│       └── test_properties.py      # Hypothesis property-based tests
│
├── frontend/                       # React TypeScript frontend
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   ├── index.html
│   ├── src/
│   │   ├── main.tsx
│   │   ├── App.tsx
│   │   ├── components/
│   │   │   ├── Dashboard.tsx        # Main layout
│   │   │   ├── CameraPanel.tsx      # Webcam + landmarks
│   │   │   ├── VoicePanel.tsx       # Voice status + transcript
│   │   │   ├── AgentPanel.tsx       # Task execution status
│   │   │   ├── ActivityLog.tsx      # Action history
│   │   │   ├── PermissionModal.tsx  # Confirmation dialogs
│   │   │   └── Settings.tsx         # Camera/mic/permissions
│   │   ├── hooks/
│   │   │   ├── useWebSocket.ts      # Backend connection
│   │   │   ├── useVoice.ts          # Web Speech API wrapper
│   │   │   └── useCamera.ts         # Camera stream management
│   │   ├── stores/
│   │   │   └── appStore.ts          # Zustand global state
│   │   ├── services/
│   │   │   └── api.ts               # REST + WS client
│   │   ├── types/
│   │   │   └── index.ts             # Shared TypeScript types
│   │   └── styles/
│   │       └── globals.css          # Tailwind + custom styles
│   └── public/
│       └── favicon.svg
│
├── docs/                           # Documentation
│   ├── kiro-usage.md               # Kiro feature evidence
│   ├── architecture.md             # System design doc
│   └── demo-script.md              # Demo walkthrough
│
├── .github/
│   └── workflows/
│       └── test.yml                # CI pipeline (optional)
│
├── .gitignore
├── README.md                       # Project README
└── LICENSE
```

---

## 5. Dependency List (What to Install)

### Python (backend/pyproject.toml)

```toml
[project]
name = "synapse-backend"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "fastapi>=0.104",
    "uvicorn[standard]>=0.24",
    "websockets>=12.0",
    "opencv-python>=4.8",
    "mediapipe>=0.10",
    "pyautogui>=0.9",
    "pywinauto>=0.6",         # Windows UI automation
    "playwright>=1.40",
    "google-generativeai>=0.3",  # Gemini API for intent parsing
    "mcp>=1.0",                  # MCP SDK
    "pydantic>=2.5",
    "python-dotenv>=1.0",
    "pillow>=10.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=7.4",
    "hypothesis>=6.90",
    "pytest-asyncio>=0.23",
    "ruff>=0.1",
]
```

### JavaScript (frontend/package.json core deps)

```json
{
  "dependencies": {
    "react": "^18.2",
    "react-dom": "^18.2",
    "zustand": "^4.4",
    "framer-motion": "^10.16"
  },
  "devDependencies": {
    "@types/react": "^18.2",
    "typescript": "^5.3",
    "vite": "^5.0",
    "tailwindcss": "^3.4",
    "autoprefixer": "^10.4",
    "postcss": "^8.4"
  }
}
```

---

## 6. Core Data Models (The Contracts Between Modules)

These are the JSON schemas that flow between your modules. Define them on Day 2 and stick to them.

### Gesture Event
```python
class GestureEvent(BaseModel):
    type: Literal["move", "click", "scroll", "pause", "activate"]
    position: tuple[int, int] | None      # Screen coordinates
    confidence: float                      # 0.0 – 1.0
    timestamp: float                       # Unix timestamp
    hand_landmarks: list[tuple] | None     # Raw 21 landmarks
```

### Voice Event
```python
class VoiceEvent(BaseModel):
    transcript: str
    confidence: float
    is_final: bool
    timestamp: float
```

### Parsed Intent
```python
class ParsedIntent(BaseModel):
    intent: str                            # e.g. "compose_email", "reply_email"
    application: str | None                # e.g. "gmail", "chrome"
    actions: list[str]                     # Ordered sub-actions
    parameters: dict[str, Any]             # Extracted entities
    requires_confirmation: bool
    raw_transcript: str
```

### Fused Multimodal Input
```python
class MultimodalInput(BaseModel):
    voice: VoiceEvent | None
    gesture: GestureEvent | None
    screen_target: ScreenTarget | None     # What they're pointing at
    fused_intent: ParsedIntent
    correlation_id: str                    # Links related events
    timestamp: float
```

### Task Plan
```python
class TaskStep(BaseModel):
    action: str
    tool: str                              # MCP tool name
    parameters: dict
    requires_confirmation: bool
    status: Literal["pending", "running", "done", "failed"]

class TaskPlan(BaseModel):
    goal: str
    steps: list[TaskStep]
    current_step: int
    status: Literal["planning", "confirming", "executing", "completed", "failed"]
```

---

## 7. API Contracts (Frontend ↔ Backend)

### REST Endpoints

| Method | Endpoint | Purpose |
|--------|----------|---------|
| `GET` | `/api/status` | System health + module status |
| `POST` | `/api/voice/intent` | Send transcript → get parsed intent |
| `POST` | `/api/task/confirm` | User confirms/rejects a pending action |
| `GET` | `/api/task/{id}` | Get task execution status |
| `POST` | `/api/settings` | Update camera/mic/permission settings |

### WebSocket Channels

| Channel | Direction | Payload |
|---------|-----------|---------|
| `ws://localhost:8000/ws/camera` | Backend → Frontend | Processed camera frames + landmarks |
| `ws://localhost:8000/ws/events` | Bidirectional | Gesture events, voice events, task updates, permission requests |

---

## 8. Risk Assessment — What Will Actually Be Hard

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| **Screen target identification** ("point at this email") | **High** | Critical | Use accessibility APIs (pywinauto) for supported apps; fall back to screenshot + LLM vision for others; limit Demo C to Gmail web UI |
| **Gesture-voice time sync** | Medium | High | Use a generous 2-second correlation window; deterministic, not LLM-based |
| **Web Speech API reliability** | Medium | Medium | Test early on Day 5; have Whisper API as backup |
| **Playwright + Gmail interaction** | Medium | High | Gmail DOM changes often; use `aria-label` selectors; test frequently |
| **MediaPipe cursor jitter** | Medium | Medium | Exponential moving average smoothing; dead-zone filtering |
| **Camera/mic permissions in browser** | Low | Medium | Require HTTPS or localhost; document Chrome flags |
| **Kiro feature integration** | Low | Low | Document as you go, don't batch at the end |
| **14 days isn't enough** | Medium | High | Cut Demo C scope before cutting reliability; a polished A+B beats a broken A+B+C |

> [!CAUTION]
> **The #1 risk is Demo C** — pointing at an email and having the system identify it. This requires screen-coordinate-to-UI-element mapping that's genuinely hard. Plan your fallback: if full accessibility API mapping fails, use a screenshot + Gemini Vision to identify the email under the cursor. It's slower but more reliable.

---

## 9. Kiro Feature Evidence Map

You need documented proof of using each Kiro feature. Here's exactly where each one fits:

| Kiro Feature | Where It's Used | Evidence |
|-------------|----------------|---------|
| **Specs** | 6 feature specs in `.kiro/specs/` | Screenshots of spec files with requirements + acceptance criteria |
| **Steering** | Product, architecture, security rules in `.kiro/steering/` | Screenshots showing rules enforced during development |
| **Hooks** | Auto-run tests on file changes in `.kiro/hooks/` | Screenshot of hook triggering after a code change |
| **Custom Agents** | Vision Engineer, QA Engineer, Agent Systems Engineer, Security Engineer | Screenshots of agent conversations during development |
| **MCP** | Custom MCP server with 6 tools | Code + screenshot of tools being called |
| **Crew** | Parallel module development (Days 7-9) | Screenshot of crew task delegation |
| **Property-based testing** | Hypothesis tests in `test_properties.py` | Test output showing generated edge cases |

> [!IMPORTANT]
> **Capture evidence as you build, not at the end.** Take a screenshot every time you use a Kiro feature meaningfully. Store them in `docs/kiro-evidence/`.

---

## 10. MCP Server Tool Definitions

```python
# Your MCP server exposes these tools to the AI orchestrator

@mcp.tool()
def get_active_window() -> dict:
    """Returns the title, process name, and bounds of the active window."""

@mcp.tool()
def get_screen_context(x: int, y: int) -> dict:
    """Captures a screenshot region around (x,y) and identifies UI elements."""

@mcp.tool()
def open_application(name: str) -> dict:
    """Opens a supported application (browser, email client)."""

@mcp.tool()
def search_browser(query: str) -> dict:
    """Opens Chrome and navigates to a search or URL."""

@mcp.tool()
def create_email_draft(to: str, subject: str, body: str) -> dict:
    """Creates a Gmail draft (does NOT send without confirmation)."""

@mcp.tool()
def request_confirmation(action: str, details: dict) -> dict:
    """Asks the user to confirm before executing a sensitive action."""
```

---

## 11. What You Do NOT Need

Explicit exclusions to prevent scope creep:

- ❌ Training any ML model — use pre-trained MediaPipe + LLM APIs
- ❌ Building a speech recognition engine — use Web Speech API
- ❌ Supporting every application — support Chrome/Gmail only for MVP
- ❌ Real email sending — draft creation only, never auto-send
- ❌ Gaze tracking, facial recognition, mobile apps
- ❌ Custom LLM fine-tuning — prompt engineering is sufficient
- ❌ Payment or transaction features
- ❌ Multi-monitor support (nice-to-have, not MVP)

---

## 12. Day-by-Day Checklist (Compressed)

| Day | Phase | Primary Deliverable | Kiro Feature |
|-----|-------|-------------------|--------------|
| **1** | Foundation | Repo + running frontend ↔ backend | Specs, Steering, Custom Agents defined |
| **2** | Foundation | 6 specs written, hooks configured | Hooks |
| **3** | Vision | Webcam hand tracking with landmarks | Vision Engineer agent |
| **4** | Vision | Gesture-controlled cursor + clicks | Property tests (Hypothesis) |
| **5** | Voice | Working voice input in browser | — |
| **6** | Voice | LLM intent parser (transcript → JSON) | Agent Systems Engineer |
| **7** | Fusion | Voice + gesture event synchronization | Crew (parallel dev) |
| **8** | Fusion | Screen context + target identification | — |
| **9** | Fusion | AI orchestrator pipeline working | — |
| **10** | Execution | Playwright browser automation | — |
| **11** | Execution | MCP server integrated | MCP |
| **12** | Execution | Security + property-based test suite | Full Hypothesis suite |
| **13** | Polish | React dashboard polished | — |
| **14** | Polish | 3 demos working, README, video | Evidence collection |

---

## 13. The Three Critical Path Items

These are the technical decisions that determine success or failure:

### 1. Gesture → Screen Coordinate Mapping
MediaPipe gives you normalized hand coordinates (0–1). You need to map these to screen pixels reliably.

```python
# Core formula
screen_x = int(hand_x * screen_width)
screen_y = int(hand_y * screen_height)
# + exponential smoothing to reduce jitter
smoothed_x = alpha * screen_x + (1 - alpha) * prev_x
```

### 2. Voice + Gesture Temporal Correlation
When a user points and speaks, the gesture and voice events arrive at different times. You need a correlation window.

```python
# Deterministic — NOT LLM-based
CORRELATION_WINDOW_MS = 2000

def correlate(gesture_event, voice_event):
    time_diff = abs(gesture_event.timestamp - voice_event.timestamp)
    if time_diff <= CORRELATION_WINDOW_MS:
        return FusedEvent(gesture=gesture_event, voice=voice_event)
    return None  # Treat as independent events
```

### 3. Screen Target Identification
The hardest problem. Options ranked by reliability:

| Approach | Reliability | Speed | Complexity |
|----------|------------|-------|-----------|
| **pywinauto accessibility tree** | High (native apps) | Fast | Medium |
| **Playwright DOM query** (for web) | High (web apps) | Fast | Low |
| **Screenshot + Gemini Vision** | Medium | Slow (~2s) | Low |
| **OCR on screenshot region** | Low | Medium | High |

**Recommendation:** Use Playwright DOM queries for Gmail (since Demo C is web-based). Use pywinauto for desktop window info. Fall back to Gemini Vision only when needed.

---

## 14. Budget / Credit Considerations

| Service | Usage | Estimated Cost (14 days) |
|---------|-------|------------------------|
| **Gemini API** (intent parsing) | ~500 calls/day for testing | Free tier likely sufficient |
| **MediaPipe** | Local, no API | **Free** |
| **Web Speech API** | Browser-native | **Free** |
| **Playwright** | Local automation | **Free** |
| **GitHub** | Public repo | **Free** |
| **Gemini Vision** (screen context fallback) | ~100 calls/day | Free tier likely sufficient |

> [!TIP]
> To minimize API credits: cache intent parsing results for identical transcripts during testing, use mock responses for integration tests, and only call Gemini Vision as a fallback.

---

## 15. README Structure (Day 14)

```markdown
# SYNAPSE — Multimodal Computer Assistant

> 🏆 Built for Kiroween 2026

## What It Does
[One paragraph + GIF/video]

## Demo
[3-minute video link]

## Architecture
[Architecture diagram]

## Tech Stack
[Table]

## Getting Started
[Install + run instructions]

## Kiro Features Used
[Table with screenshots]

## Development Process
[Link to docs/kiro-usage.md]

## License
MIT
```

---

## Next Steps

Your **Day 1 tasks** when you sit down to build:

1. Create the GitHub repo `synapse`
2. Scaffold the Python backend (`uv init`, FastAPI hello-world)
3. Scaffold the React frontend (`pnpm create vite`)
4. Verify frontend can call backend (`/api/status` endpoint)
5. Create `.kiro/` directory with initial specs and steering docs
6. Define your 4 custom agents in Kiro
7. Commit and push

**Start with the boring plumbing. The AI magic comes on Day 6.**
