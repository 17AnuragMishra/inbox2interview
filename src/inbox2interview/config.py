from __future__ import annotations

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv


class ConfigurationError(RuntimeError):
    """Raised when required runtime configuration is missing or invalid."""


@dataclass(frozen=True, slots=True)
class Settings:
    caspian_api_key: str
    caspian_base_url: str
    telegram_bot_token: str
    caspian_email_username: str
    database_url: str
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    app_timezone: str
    reminder_poll_seconds: float
    log_level: str

    @classmethod
    def from_env(cls, *, require_live_credentials: bool = True) -> Settings:
        load_dotenv()
        caspian_api_key = os.getenv("CASPIAN_API_KEY", "").strip()
        caspian_base_url = os.getenv(
            "CASPIAN_BASE_URL", "https://api.trycaspianai.com"
        ).rstrip("/")
        telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        caspian_email_username = os.getenv(
            "CASPIAN_EMAIL_USERNAME", "inbox2interview"
        ).strip()
        database_url = _normalize_database_url(
            os.getenv("DATABASE_URL", "sqlite:///./inbox2interview.db")
        )
        llm_base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        llm_api_key = os.getenv("LLM_API_KEY", "").strip()
        llm_model = os.getenv("LLM_MODEL", "gpt-4.1-mini").strip()
        app_timezone = os.getenv("APP_TIMEZONE", "Asia/Kolkata").strip()
        reminder_poll_seconds = float(os.getenv("REMINDER_POLL_SECONDS", "30"))
        log_level = os.getenv("LOG_LEVEL", "INFO").upper()
        if require_live_credentials:
            required = {
                "CASPIAN_API_KEY": caspian_api_key,
                "TELEGRAM_BOT_TOKEN": telegram_bot_token,
                "LLM_API_KEY": llm_api_key,
            }
            missing = [name for name, value in required.items() if not value]
            if missing:
                raise ConfigurationError(
                    "Missing required environment variables: " + ", ".join(missing)
                )
        try:
            ZoneInfo(app_timezone)
        except ZoneInfoNotFoundError as exc:
            raise ConfigurationError(f"Invalid APP_TIMEZONE: {app_timezone}") from exc
        if reminder_poll_seconds <= 0:
            raise ConfigurationError("REMINDER_POLL_SECONDS must be positive")
        return cls(
            caspian_api_key=caspian_api_key,
            caspian_base_url=caspian_base_url,
            telegram_bot_token=telegram_bot_token,
            caspian_email_username=caspian_email_username,
            database_url=database_url,
            llm_base_url=llm_base_url,
            llm_api_key=llm_api_key,
            llm_model=llm_model,
            app_timezone=app_timezone,
            reminder_poll_seconds=reminder_poll_seconds,
            log_level=log_level,
        )


def _normalize_database_url(value: str) -> str:
    value = value.strip()
    if value.startswith("postgres://"):
        return "postgresql+psycopg://" + value.removeprefix("postgres://")
    if value.startswith("postgresql://") and "+psycopg" not in value:
        return "postgresql+psycopg://" + value.removeprefix("postgresql://")
    return value
