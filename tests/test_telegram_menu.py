from __future__ import annotations

import json

import httpx
import pytest

from inbox2interview.telegram_menu import (
    TELEGRAM_COMMANDS,
    TelegramMenuError,
    register_telegram_commands,
)


def test_registers_the_supported_command_menu() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["path"] = request.url.path
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True, "result": True})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        register_telegram_commands("test-token", http=client)

    assert captured["path"] == "/bottest-token/setMyCommands"
    assert captured["body"] == {"commands": TELEGRAM_COMMANDS}
    assert {item["command"] for item in TELEGRAM_COMMANDS} == {
        "start",
        "profile",
        "list",
        "digest",
        "timezone",
        "unlink",
        "delete_me",
        "help",
    }


def test_registration_error_never_exposes_the_bot_token() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"ok": False})

    with (
        httpx.Client(transport=httpx.MockTransport(handler)) as client,
        pytest.raises(TelegramMenuError) as error,
    ):
        register_telegram_commands("super-secret-token", http=client)

    assert "super-secret-token" not in str(error.value)
