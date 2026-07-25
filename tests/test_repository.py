from __future__ import annotations

from datetime import UTC, datetime, timedelta

from inbox2interview.repository import Repository
from inbox2interview.schemas import NoticeExtraction


def extraction(
    *,
    deadline: datetime | None,
    ambiguous: bool = False,
    confidence: float = 0.95,
) -> NoticeExtraction:
    return NoticeExtraction(
        company="Acme",
        role="Graduate Engineer",
        eligible_branches=["CSE"],
        deadline=deadline,
        deadline_text="tomorrow at 6 PM",
        deadline_ambiguous=ambiguous,
        confidence=confidence,
    )


def linked_user(repository: Repository, now: datetime) -> str:
    user = repository.create_telegram_user(
        sender_address="student",
        conversation_id="telegram:1",
    )
    code = repository.issue_link_code(user.id, now=now)
    linked = repository.consume_link_code(
        code,
        email_address="student@example.edu",
        conversation_id="email:1",
        now=now,
    )
    assert linked
    return linked.id


def test_link_code_is_single_use_and_expires(repository: Repository) -> None:
    now = datetime(2026, 7, 25, tzinfo=UTC)
    user = repository.create_telegram_user(
        sender_address="student",
        conversation_id="telegram:1",
    )
    code = repository.issue_link_code(user.id, now=now)
    assert (
        repository.consume_link_code(
            code,
            email_address="student@example.edu",
            conversation_id="email:1",
            now=now + timedelta(minutes=14),
        )
        is not None
    )
    assert (
        repository.consume_link_code(
            code,
            email_address="other@example.edu",
            conversation_id="email:2",
            now=now + timedelta(minutes=14),
        )
        is None
    )

    expired = repository.issue_link_code(user.id, now=now)
    assert (
        repository.consume_link_code(
            expired,
            email_address="other@example.edu",
            conversation_id="email:2",
            now=now + timedelta(minutes=16),
        )
        is None
    )


def test_notice_deduplication_is_per_user(repository: Repository) -> None:
    now = datetime(2026, 7, 25, tzinfo=UTC)
    user_id = linked_user(repository, now)
    first, created = repository.create_notice(
        user_id=user_id,
        source_message_id="message:1",
        source_content="Acme hires graduate engineers. Deadline tomorrow at six.",
        extraction=extraction(deadline=now + timedelta(days=2)),
    )
    duplicate, duplicate_created = repository.create_notice(
        user_id=user_id,
        source_message_id="message:2",
        source_content="Acme hires graduate engineers. Deadline tomorrow at six.",
        extraction=extraction(deadline=now + timedelta(days=2)),
    )
    assert created is True
    assert duplicate_created is False
    assert duplicate.id == first.id


def test_ambiguous_deadline_cannot_schedule_until_confirmed(repository: Repository) -> None:
    now = datetime(2026, 7, 25, 6, tzinfo=UTC)
    user_id = linked_user(repository, now)
    notice, _ = repository.create_notice(
        user_id=user_id,
        source_message_id="message:1",
        source_content="Acme hires graduate engineers. Deadline soon but unclear.",
        extraction=extraction(
            deadline=now + timedelta(days=2),
            ambiguous=True,
            confidence=0.7,
        ),
    )
    assert repository.schedule_reminders(notice.id, user_id, now=now) == []
    repository.confirm_deadline(notice.id, user_id)
    reminders = repository.schedule_reminders(notice.id, user_id, now=now)
    assert {item.kind for item in reminders} == {"24h", "3h"}


def test_under_24_hours_gets_immediate_and_three_hour_reminders(
    repository: Repository,
) -> None:
    now = datetime(2026, 7, 25, 6, tzinfo=UTC)
    user_id = linked_user(repository, now)
    notice, _ = repository.create_notice(
        user_id=user_id,
        source_message_id="message:1",
        source_content="Acme hires graduate engineers. Deadline is in ten hours.",
        extraction=extraction(deadline=now + timedelta(hours=10)),
    )
    reminders = repository.schedule_reminders(notice.id, user_id, now=now)
    assert {item.kind for item in reminders} == {"immediate", "3h"}


def test_freshly_claimed_reminder_is_not_claimed_twice(repository: Repository) -> None:
    now = datetime(2026, 7, 25, 6, tzinfo=UTC)
    user_id = linked_user(repository, now)
    notice, _ = repository.create_notice(
        user_id=user_id,
        source_message_id="message:1",
        source_content="Acme hires graduate engineers. Deadline is in ten hours.",
        extraction=extraction(deadline=now + timedelta(hours=10)),
    )
    repository.set_notice_status(notice.id, user_id, "tracked")
    repository.schedule_reminders(notice.id, user_id, now=now)
    first = repository.claim_due_reminders(now=now)
    second = repository.claim_due_reminders(now=now)
    assert len(first) == 1
    assert second == []


def test_usage_metrics_are_aggregate_only(repository: Repository) -> None:
    now = datetime(2026, 7, 25, 6, tzinfo=UTC)
    user_id = linked_user(repository, now)
    notice, _ = repository.create_notice(
        user_id=user_id,
        source_message_id="message:1",
        source_content="Acme hires graduate engineers. Deadline is in ten hours.",
        extraction=extraction(deadline=now + timedelta(hours=10)),
    )
    repository.set_notice_status(notice.id, user_id, "tracked")
    assert repository.usage_metrics() == {
        "linked_users": 1,
        "notices_processed": 1,
        "confirmed_deadlines": 1,
        "status_actions": 1,
    }
