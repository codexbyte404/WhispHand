"""Check Gemini end to end through the real GeminiClient (local dev tool). GeminiClient stays the only SDK importer.

Sends one harmless interpretation request ("search for weather in Pune") with the configured GEMINI_MODEL.
Prints only whether settings are present, the parsed intent, or a sanitized error code. The key is never printed;
on an API error GeminiClient logs only the HTTP code and Google's status name.

    .\\.venv\\Scripts\\python.exe -m backend.devtools.gemini_check
"""

from __future__ import annotations

import asyncio
import logging
import sys

from backend.config import ENV_FILE, Settings
from backend.llm.gemini_client import CallBudget, GeminiClient, GeminiError
from backend.orchestrator.prompts import INTERPRET_SYSTEM, interpret_user
from backend.security.privacy import ConsentStore, EgressGuard


async def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    s = Settings(whisphand_mode="local")
    print(".env:", ENV_FILE, "found" if ENV_FILE.is_file() else "NOT FOUND")
    print("GEMINI_API_KEY set:", bool(s.gemini_key_value), "| GEMINI_MODEL:", repr(s.gemini_model))
    if not s.gemini_key_value or not s.gemini_model.strip():
        print("Not configured: nothing was sent.")
        return 2
    consent = ConsentStore()  # this tool's own in-memory store; the user's settings are untouched
    consent.set("transcripts_to_llm", True, None)
    gem = GeminiClient(s, EgressGuard(consent))
    try:
        r = await gem.interpret(INTERPRET_SYSTEM, interpret_user("search for weather in Pune", None), None, CallBudget(3),
                                with_target=False)
    except GeminiError as e:
        print("FAILED:", e.code, "(see the 'gemini API error: http ...' line above for the category)")
        return 5
    print("OK: intent =", r.intent, "| steps =", [st.tool for st in r.steps])
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
