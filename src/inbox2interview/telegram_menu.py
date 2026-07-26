from __future__ import annotations

import logging
from typing import Any

import httpx

TELEGRAM_COMMANDS: list[dict[str, str]] = [
    {"command": "start", "description": "Link your email and begin setup"},
    {"command": "profile", "description": "Show or update your student profile"},
    {"command": "list", "description": "List active placement notices"},
    {"command": "digest", "description": "Email your current notice digest"},
    {"command": "timezone", "description": "Show or change your reminder timezone"},
    {"command": "unlink", "description": "Disconnect an email or Telegram identity"},
    {"command": "delete_me", "description": "Permanently delete your account data"},
    {"command": "help", "description": "Show commands and usage examples"},
]


class TelegramMenuError(RuntimeError):
    """A sanitized Telegram command-menu registration failure."""


def register_telegram_commands(
    bot_token: str,
    *,
    http: httpx.Client | None = None,
) -> None:
    """Publish the slash-command menu without ever logging the token-bearing URL."""
    client = http or httpx.Client(timeout=10)
    owns_client = http is None
    httpx_logger = logging.getLogger("httpx")
    previous_disabled = httpx_logger.disabled
    try:
        httpx_logger.disabled = True
        response = client.post(
            f"https://api.telegram.org/bot{bot_token}/setMyCommands",
            json={"commands": TELEGRAM_COMMANDS},
        )
    except httpx.HTTPError:
        raise TelegramMenuError("Telegram command menu registration request failed") from None
    finally:
        httpx_logger.disabled = previous_disabled
        if owns_client:
            client.close()

    if response.status_code >= 400:
        raise TelegramMenuError(
            f"Telegram command menu registration returned HTTP {response.status_code}"
        )
    try:
        payload: dict[str, Any] = response.json()
    except ValueError:
        raise TelegramMenuError("Telegram command menu returned an invalid response") from None
    if payload.get("ok") is not True or payload.get("result") is not True:
        raise TelegramMenuError("Telegram rejected the command menu")
