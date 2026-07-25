from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from inbox2interview.db import Database
from inbox2interview.extraction import DemoExtractor
from inbox2interview.media import SafePdfReader
from inbox2interview.repository import Repository
from inbox2interview.service import AgentService
from inbox2interview.worker import ReminderWorker


@dataclass
class DemoClient:
    sent: list[dict[str, Any]] = field(default_factory=list)

    def send_message(
        self,
        conversation_id: str,
        text: str | None = None,
        html: str | None = None,
        blocks: list[dict[str, Any]] | None = None,
        media: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        event = {
            "conversation_id": conversation_id,
            "text": text,
            "blocks": blocks,
        }
        self.sent.append(event)
        print(f"\nOUTBOUND → {conversation_id}\n{text}")
        return event


@dataclass
class DemoMessage:
    id: str
    conversation_id: str
    channel: str
    sender: dict[str, Any] | None
    text: str | None = None
    subject: str | None = None
    html: str | None = None
    media: list[dict[str, Any]] = field(default_factory=list)
    replies: list[dict[str, Any]] = field(default_factory=list)

    def reply(
        self,
        text: str | None = None,
        html: str | None = None,
        blocks: list[dict[str, Any]] | None = None,
        media: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        event = {"text": text, "blocks": blocks}
        self.replies.append(event)
        print(f"\nREPLY on {self.channel}\n{text}")
        return event


@dataclass
class DemoInteraction:
    conversation_id: str | None
    value: str | None
    sender: dict[str, Any] | None = None
    replies: list[dict[str, Any]] = field(default_factory=list)

    def reply(
        self,
        text: str | None = None,
        html: str | None = None,
        blocks: list[dict[str, Any]] | None = None,
        media: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        event = {"text": text}
        self.replies.append(event)
        print(f"\nBUTTON RESULT\n{text}")
        return event


def main() -> None:
    print("Inbox2Interview — network-free cross-channel demo")
    database = Database("sqlite://")
    database.create_schema()
    repository = Repository(database, default_timezone="Asia/Kolkata")
    client = DemoClient()
    service = AgentService(
        repository=repository,
        extractor=DemoExtractor(),
        client=client,
        pdf_reader=SafePdfReader(),
    )

    start = DemoMessage(
        id="tg-start",
        conversation_id="telegram:student",
        channel="telegram",
        sender={"address": "student_demo"},
        text="/start",
    )
    service.handle_message(start)
    code_match = re.search(r"\[LINK ([A-Z2-9]{8})\]", start.replies[-1]["text"])
    assert code_match
    code = code_match.group(1)

    profile = DemoMessage(
        id="tg-profile",
        conversation_id="telegram:student",
        channel="telegram",
        sender={"address": "student_demo"},
        text="/profile branch=CSE cgpa=8.2 year=2027 backlogs=0",
    )
    service.handle_message(profile)

    email = DemoMessage(
        id="email-notice",
        conversation_id="email:placement",
        channel="email",
        sender={"address": "student@example.edu"},
        subject=f"[LINK {code}] Northstar Labs campus recruitment",
        text=(
            "Northstar Labs invites CSE, IT and ECE students for Graduate Software "
            "Engineer roles. Minimum CGPA is 7.5 with no active backlogs. Applications "
            "close in two days at 6 PM. Bring a resume and latest marksheet."
        ),
    )
    service.handle_message(email)

    card = next(item for item in reversed(client.sent) if item["blocks"])
    track_button = next(
        button
        for button in card["blocks"][0]["buttons"]
        if button["label"] == "Track"
    )
    service.handle_interaction(
        DemoInteraction(
            conversation_id="telegram:student",
            value=track_button["value"],
        )
    )

    user = repository.resolve_user_by_conversation("telegram:student")
    assert user
    notice = repository.list_active_notices(user.id)[0]
    assert notice.deadline_at
    worker = ReminderWorker(repository=repository, client=client)
    worker.run_once(now=notice.deadline_at - timedelta(hours=3))

    digest = DemoMessage(
        id="tg-digest",
        conversation_id="telegram:student",
        channel="telegram",
        sender={"address": "student_demo"},
        text="/digest",
    )
    service.handle_message(digest)
    print("\nDemo complete: email evidence → Telegram action → proactive reminder → email digest.")


if __name__ == "__main__":
    main()
