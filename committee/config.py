"""Configuration loading and secret sanitization for FinOrbit."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from pydantic import BaseModel, Field, SecretStr, field_validator


BASE_DIR = Path(__file__).resolve().parent.parent


class AppSettings(BaseModel):
    """Runtime settings loaded from environment variables and .env.

    FinOrbit uses two Google Gemini credential profiles instead of OpenAI:

    * Strategy profile — Gain and Boss agents
    * Review profile — Habits and Risk agents
    """

    gemini_strategy_api_key: SecretStr = Field(default=SecretStr(""))
    gemini_review_api_key: SecretStr = Field(default=SecretStr(""))

    gemini_strategy_model: str = Field(default="gemini-2.0-flash")
    gemini_review_model: str = Field(default="gemini-2.0-flash")

    gemini_temperature: float = Field(default=0.1, ge=0.0, le=1.0)
    gemini_timeout_seconds: int = Field(default=75, ge=5, le=300)
    gemini_max_retries: int = Field(default=2, ge=0, le=5)
    gemini_max_output_tokens: int = Field(default=1200, ge=1, le=8192)
    gemini_strategy_rpm: int = Field(default=30, ge=1, le=600)
    gemini_review_rpm: int = Field(default=30, ge=1, le=600)

    llm_concurrency: int = Field(default=3, ge=1, le=10)

    daily_analysis_enabled: bool = Field(default=True)
    daily_analysis_time: str = Field(default="08:30")
    daily_analysis_timezone: str = Field(default="Asia/Kolkata")
    startup_catch_up: bool = Field(default=True)

    dashboard_host: str = Field(default="127.0.0.1")
    dashboard_port: int = Field(default=8000, ge=1, le=65535)

    base_dir: Path = Field(default=BASE_DIR)
    portfolio_path: Optional[Path] = Field(default=None)
    universe_path: Optional[Path] = Field(default=None)
    db_path: Optional[Path] = Field(default=None)
    reports_dir: Optional[Path] = Field(default=None)
    dashboard_dist_dir: Optional[Path] = Field(default=None)

    @field_validator("daily_analysis_time")
    @classmethod
    def validate_time_format(cls, value: str) -> str:
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value.strip()):
            raise ValueError("DAILY_ANALYSIS_TIME must be in HH:MM 24-hour format")
        return value.strip()

    def resolved_portfolio_path(self) -> Path:
        if self.portfolio_path is not None:
            return self.portfolio_path
        primary = self.base_dir / "portfolio.json"
        if primary.exists():
            return primary
        return self.base_dir / "portfolio.example.json"

    def resolved_universe_path(self) -> Path:
        if self.universe_path is not None:
            return self.universe_path
        primary = self.base_dir / "stock_universe.json"
        if primary.exists():
            return primary
        return self.base_dir / "stock_universe.example.json"

    def resolved_db_path(self) -> Path:
        return self.db_path or (self.base_dir / "data" / "finorbit.db")

    def resolved_reports_dir(self) -> Path:
        return self.reports_dir or (self.base_dir / "reports")

    def resolved_dashboard_dist_dir(self) -> Path:
        return self.dashboard_dist_dir or (self.base_dir / "dashboard" / "dist")

    def has_strategy_key(self) -> bool:
        val = self.gemini_strategy_api_key.get_secret_value().strip()
        return bool(val and val != "replace-me" and not val.startswith("your-"))

    def has_review_key(self) -> bool:
        val = self.gemini_review_api_key.get_secret_value().strip()
        return bool(val and val != "replace-me" and not val.startswith("your-"))


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def load_settings(env_file: Path | None = None, base_dir: Path | None = None) -> AppSettings:
    """Load settings from optional .env file and process environment."""
    root = base_dir or BASE_DIR
    dotenv_target = env_file or (root / ".env")
    if dotenv_target.exists():
        load_dotenv(dotenv_path=dotenv_target, override=False)

    return AppSettings(
        gemini_strategy_api_key=SecretStr(os.getenv("GEMINI_STRATEGY_API_KEY", "")),
        gemini_review_api_key=SecretStr(os.getenv("GEMINI_REVIEW_API_KEY", "")),
        gemini_strategy_model=os.getenv("GEMINI_STRATEGY_MODEL", "gemini-2.0-flash").strip() or "gemini-2.0-flash",
        gemini_review_model=os.getenv("GEMINI_REVIEW_MODEL", "gemini-2.0-flash").strip() or "gemini-2.0-flash",
        gemini_temperature=float(os.getenv("GEMINI_TEMPERATURE", "0.1")),
        gemini_timeout_seconds=int(os.getenv("GEMINI_TIMEOUT_SECONDS", "75")),
        gemini_max_retries=int(os.getenv("GEMINI_MAX_RETRIES", "2")),
        gemini_max_output_tokens=int(os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "1200")),
        gemini_strategy_rpm=int(os.getenv("GEMINI_STRATEGY_RPM", "30")),
        gemini_review_rpm=int(os.getenv("GEMINI_REVIEW_RPM", "30")),
        llm_concurrency=int(os.getenv("LLM_CONCURRENCY", "3")),
        daily_analysis_enabled=_parse_bool(os.getenv("DAILY_ANALYSIS_ENABLED"), True),
        daily_analysis_time=os.getenv("DAILY_ANALYSIS_TIME", "08:30"),
        daily_analysis_timezone=os.getenv("DAILY_ANALYSIS_TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata",
        startup_catch_up=_parse_bool(os.getenv("STARTUP_CATCH_UP"), True),
        dashboard_host=os.getenv("DASHBOARD_HOST", "127.0.0.1").strip() or "127.0.0.1",
        dashboard_port=int(os.getenv("DASHBOARD_PORT", "8000")),
        base_dir=root,
    )


_SECRET_PATTERNS = [
    re.compile(r"AIza[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)([^\s,;\"']+)"),
]


def sanitize_secrets(text: str, settings: AppSettings | None = None) -> str:
    """Remove any API keys or credential-like tokens from text before logging or persistence."""
    if not text:
        return text
    cleaned = text
    if settings is not None:
        for secret_val in (
            settings.gemini_strategy_api_key.get_secret_value(),
            settings.gemini_review_api_key.get_secret_value(),
        ):
            if secret_val and len(secret_val) >= 6 and secret_val != "replace-me":
                cleaned = cleaned.replace(secret_val, "[REDACTED]")
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 2:
            cleaned = pattern.sub(r"\1[REDACTED]", cleaned)
        else:
            cleaned = pattern.sub("[REDACTED]", cleaned)
    return cleaned
