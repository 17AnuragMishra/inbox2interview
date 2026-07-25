from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime

from inbox2interview.rendering import digest_text, reminder_text
from inbox2interview.repository import Repository
from inbox2interview.service import CaspianClient

logger = logging.getLogger(__name__)


class ReminderWorker:
    def __init__(
        self,
        *,
        repository: Repository,
        client: CaspianClient,
        poll_seconds: float = 30,
    ) -> None:
        self.repository = repository
        self.client = client
        self.poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run,
            name="inbox2interview-reminders",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=self.poll_seconds + 2)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception:
                logger.exception("reminder worker cycle failed")
            self._stop.wait(self.poll_seconds)

    def run_once(self, *, now: datetime | None = None) -> None:
        now = now or datetime.now(UTC)
        for reminder in self.repository.claim_due_reminders(now=now):
            notice = reminder.notice
            if notice.status != "tracked":
                self.repository.complete_reminder(reminder.id, now=now)
                continue
            user = self.repository.get_user(reminder.user_id)
            telegram = self.repository.channel_identity(reminder.user_id, "telegram")
            if not user or not telegram:
                self.repository.fail_reminder(
                    reminder.id, "No linked Telegram conversation", now=now
                )
                continue
            text = reminder_text(notice, user.timezone, reminder.kind)
            blocks = [
                {
                    "type": "card",
                    "title": f"{notice.company} · {notice.role}",
                    "subtitle": "Placement deadline reminder",
                    "text": text,
                    "buttons": [
                        {"label": "Applied", "value": f"applied:{notice.id}"},
                        {"label": "Skip", "value": f"skip:{notice.id}"},
                    ],
                }
            ]
            try:
                self.client.send_message(
                    telegram.conversation_id,
                    text=text,
                    blocks=blocks,
                )
            except Exception as exc:
                logger.warning(
                    "reminder delivery failed",
                    extra={"reminder_id": reminder.id, "attempt": reminder.attempts},
                )
                self.repository.fail_reminder(reminder.id, type(exc).__name__, now=now)
            else:
                self.repository.complete_reminder(reminder.id, now=now)

        for user, week_key in self.repository.due_digest_users(now=now):
            email = self.repository.channel_identity(user.id, "email")
            if not email:
                self.repository.complete_digest(
                    user.id, week_key, error="No linked email", now=now
                )
                continue
            digest = digest_text(
                user,
                self.repository.list_active_notices(user.id, now=now),
                now=now,
            )
            try:
                self.client.send_message(email.conversation_id, text=digest)
            except Exception as exc:
                logger.warning(
                    "weekly digest delivery failed",
                    extra={"user_id": user.id, "week_key": week_key},
                )
                self.repository.complete_digest(
                    user.id, week_key, error=type(exc).__name__, now=now
                )
            else:
                self.repository.complete_digest(user.id, week_key, now=now)

