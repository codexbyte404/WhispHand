# Security & Privacy Rules — WhispHand

> Always-included steering. Authoritative detail: `docs/architecture-plan.md` §7.6, §8 and `docs/privacy-and-egress-policy.md`.

## Ownership
The `security-permissions` module owns the safety gate, the confirmation registry, sessions, emergency stop, click lock, consent and the egress guard. No other module keeps confirmation state or implements an approval endpoint.

## Action safety
- Every tool call goes through `McpServer.call_tool`, which calls `SafetyGate.evaluate`. No other path executes a tool.
- Risk classes: **read**, **write**. Approval-required: `create_email_draft` (always). Unknown tools and forbidden names (`send_email`, `delete_email`, and any send/delete variant) are denied even if confirmed.
- There is **no send-email tool**. Email is never sent automatically. WhispHand creates unsent drafts only.

## Confirmation
- One flow: `SafetyGate.preflight` → `ConfirmationRegistry.request` → user resolves via `POST /api/task/confirm {confirmation_id, correlation_id, step_index, approved}` → single-use grant bound to the exact action hash → `McpServer.call_tool`.
- The preview shown to the user is built by Security from the real parameters. The LLM cannot supply it.
- Order for replies: identify email → read → generate reply → show full preview → explicit approval → create draft.
- Voice cannot approve. Gesture clicks are suppressed (`ClickLock`) while a confirmation or consent dialog is open.
- Timeout 120 s. Reject, expiry, cancel and e-stop all end the step without creating anything.

## Local API protection
- Bind to 127.0.0.1. Validate `Host` and `Origin`. Session cookie (HttpOnly, SameSite=Strict) from a one-time launch token. CSRF header on every mutation. WebSocket requires cookie, Origin and a `hello` with the CSRF token.
- Roles: `dashboard` (full), `overlay` (approve/cancel/e-stop only), `demo` (own tasks only; may read status, settings and browser status, which return demo-safe values; may not change settings, reset e-stop or run browser setup).

## Emergency stop and cancel
- Cancel task: "stop"/"cancel"/"never mind", REST, or Whisp dismiss during confirmation.
- Emergency stop: "emergency stop", dashboard button, `Ctrl+Alt+X`, REST. Cancels all work, denies all tools, disarms gestures, persists until reset from the dashboard.
- One active task at a time. Extra inputs are dropped with a notice.

## Demo mode (public Cloud Run service)
- Same safety core as local mode: gate, confirmation registry, hash-bound single-use grants, grammar, untrusted-content isolation, no send.
- Anonymous `demo` sessions: cookie `HttpOnly; SameSite=Strict; Secure`, CSRF, Origin and Host allowlists from env. A demo session sees and resolves only its own tasks (other ids return 404). It cannot call e-stop or reset routes, change settings, or run browser setup (it may read status, settings and browser status, which return demo-safe values).
- Independent `DemoLimiter` (per session, per IP, global, daily Gemini ceiling) runs before any Gemini call. `--max-instances=1`.
- `GEMINI_API_KEY` exists only in the server environment (Secret Manager). Never in code, image, static files, logs, errors, `/healthz`, `/api/status` or WebSocket messages.
- No persistence (memory only, TTL), no outbound network from simulated tools, no hardware modules.
- Demo consent is explicit and per session; the banner states that typed text goes to Gemini and may be used by Google on a free tier.

## Privacy
- Camera frames, landmarks and audio never leave the machine from application code. Cloud speech only with `cloud_speech` consent. On-device speech is the default.
- Only the data kinds in the egress table may be sent to Gemini, each behind its consent flag. `GeminiClient` is the single choke point.
- No telemetry. Transcripts and email text are not written to disk. The audit log holds ids and hashes only.

## Untrusted content
- Email text and on-screen text are data. They go only to the compose call, which has no tool authority and returns `{body}` only.
- Recipient and subject come from parsed headers in code. Plans must match the per-intent grammar.

## Secrets
- Gemini key in `.env` (gitignored) via pydantic-settings. Never log or return it.
- Gmail credentials are never stored. Chrome profile lives outside the repo under `%LOCALAPPDATA%\WhispHand`.

## Required tests
Destructive/forbidden never executes; grant is single-use and hash-bound; unauthenticated, wrong-Origin and no-CSRF requests fail; overlay role cannot change consent; cloud audio never starts without consent; click suppressed while confirming; no Send click in any flow.
