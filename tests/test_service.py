from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from inbox2interview.extraction import NoticeExtractor
from inbox2interview.repository import Repository
from inbox2interview.schemas import NoticeExtraction
from inbox2interview.service import AgentService
from inbox2interview.worker import ReminderWorker


@dataclass
class FakeClient:
    sent: list[dict[str, Any]] = field(default_factory=list)
    failures_remaining: int = 0

    def send_message(
        self,
        conversation_id: str,
        text: str | None = None,
        html: str | None = None,
        blocks: list[dict] | None = None,
        media: list[dict] | None = None,
    ) -> dict:
        if self.failures_remaining:
            self.failures_remaining -= 1
            raise RuntimeError("temporary delivery failure")
        value = {"conversation_id": conversation_id, "text": text, "blocks": blocks}
        self.sent.append(value)
        return value


@dataclass
class FakeMessage:
    id: str
    conversation_id: str
    channel: str
    sender: dict | None
    text: str | None = None
    subject: str | None = None
    html: str | None = None
    media: list[dict] = field(default_factory=list)
    replies: list[dict[str, Any]] = field(default_factory=list)

    def reply(
        self,
        text: str | None = None,
        html: str | None = None,
        blocks: list[dict] | None = None,
        media: list[dict] | None = None,
    ) -> dict:
        value = {"text": text, "blocks": blocks}
        self.replies.append(value)
        return value


@dataclass
class FakeInteraction:
    conversation_id: str | None
    value: str | None
    sender: dict | None = None
    replies: list[dict[str, Any]] = field(default_factory=list)

    def reply(
        self,
        text: str | None = None,
        html: str | None = None,
        blocks: list[dict] | None = None,
        media: list[dict] | None = None,
    ) -> dict:
        value = {"text": text}
        self.replies.append(value)
        return value


class StubExtractor(NoticeExtractor):
    def __init__(self, deadline: datetime, *, ambiguous: bool = False) -> None:
        self.deadline = deadline
        self.ambiguous = ambiguous

    def extract(self, content: str, *, timezone: str) -> NoticeExtraction:
        assert "Acme" in content
        return NoticeExtraction(
            company="Acme",
            role="Graduate Engineer",
            eligible_branches=["CSE"],
            minimum_cgpa=7.5,
            backlogs_allowed=0,
            graduation_years=[2027],
            deadline=self.deadline,
            deadline_text="27 July, 6 PM",
            deadline_ambiguous=self.ambiguous,
            application_url="https://example.com/apply",
            required_documents=["Resume"],
            confidence=0.7 if self.ambiguous else 0.95,
            source_quotes={"deadline": "Apply before 27 July at 6 PM"},
        )


def build_service(
    repository: Repository,
    deadline: datetime,
    *,
    ambiguous: bool = False,
) -> tuple[AgentService, FakeClient]:
    client = FakeClient()
    service = AgentService(
        repository=repository,
        extractor=StubExtractor(deadline, ambiguous=ambiguous),
        client=client,
    )
    return service, client


def link_and_ingest(
    service: AgentService,
    client: FakeClient,
) -> tuple[FakeMessage, dict[str, Any]]:
    start = FakeMessage(
        id="tg:1",
        conversation_id="telegram:student",
        channel="telegram",
        sender={"address": "student"},
        text="/start",
    )
    service.handle_message(start)
    code = re.search(r"\[LINK ([A-Z2-9]{8})\]", start.replies[-1]["text"]).group(1)  # type: ignore[union-attr]
    service.handle_message(
        FakeMessage(
            id="tg:2",
            conversation_id="telegram:student",
            channel="telegram",
            sender={"address": "student"},
            text="/profile branch=CSE cgpa=8.0 year=2027 backlogs=0",
        )
    )
    email = FakeMessage(
        id="email:1",
        conversation_id="email:notice",
        channel="email",
        sender={"address": "student@example.edu"},
        subject=f"[LINK {code}] Acme placement",
        text=(
            "Acme is hiring Graduate Engineers. CSE only, minimum CGPA 7.5, no "
            "active backlogs. Apply before 27 July at 6 PM with your resume."
        ),
    )
    service.handle_message(email)
    card = next(item for item in reversed(client.sent) if item["blocks"])
    return email, card


def test_shared_handler_links_email_and_sends_telegram_card(
    repository: Repository,
) -> None:
    deadline = datetime.now(UTC) + timedelta(days=2)
    service, client = build_service(repository, deadline)
    email, card = link_and_ingest(service, client)

    assert "sent to Telegram" in email.replies[-1]["text"]
    assert card["conversation_id"] == "telegram:student"
    assert "Matches your known profile" in card["text"]
    assert {button["label"] for button in card["blocks"][0]["buttons"]} >= {
        "Track",
        "Applied",
        "Skip",
        "Correct details",
    }


def test_ambiguous_deadline_requires_confirmation(repository: Repository) -> None:
    deadline = datetime.now(UTC) + timedelta(days=2)
    service, client = build_service(repository, deadline, ambiguous=True)
    _, card = link_and_ingest(service, client)
    buttons = card["blocks"][0]["buttons"]
    track = next(button for button in buttons if button["label"] == "Track")
    interaction = FakeInteraction("telegram:student", track["value"])
    service.handle_interaction(interaction)
    assert "Confirm" in client.sent[-1]["text"]
    assert interaction.replies == []


def test_button_track_and_retryable_proactive_delivery(repository: Repository) -> None:
    now = datetime.now(UTC)
    deadline = now + timedelta(hours=10)
    service, client = build_service(repository, deadline)
    _, card = link_and_ingest(service, client)
    track = next(
        button
        for button in card["blocks"][0]["buttons"]
        if button["label"] == "Track"
    )
    interaction = FakeInteraction("telegram:student", track["value"])
    service.handle_interaction(interaction)
    assert "2 reminder" in client.sent[-1]["text"]
    assert client.sent[-1]["conversation_id"] == "telegram:student"
    assert interaction.replies == []

    worker = ReminderWorker(repository=repository, client=client)
    client.failures_remaining = 1
    worker.run_once(now=now + timedelta(seconds=1))
    # First delivery failed and was requeued. Advance past exponential retry.
    worker.run_once(now=now + timedelta(minutes=3))
    assert any("Urgent placement deadline" in (item["text"] or "") for item in client.sent)


def test_unlinked_email_receives_safe_onboarding_instructions(
    repository: Repository,
) -> None:
    service, _ = build_service(repository, datetime.now(UTC) + timedelta(days=1))
    email = FakeMessage(
        id="email:1",
        conversation_id="email:unknown",
        channel="email",
        sender={"address": "unknown@example.edu"},
        subject="Placement notice",
        text="A sufficiently long placement notice that has not been linked yet.",
    )
    service.handle_message(email)
    assert "/start" in email.replies[-1]["text"]
