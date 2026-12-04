"""GeminiClient: the ONLY module that imports google-genai (plan 7.8 rule 5).

Every call declares the data kinds it sends and passes EgressGuard. SDK errors are mapped to fixed safe
messages inside this module, so the API key or request content never reaches an error, a log or an event.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from backend.config import Settings
from backend.core.types import ErrorCode
from backend.llm.models import LlmInterpretation, LlmReply, VisionResult
from backend.llm.rate_limiter import RateLimiter
from backend.security.privacy import EgressDenied, EgressGuard

log = logging.getLogger("whisphand.llm")
T = TypeVar("T", bound=BaseModel)

SAFE_MESSAGES: dict[str, str] = {
    "llm_unavailable": "The AI service is unavailable",
    "llm_invalid_output": "The AI response could not be used",
    "consent_required": "Permission is needed",
    "calls_exhausted": "Too many AI calls for this task",
    "denied_forbidden": "This data is never sent",
}


class GeminiError(Exception):
    def __init__(self, code: ErrorCode, retryable: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.message = SAFE_MESSAGES.get(code, "The AI service is unavailable")
        self.retryable = retryable


class Budget(Protocol):
    def check_gemini_budget(self): ...
    def record_gemini_call(self) -> None: ...


class CallBudget:
    """Per-task counter: every request that reaches the model counts, transport retries do not (plan 6)."""

    def __init__(self, maximum: int) -> None:
        self.maximum, self.used = maximum, 0

    def use(self) -> None:
        if self.used >= self.maximum:
            raise GeminiError("calls_exhausted")
        self.used += 1


Transport = Callable[[str, str, type[BaseModel], float], Awaitable[str]]


class _Transient(Exception):
    pass


class _ConfigRejected(Exception):
    """The model rejected thinking_level (HTTP 400): resend once without it."""


class GeminiClient:
    def __init__(
        self,
        settings: Settings,
        egress: EgressGuard,
        spend: Budget | None = None,
        transport: Transport | None = None,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ) -> None:
        self._s, self._egress, self._spend = settings, egress, spend
        self._transport = transport or self._sdk_call
        self._limiter = RateLimiter(settings.gemini_max_rpm)
        self._sleep = sleep
        self._failures = 0
        self._open_until = 0.0
        self._client: Any = None             # one SDK client: connections are reused instead of a new TLS setup per call
        self._thinking_ok = bool(settings.gemini_thinking_level.strip())

    # -- public methods -------------------------------------------------------------------------
    async def interpret(self, system: str, user: str, session_id: str | None, budget: CallBudget, with_target: bool) -> LlmInterpretation:
        kinds = {"transcript_text"} | ({"screen_target_metadata"} if with_target else set())
        return await self._generate(system, user, LlmInterpretation, self._s.gemini_timeout_interpret_s, kinds, "interpret", session_id, budget)

    async def compose_reply(self, system: str, user: str, session_id: str | None, budget: CallBudget) -> LlmReply:
        kinds = {"transcript_text", "email_content"}
        return await self._generate(system, user, LlmReply, self._s.gemini_timeout_compose_s, kinds, "compose", session_id, budget)

    async def describe_region(self, *_: Any, **__: Any) -> VisionResult:
        raise GeminiError("denied_forbidden")  # no screenshots exist in the MVP (demo mode has none)

    # -- core ----------------------------------------------------------------------------------
    async def _generate(
        self, system: str, user: str, model: type[T], timeout: float, kinds: set[str], purpose: str,
        session_id: str | None, budget: CallBudget,
    ) -> T:
        try:
            self._egress.authorize(kinds, purpose, session_id)
        except EgressDenied as e:
            raise GeminiError(e.code) from None
        if time.monotonic() < self._open_until:
            raise GeminiError("llm_unavailable")
        repairs = 0
        prompt = user
        while True:
            budget.use()  # a request that reaches the model (including a schema-repair re-ask) counts
            raw = await self._request(system, prompt, model, timeout)
            try:
                return model.model_validate_json(raw)
            except (ValidationError, ValueError):
                if repairs >= self._s.gemini_schema_repair_retries:
                    raise GeminiError("llm_invalid_output") from None
                repairs += 1
                prompt = user + "\n\nYour previous reply did not match the required JSON schema. Reply again with valid JSON only."

    async def _request(self, system: str, user: str, model: type[BaseModel], timeout: float) -> str:
        attempts = self._s.gemini_max_retries + 1
        attempt = -1
        while attempt + 1 < attempts:
            attempt += 1
            if self._spend is not None and self._spend.check_gemini_budget() is not None:
                raise GeminiError("llm_unavailable")
            await self._limiter.acquire()
            if self._spend is not None:
                self._spend.record_gemini_call()  # every outbound request, retries included
            try:
                text = await asyncio.wait_for(self._transport(system, user, model, timeout), timeout)
                self._failures = 0
                return text
            except _ConfigRejected:
                attempt -= 1          # not a retry: the flag is now off, so this can happen at most once per client
                continue
            except (TimeoutError, _Transient):
                self._note_failure()
                if attempt + 1 < attempts:
                    await self._sleep(min(4.0, 2.0**attempt) + random.random() * 0.25)
                    continue
                raise GeminiError("llm_unavailable", retryable=True) from None
            except GeminiError:
                self._note_failure()
                raise
            except Exception as exc:  # the SDK's exception text may echo content: never propagate it
                self._note_failure()
                log.warning("gemini call failed (%s)", type(exc).__name__)
                raise GeminiError("llm_unavailable") from None
        raise GeminiError("llm_unavailable")

    def _note_failure(self) -> None:
        self._failures += 1
        if self._failures >= self._s.breaker_failures:
            self._open_until = time.monotonic() + self._s.breaker_open_s
            self._failures = 0

    # -- the only place the SDK is used --------------------------------------------------------
    async def _sdk_call(self, system: str, user: str, model: type[BaseModel], timeout: float) -> str:
        from google import genai
        from google.genai import errors, types

        if not self._s.gemini_key_value or not self._s.gemini_model.strip():
            log.error("Gemini is not configured: GEMINI_API_KEY or GEMINI_MODEL is empty (check .env at the project root)")
            raise GeminiError("llm_unavailable")
        if self._client is None:
            self._client = genai.Client(api_key=self._s.gemini_key_value)
        thinking = self._thinking_ok
        try:
            resp = await self._client.aio.models.generate_content(
                model=self._s.gemini_model,
                contents=user,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    response_schema=model,
                    temperature=0.2,
                    thinking_config=types.ThinkingConfig(thinking_level=self._s.gemini_thinking_level.strip()) if thinking else None,
                ),
            )
        except errors.APIError as e:
            code = getattr(e, "code", 0) or 0
            # Only the HTTP code and Google's status name are logged: never the message, key or content.
            status = str(getattr(e, "status", "") or "")[:40]
            if code == 400 and thinking:
                self._thinking_ok = False
                log.warning("gemini model %s rejected thinking_level; continuing without it", self._s.gemini_model)
                raise _ConfigRejected() from None
            log.warning("gemini API error: http %s %s (model %s)", code, status, self._s.gemini_model)
            if code in (408, 429) or code >= 500:
                raise _Transient() from None
            raise GeminiError("llm_unavailable") from None
        if not resp.text:
            raise GeminiError("llm_invalid_output")
        return resp.text
