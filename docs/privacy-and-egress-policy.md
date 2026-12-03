# WhispHand Privacy and Data-Egress Policy

Applies to the MVP. Enforced in code by `EgressGuard`, the consent store, and the speech-mode settings. Authoritative contract: `docs/architecture-plan.md` §8.5.

## Principles
1. Local first. Camera frames, hand landmarks and microphone audio stay on this computer unless you explicitly consent otherwise.
2. Opt in. Every kind of data that goes to a service has its own switch, default off.
3. Visible. The dashboard shows which switches are on and every Gemini call in the activity log (kind and size, not content).
4. No telemetry. WhispHand sends no analytics or crash reports.

## What leaves your computer

| Data | Sent? | Where | Required switch |
|---|---|---|---|
| Camera frames and hand landmarks | Never | none | none exists |
| Microphone audio | Only if you allow it | Chrome's speech service (operated by Google) | `cloud_speech` |
| Command text (what you said or typed) | Yes, to run a task | Gemini API | `transcripts_to_llm` |
| Description of what you pointed at (element type, up to 200 characters of its text, position, app name) | Yes | Gemini API | `transcripts_to_llm` |
| Email content for a reply (sender, subject, up to the last 3 messages, 8000 characters total) | Yes, to write the reply | Gemini API | `email_content_to_llm` |
| Small screenshot crop (up to 400×400 px around the pointed spot) | Only if the DOM method fails | Gemini API | `screenshot_crops_to_llm` |
| Full screenshots, Gmail password, cookies, session tokens | Never | none | none exists |

## Speech
- Default: on-device recognition (Chrome 139 or later). Audio is processed on your computer.
- If on-device recognition is unavailable, voice is turned off and you see why. You can type commands instead, or choose to allow cloud recognition. Nothing is sent to a cloud speech service before you choose.
- "Hey Whisp" listening runs on-device only. In cloud mode you must press a button to talk, so audio is not streamed continuously.
- Speech that does not follow "Hey Whisp" is discarded in the browser and never sent to the backend.

## Gemini data use
- On the free tier, Google may use submitted content to improve its products and human reviewers may read it. A paid project does not have this use. Check the current Gemini API terms before enabling `email_content_to_llm`.
- For demos, use a test mailbox and, if possible, a paid-tier key.
- WhispHand sends only the fields in the table above. Email text is treated as untrusted data and cannot trigger actions.

## Stored on your computer
- Settings and consent choices: `%LOCALAPPDATA%\WhispHand\settings.json`.
- Chrome profile used for Gmail: `%LOCALAPPDATA%\WhispHand\chrome-profile`. You sign in yourself, once. WhispHand never sees or stores your password.
- Security audit log (event type, ids, hashes, no message text): `%LOCALAPPDATA%\WhispHand\logs\security_audit.log`.
- Transcripts and email text are kept in memory only and are not written to disk.

## Hosted demo mode (judge page on Google Cloud Run)
- The hosted demo has no camera, no microphone, no Gmail and no desktop control. It uses a **simulated mailbox** of made-up emails. Nothing you type is sent as email, and no email can be sent.
- What you type, and the text of the simulated emails used to write a reply, is sent from our server to the Gemini API. On a free-tier key, Google may use it to improve its products and reviewers may read it. Do not type personal or confidential information.
- Your session lives in the server's memory only. Tasks and mock drafts are deleted after 30 minutes of inactivity, when you end the session, or when the server restarts. There is no database and no log of what you type.
- The server uses an API key kept in the server environment. It is never sent to your browser.
- The page loads no third-party scripts, fonts or analytics.
- Usage is rate limited per session, per network address and overall. Abuse limits and daily quotas can make the demo temporarily unavailable.

## Your controls
- Camera and microphone toggles, gesture control arming, consent switches: dashboard → Privacy.
- Emergency stop (button, `Ctrl+Alt+X`, or say "emergency stop"): cancels everything and blocks tool use until you reset it.
- Delete the Chrome profile folder to sign out of Gmail for WhispHand.
- Emails are never sent automatically. WhispHand can only save a draft after you approve the exact text.
