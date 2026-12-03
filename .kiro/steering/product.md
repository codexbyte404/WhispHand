# Product Rules — WhispHand

> Always-included steering.

## What we are building
WhispHand is a multimodal desktop assistant for Kiroween 2026. Users control the computer with hand gestures and voice, and can combine both ("point at this email" + "reply to this"). The assistant never sends email and never acts on sensitive steps without explicit approval. A hosted demo mode lets judges try the AI planning and approval flow in a browser without installing anything.

**Deadline: Fri 4 Dec 2026, 2:00 PM PT = Sat 5 Dec 2026, 3:30 AM IST.** Internal submission target: Fri 4 Dec by 12:00 IST. Feature freeze: end of Tue 1 Dec.

## User interfaces
- **Dashboard (local, React)**: dark, futuristic, subtly spooky. Status of Gesture, Voice, Orchestrator, Security; activity log; camera/mic controls; privacy and consent; emergency stop; approval modal with the full preview.
- **Ghost (local, plain HTML/CSS/JS in Electron)**: small floating character, 140 px (120–160), centred on the active monitor, appears only after "Hey Whisp", click-through, idle/listening/thinking/executing/confirming states. The approval preview opens in a separate card window.
- **Judge demo page (Cloud Run, plain HTML/CSS/JS)**: consent banner, mock inbox, text box, plan progress, full reply preview with Approve/Reject, mock drafts. Clearly labelled "simulated, nothing is sent".

## The demos
- **A — Gesture control** (local): cursor, pinch click, scroll (gesture control must be armed).
- **B — Voice control**: "Hey Whisp, open Gmail and draft an email to my professor" → preview → approve → unsent draft. Also available typed in demo mode with a simulated mailbox.
- **C — Multimodal**: point at an email + "Reply to this" → read email → generated reply → full preview → approve → unsent draft. Live Gmail locally; simulated mailbox in demo mode (click an email = pointing).

## Hard scope rules
- No ML model training, no custom speech engine, no fine-tuning.
- Live mode: Chrome + Gmail (dedicated WhispHand Chrome profile) only. The user's own Chrome profile is not used.
- **No email sending, no send tool, in any mode.** Draft creation only, only after approval of the exact text.
- Demo mode: simulated tools only, no Gmail, no desktop automation, no camera or microphone, no persistent user data.
- No gaze/face recognition, mobile, payments. Gesture and coordinate mapping use the primary monitor; the ghost follows the active monitor.
- No queued tasks: one active task per session.

## Priority when behind schedule
Cut from the bottom: dashboard and ghost polish and animation → camera preview → vision tier → live-Gmail Demo C (fall back to demo mode and the fixture run, and say so) → local dashboard breadth. Never cut: demo mode with preview and approval, consent, rate limiting and key protection, emergency stop (local), no-send guarantee, Demos A and B in local mode.

## Build conventions
- No placeholder implementations. Use only the approved stack in `architecture.md`.
- Follow the implementation order and dates in `docs/architecture-plan.md` §12. The demo (P3–P4) must work before any hardware-dependent feature.
- Do not push to GitHub automatically. Explain commands that need permission.
- Capture Kiro feature evidence as you build (`docs/kiro-evidence/`).
