# WhispHand 👻

A multimodal desktop assistant for Kiroween 2026. Control your computer with hand gestures and voice, and combine them:
point at an email, say **"Hey Whisp, reply to this"**, review the full reply, approve, and WhispHand saves an **unsent draft**.

**WhispHand never sends email.** There is no send tool in any mode. Sensitive steps need your explicit approval of the exact
text, by a real click (voice can never approve). Emergency stop: `Ctrl+Alt+X`, the dashboard button, or saying "emergency stop".

## Two modes

| | Local desktop app (Windows) | Hosted demo (Cloud Run) |
|---|---|---|
| Hand tracking, pinch-click, pointing (camera + MediaPipe) | yes | no (no camera in the cloud) |
| "Hey Whisp" wake word, voice commands (on-device Web Speech) | yes | no |
| Floating ghost overlay (Electron) | yes | no |
| Live Gmail (dedicated Chrome profile) and desktop control | yes | no |
| Gemini planning, safety gate, full preview + approval | yes | yes |
| Typed commands | yes | yes |
| Mailbox | your Gmail (use a test account) | synthetic mock inbox; clicking an email stands in for pointing |
| Tools | `TOOL_MODE=live` or `simulated` | always simulated; nothing leaves the server |

## Architecture

```
Camera / Mic / typed text
  -> gesture engine (MediaPipe) + voice gateway (wake session)
  -> Multimodal Fusion (2 s correlation window, no LLM)
  -> Orchestrator -> GeminiClient (google-genai, single choke point, consent-gated)
  -> per-intent plan grammar -> SafetyGate -> ConfirmationRegistry (hash-bound, single-use grants)
  -> McpServer.call_tool (the only path to a tool) -> simulated or live tools (drafts only)
```

Backend: Python 3.11, FastAPI, Pydantic v2, google-genai. Local UI: plain HTML/JS (`local_ui/`), Electron ghost
(`overlay/`). Judge page: plain HTML/JS (`demo/`). Plans and specs: `docs/architecture-plan.md`, `.kiro/specs/`.

## Environment variables

| Name | Where | Notes |
|---|---|---|
| `GEMINI_API_KEY` | `.env` (local) / Secret Manager (cloud) | Never commit it. Never in the image. |
| `GEMINI_MODEL` | `.env` / env | e.g. `gemini-3.5-flash-lite` (image default) |
| `WHISPHAND_MODE` | env | `local` (default) or `demo` |
| `TOOL_MODE` | env | `simulated` or `live` (local only; demo forces simulated) |
| `ALLOWED_HOSTS`, `ALLOWED_ORIGINS` | env (demo) | exact host and `https://` origin of the service, no wildcards |
| `DEMO_ACCESS_CODE` | env (demo, optional) | gate the public demo |

Copy `.env.example` to `.env` for local runs.

## Run locally (Windows)

```powershell
python -m pip install uv
python -m uv sync --extra local
.\.venv\Scripts\python.exe -m playwright install chrome   # only for live Gmail
cd overlay; npm install; cd ..
$env:TOOL_MODE = "simulated"   # or "live" for real desktop and Gmail actions
.\.venv\Scripts\python.exe -m backend.launcher
```

The launcher starts the backend on 127.0.0.1:8000, the control panel in a Chrome app window, and the ghost overlay.
Run the tests with `.\.venv\Scripts\python.exe -m pytest -q`.

## Deploy the hosted demo (Google Cloud Shell)

```bash
git clone https://github.com/codexbyte404/WhispHand && cd WhispHand
gcloud config set project YOUR_PROJECT_ID
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com
read -s -p "Gemini API key: " KEY; printf '%s' "$KEY" | gcloud secrets create gemini-api-key --data-file=-; unset KEY
PN=$(gcloud projects describe "$(gcloud config get-value project)" --format='value(projectNumber)')
HOST="whisphand-$PN.asia-south1.run.app"
gcloud secrets add-iam-policy-binding gemini-api-key \
  --member="serviceAccount:$PN-compute@developer.gserviceaccount.com" --role=roles/secretmanager.secretAccessor
gcloud run deploy whisphand --source . --region asia-south1 --allow-unauthenticated \
  --min-instances 0 --max-instances 1 --memory 512Mi \
  --set-secrets GEMINI_API_KEY=gemini-api-key:latest \
  --set-env-vars "ALLOWED_HOSTS=$HOST,ALLOWED_ORIGINS=https://$HOST,GEMINI_MODEL=gemini-3.5-flash-lite"
curl -s "https://$HOST/health"
```

Open `https://whisphand-<project-number>.asia-south1.run.app/`. `--max-instances 1` is required: demo sessions and rate
limits are in memory, so a second instance would not recognise a session created on the first.

## Privacy

Camera frames, landmarks and audio never leave the machine from WhispHand code. Command text (and, for replies, the selected
email) goes to Gemini only after consent. Use a test mailbox: on a free-tier key Google may use submitted text. No telemetry;
transcripts and email text are not written to disk. Details: `docs/privacy-and-egress-policy.md`.

## License

MIT (see `LICENSE`).
