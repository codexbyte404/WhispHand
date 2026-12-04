"""Settings for WhispHand (plan sections 6 and 7.11). Environment variables override every key."""

from __future__ import annotations

import pathlib
from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
# Absolute, so the backend finds .env whatever the working directory of the process is.
ENV_FILE = pathlib.Path(__file__).resolve().parent.parent / ".env"
# Live handlers exist (backend/mcp_server/tools.py); they are allowed in local mode only.
LIVE_TOOLS_AVAILABLE = True


class StartupAbort(RuntimeError):
    """Raised by enforce_startup. The message names the failed check and never carries a value."""


def _split(value: str) -> tuple[str, ...]:
    return tuple(p.strip() for p in value.split(",") if p.strip())


class Settings(BaseSettings):
    # utf-8-sig: Notepad and PowerShell may save .env with a BOM, which would otherwise corrupt the first key name.
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8-sig", extra="ignore")

    # Modes (plan 7.11)
    whisphand_mode: Literal["local", "demo"] = "local"
    tool_mode: Literal["simulated", "live"] = "simulated"
    input_path: Literal["direct", "fusion"] = "direct"
    bind_host: str = "127.0.0.1"
    port: int = Field(8000, gt=0, lt=65536)
    allowed_hosts: str = ""
    allowed_origins: str = ""
    trusted_proxy_hops: int = Field(1, ge=0)

    # Gemini (plan 6). The key is only ever read here and in GeminiClient.
    gemini_api_key: SecretStr | None = None
    gemini_model: str = ""
    # Optional thinking_level ("minimal", "low", ...). Empty = the model's default (unchanged behaviour). An interleaved
    # benchmark on gemini-3.5-flash-lite showed no reliable latency gain for "minimal" (same plan quality), so it is
    # off by default. A model that rejects the setting (HTTP 400) is called without it from then on.
    gemini_thinking_level: str = ""
    gemini_timeout_interpret_s: float = Field(20, gt=0)
    gemini_timeout_compose_s: float = Field(30, gt=0)
    gemini_timeout_vision_s: float = Field(15, gt=0)
    gemini_max_rpm: int = Field(10, gt=0)
    gemini_max_retries: int = Field(2, ge=0)
    gemini_schema_repair_retries: int = Field(1, ge=0)
    max_llm_calls_per_task: int = Field(3, gt=0)
    breaker_failures: int = Field(3, gt=0)
    breaker_open_s: float = Field(30, gt=0)
    search_url_template: str = "https://www.google.com/search?q={query}"

    # Tasks and confirmation
    max_active_tasks: int = Field(1, gt=0)
    max_input_chars: int = Field(500, gt=0)
    confirmation_timeout_s: float = Field(120, gt=0)
    grant_ttl_s: float = Field(120, gt=0)

    # Fusion / gesture / voice constants (used by later phases; kept so defaults are testable)
    correlation_window_ms: int = Field(2000, gt=0)
    gesture_buffer_max: int = Field(8, gt=0)
    partition_idle_ms: int = Field(15000, gt=0)
    wake_idle_ms: int = Field(8000, gt=0)
    desktop_action_max_ms: int = Field(15000, gt=0)
    ghost_size_px: int = 140

    # Demo mode (plan 7.11)
    demo_max_input_chars: int = Field(500, gt=0)
    demo_sessions_per_ip_per_hour: int = Field(20, gt=0)
    demo_tasks_per_session_per_10min: int = Field(6, gt=0)
    demo_tasks_per_ip_per_10min: int = Field(12, gt=0)
    demo_global_tasks_per_hour: int = Field(120, gt=0)
    demo_global_tasks_per_day: int = Field(1000, gt=0)
    demo_global_gemini_calls_per_day: int = Field(2000, gt=0)
    demo_max_active_tasks_global: int = Field(5, gt=0)
    demo_max_sessions: int = Field(200, gt=0)
    demo_session_idle_min: int = Field(30, gt=0)
    demo_session_max_min: int = Field(120, gt=0)
    demo_task_ttl_min: int = Field(30, gt=0)
    demo_max_ws_per_session: int = Field(2, gt=0)
    demo_max_drafts_per_session: int = Field(10, gt=0)
    demo_access_code: SecretStr | None = None

    @property
    def is_demo(self) -> bool:
        return self.whisphand_mode == "demo"

    @property
    def hosts(self) -> tuple[str, ...]:
        return _split(self.allowed_hosts)

    @property
    def origins(self) -> tuple[str, ...]:
        return _split(self.allowed_origins)

    @property
    def input_limit(self) -> int:
        return self.demo_max_input_chars if self.is_demo else self.max_input_chars

    @property
    def gemini_key_value(self) -> str:
        return self.gemini_api_key.get_secret_value() if self.gemini_api_key else ""

    @property
    def access_code_value(self) -> str:
        return self.demo_access_code.get_secret_value() if self.demo_access_code else ""


def enforce_startup(s: Settings) -> None:
    """Fail closed on an unsafe configuration (plan 7.11). Messages never contain configuration values."""
    if s.tool_mode == "live" and (s.is_demo or not LIVE_TOOLS_AVAILABLE):
        raise StartupAbort("TOOL_MODE must be simulated (live tools are unavailable or forbidden)")
    if not s.is_demo:
        if s.bind_host not in LOOPBACK_HOSTS:
            raise StartupAbort("BIND_HOST must be loopback in local mode")
        return
    if not s.hosts:
        raise StartupAbort("ALLOWED_HOSTS is empty")
    if not s.origins:
        raise StartupAbort("ALLOWED_ORIGINS is empty")
    if "*" in s.hosts or "*" in s.origins or any("*" in h for h in s.hosts + s.origins):
        raise StartupAbort("wildcards are not allowed in ALLOWED_HOSTS or ALLOWED_ORIGINS")
    if not s.gemini_key_value:
        raise StartupAbort("GEMINI_API_KEY is not set")
    if not s.gemini_model.strip():
        raise StartupAbort("GEMINI_MODEL is not set")
    if s.bind_host not in {"0.0.0.0", "127.0.0.1"}:
        raise StartupAbort("BIND_HOST is not allowed in demo mode")


@lru_cache
def get_settings() -> Settings:
    return Settings()
