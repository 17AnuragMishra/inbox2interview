from __future__ import annotations

import logging
import signal
import sys
from types import FrameType

from caspian_sdk import CommClient

from inbox2interview.config import ConfigurationError, Settings
from inbox2interview.db import Database
from inbox2interview.extraction import OpenAICompatibleExtractor
from inbox2interview.media import SafePdfReader
from inbox2interview.repository import Repository
from inbox2interview.service import AgentService
from inbox2interview.telegram_menu import TelegramMenuError, register_telegram_commands
from inbox2interview.worker import ReminderWorker


def main() -> None:
    try:
        settings = Settings.from_env()
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc

    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # Polling is intentionally frequent. Keep production logs useful and avoid
    # recording provider URLs that may contain credentials.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    signal.signal(signal.SIGTERM, _request_shutdown)
    database = Database(settings.database_url)
    database.create_schema()
    repository = Repository(database, default_timezone=settings.app_timezone)

    client = CommClient(
        api_key=settings.caspian_api_key,
        base_url=settings.caspian_base_url,
    )
    email = client.connect_email(username=settings.caspian_email_username)
    telegram = client.connect_telegram(bot_token=settings.telegram_bot_token)
    try:
        register_telegram_commands(settings.telegram_bot_token)
        logging.getLogger(__name__).info("Telegram command menu registered")
    except TelegramMenuError as exc:
        logging.getLogger(__name__).warning("%s; agent startup will continue", exc)

    extractor = OpenAICompatibleExtractor(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
    )
    service = AgentService(
        repository=repository,
        extractor=extractor,
        client=client,
        pdf_reader=SafePdfReader(),
    )
    worker = ReminderWorker(
        repository=repository,
        client=client,
        poll_seconds=settings.reminder_poll_seconds,
    )

    client.on_message(service.handle_message)
    client.on_interaction(service.handle_interaction)
    worker.start()
    print(
        "Inbox2Interview is live\n"
        f"Email: {email.get('address', 'connected')}\n"
        f"Telegram: {telegram.get('address', 'connected')}"
    )
    try:
        client.listen(concurrency="queue")
    except KeyboardInterrupt:
        pass
    finally:
        worker.stop()
        client.close()


def _request_shutdown(_: int, __: FrameType | None) -> None:
    raise KeyboardInterrupt


if __name__ == "__main__":
    main()
