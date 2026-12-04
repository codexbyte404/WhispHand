# WhispHand: Progress Status
**Last updated:** Thu 3 Dec 2026, 20:10 IST (machine clock).

## Direction (user, Thu 3 Dec 18:00 IST)
The full desktop WhispHand is required: Windows desktop app, floating ghost, "Hey Whisp", voice, hand tracking (pointing + pinch), multimodal fusion, Gemini orchestration, SafetyGate with confirmation/cancel/e-stop, desktop tools, Gmail identify/read/reply-preview/draft. Nothing is dropped silently. The hosted demo is P5 (if time permits).

## Time budget
- Official deadline Fri 4 Dec 2:00 PM PT = **Sat 5 Dec 03:30 IST** (about 31 hours from now). If the real cut-off is end of Thu 3 Dec IST, about 4 hours remain. **Needs your confirmation.**

## Tests: 95 passed, 0 failed (`.\.venv\Scripts\python.exe -m pytest -q`)
Includes 3 Gmail-helper tests against a Gmail-like fixture page in real headless Chrome. The 3 previously failing demo tests are fixed:
- Session purge now cancels that session's pending confirmations (`ConfirmationRegistry.purge_session`, registered as a purge hook).
- Demo WebSocket `pong` goes only to the socket that pinged (it was broadcast to every socket of the session).
- The validation test sent 8 bodies against a per-session limit of 6; the limiter runs before validation by design (plan X2), so the test now raises the limit.

## Done and verified
| Area | Status | How verified |
|---|---|---|
| Safety core (SafetyGate, hash-bound single-use grants, preview built by Security, consent + EgressGuard, e-stop, click lock, no send tool) | done | unit + API tests |
| Local app: launch-token sessions, roles dashboard/overlay, Host/Origin/CSRF, e-stop + settings + browser routes | done | `test_local_app.py` |
| Presence + Electron ghost (140 px, centred, click-through, hidden until wake) + card window for approval | done | real desktop smoke (`backend.devtools.smoke_desktop`): ghost appeared centred on wake, hid on dismiss |
| Wake word, voice gateway, stop/cancel/e-stop phrases (Web Speech in the local control panel, on-device first, cloud only with consent) | built | gateway unit tests; **real speech not yet tested** |
| Camera + MediaPipe hand tracking + cursor mapping (physical px, 200% DPI) | done | real-camera dry run (`backend.devtools.camera_check`): status ready, ~16.5 fps, hand detected, cursor mapped into 2880x1920; mouse recorded, not moved |
| Pinch click, pointing `activate` events | built | unit tests; **not yet performed with a real hand** |
| Fusion EventSync (2 s window, deictic hold), `INPUT_PATH=fusion` | done | unit tests |
| Orchestrator, grammar, Gemini client (google-genai) | done | tests with a fake transport; **no real Gemini call yet** |
| Live tools: active window, open app, search, screen context, Gmail read + draft (never send) | built | Gmail helpers on fixture page in real Chrome; **live Gmail not tested** |
| Demo mode (hosted judge page backend) | done | API e2e tests |

## Deviations from the plan (to be reflected in the plan)
- The local dashboard is plain HTML/CSS/JS at `local_ui/` (served at `/app/`, opened as a Chrome `--app` window), not React. Reason: no pnpm on this machine and too little time. It owns the microphone and Web Speech.
- MediaPipe 1.2.3 has only the Tasks API; `HandLandmarker` with `backend/vision/models/hand_landmarker.task` is used.
- FastMCP is not used; `McpServer.call_tool` implements the single tool door directly.
- Hand tracking runs at about 11 to 17 fps on this laptop (target was 30). Cursor movement is usable but less smooth.

## Blockers and the actions you need to take
1. **Confirm the deadline** (Dec 5 03:30 IST or end of Dec 3 IST).
2. **Gemini key + model**: create `.env` from `.env.example` with `GEMINI_API_KEY` and `GEMINI_MODEL`. Without it no command can be planned.
3. **Gmail sign-in (once)**: start the app, click "Set up WhispHand Gmail window", sign in with a test mailbox in that window. WhispHand never stores the password.
4. **Hand test**: run `.\.venv\Scripts\python.exe -m backend.devtools.camera_check 20`, point and hold still (~1 s), then pinch; it should list `activate` and `click` events. The pointer is not moved by this tool.
5. **Speech test**: start the app (`.\.venv\Scripts\python.exe -m backend.launcher`), say "Hey Whisp", then a command. If on-device recognition is unavailable in Chrome, the panel asks for cloud-speech consent.

## Next (agent)
1. After the key is in place: end-to-end run with the launcher ("Hey Whisp, search for …", draft with preview and approval).
2. After Gmail sign-in: live Demo C (point at an email + "reply to this" → preview → approve → unsent draft).
3. P5 hosted demo. Done: `requirements.txt` (exported with uv, core packages only, no hardware packages), `Dockerfile` (demo mode, non-root, no key in the image), `.dockerignore`. Not built yet: the judge page in `demo/` and `assets/` (the image build needs them), Cloud Run runbook (asia-south1), README. The image has not been built or tested.

## Update: Fri 4 Dec 2026 (multimodal repair + UI redesign)
- **Hand tracking:** capture thread keeps only the newest frame (no buffer lag), frames downscaled to 480 px before MediaPipe, One Euro filter replaces EMA + 6 px dead zone, cursor moved with Win32 SetCursorPos. Measured on this laptop: 23–30 fps, 14 ms inference per frame (was 11–16 fps, ~84 ms).
- **Gestures:** posture confirmation (2 frames), open palm pauses, fist held 1 s disarms gesture control, scroll accumulates relative to hand size with a dead band, pinch freezes the cursor and clicks where the finger was 150 ms before, fist-with-thumb is not a pinch. Calibration (sensitivity, smoothing, pinch threshold, click cooldown, scroll speed) in settings and the dashboard.
- **Voice:** Chrome on-device speech could not be installed on this machine, so a backend on-device listener (Vosk small English model, offline) was added: wake decoder (grammar-limited) + command decoder, feeding the existing VoiceGateway. Spoken pointer commands (scroll, move cursor, click, double click) use the same gates as gestures. Wake session ends when its command finishes and is extended while speaking.
- **UI:** control panel redesigned (ghost tile, "Hey Whisp", mic button, state animations, sounds); overlay ghost restyled to match.
- **Deviations to record in the plan:** voice capture moved from the panel to the backend (Vosk, new dependency); spoken pointer commands are input controls outside the tool layer; calibration keys added to settings.
- **Verified:** 109 tests; acoustic voice run (speakers to real mic) for wake, command, pointer, multimodal reply with approval preview and cancel, and rejection of unaddressed speech; real OS cursor moves in 4 directions, click, double click, scroll up/down on a test page. **Not verified:** cursor following a real hand on the desktop (needs a person in front of the camera).
