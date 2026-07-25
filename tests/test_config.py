from __future__ import annotations

import pytest

from inbox2interview.config import ConfigurationError, Settings


def test_live_settings_report_all_missing_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in ["CASPIAN_API_KEY", "TELEGRAM_BOT_TOKEN", "LLM_API_KEY"]:
        monkeypatch.delenv(key, raising=False)
    with pytest.raises(ConfigurationError) as error:
        Settings.from_env()
    assert "CASPIAN_API_KEY" in str(error.value)
    assert "TELEGRAM_BOT_TOKEN" in str(error.value)
    assert "LLM_API_KEY" in str(error.value)


def test_postgres_url_uses_psycopg_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@db/app")
    settings = Settings.from_env(require_live_credentials=False)
    assert settings.database_url == "postgresql+psycopg://user:pass@db/app"

