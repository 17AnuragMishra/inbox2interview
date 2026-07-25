from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from zoneinfo import ZoneInfo

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from inbox2interview.db import Database
from inbox2interview.models import (
    DigestDelivery,
    Identity,
    LinkCode,
    Notice,
    NoticeEvent,
    Reminder,
    User,
    utcnow,
)
from inbox2interview.schemas import NoticeExtraction, StudentProfile

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class IdentityConflict(RuntimeError):
    pass


class Repository:
    def __init__(self, db: Database, *, default_timezone: str) -> None:
        self.db = db
        self.default_timezone = default_timezone

    def resolve_user(
        self,
        *,
        channel: str,
        sender_address: str,
        conversation_id: str,
        touch: bool = True,
    ) -> User | None:
        with self.db.session() as session:
            identity = session.scalar(
                select(Identity)
                .options(selectinload(Identity.user))
                .where(
                    Identity.channel == channel,
                    or_(
                        Identity.conversation_id == conversation_id,
                        Identity.sender_address == sender_address,
                    ),
                )
            )
            if not identity:
                return None
            if touch:
                identity.last_seen_at = utcnow()
                if channel == "email" and identity.conversation_id != conversation_id:
                    identity.conversation_id = conversation_id
            return identity.user

    def resolve_user_by_conversation(self, conversation_id: str) -> User | None:
        with self.db.session() as session:
            identity = session.scalar(
                select(Identity)
                .options(selectinload(Identity.user))
                .where(Identity.conversation_id == conversation_id)
            )
            return identity.user if identity else None

    def get_user(self, user_id: str) -> User | None:
        with self.db.session() as session:
            return session.get(User, user_id)

    def create_telegram_user(
        self,
        *,
        sender_address: str,
        conversation_id: str,
    ) -> User:
        existing = self.resolve_user(
            channel="telegram",
            sender_address=sender_address,
            conversation_id=conversation_id,
        )
        if existing:
            return existing
        with self.db.session() as session:
            user = User(timezone=self.default_timezone)
            session.add(user)
            session.flush()
            session.add(
                Identity(
                    user_id=user.id,
                    channel="telegram",
                    sender_address=sender_address,
                    conversation_id=conversation_id,
                )
            )
            try:
                session.flush()
            except IntegrityError as exc:
                raise IdentityConflict("This Telegram identity is already linked") from exc
            return user

    def issue_link_code(
        self,
        user_id: str,
        *,
        now: datetime | None = None,
        lifetime: timedelta = timedelta(minutes=15),
    ) -> str:
        now = now or utcnow()
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
        with self.db.session() as session:
            session.execute(
                update(LinkCode)
                .where(LinkCode.user_id == user_id, LinkCode.consumed_at.is_(None))
                .values(consumed_at=now)
            )
            session.add(
                LinkCode(
                    user_id=user_id,
                    code_hash=_hash_code(code),
                    expires_at=now + lifetime,
                )
            )
        return code

    def consume_link_code(
        self,
        code: str,
        *,
        email_address: str,
        conversation_id: str,
        now: datetime | None = None,
    ) -> User | None:
        now = now or utcnow()
        with self.db.session() as session:
            link = session.scalar(
                select(LinkCode)
                .where(
                    LinkCode.code_hash == _hash_code(code),
                    LinkCode.consumed_at.is_(None),
                    LinkCode.expires_at > now,
                )
                .with_for_update()
            )
            if not link:
                return None
            existing = session.scalar(
                select(Identity).where(
                    Identity.channel == "email",
                    Identity.sender_address == email_address,
                )
            )
            if existing and existing.user_id != link.user_id:
                raise IdentityConflict("This email address is already linked to another user")
            if existing:
                existing.conversation_id = conversation_id
                existing.last_seen_at = now
            else:
                session.add(
                    Identity(
                        user_id=link.user_id,
                        channel="email",
                        sender_address=email_address,
                        conversation_id=conversation_id,
                    )
                )
            link.consumed_at = now
            return session.get(User, link.user_id)

    def channel_identity(self, user_id: str, channel: str) -> Identity | None:
        with self.db.session() as session:
            return session.scalar(
                select(Identity)
                .where(Identity.user_id == user_id, Identity.channel == channel)
                .order_by(Identity.last_seen_at.desc())
            )

    def update_profile(self, user_id: str, values: dict[str, Any]) -> StudentProfile:
        allowed = {"branch", "cgpa", "graduation_year", "active_backlogs"}
        with self.db.session() as session:
            user = session.get(User, user_id)
            if not user:
                raise LookupError("User not found")
            for key, value in values.items():
                if key in allowed:
                    setattr(user, key, value)
            session.flush()
            return _profile(user)

    def get_profile(self, user_id: str) -> StudentProfile:
        with self.db.session() as session:
            user = session.get(User, user_id)
            if not user:
                raise LookupError("User not found")
            return _profile(user)

    def set_timezone(self, user_id: str, timezone: str) -> None:
        ZoneInfo(timezone)
        with self.db.session() as session:
            user = session.get(User, user_id)
            if not user:
                raise LookupError("User not found")
            user.timezone = timezone

    def create_notice(
        self,
        *,
        user_id: str,
        source_message_id: str,
        source_content: str,
        extraction: NoticeExtraction,
    ) -> tuple[Notice, bool]:
        source_hash = hashlib.sha256(_normalize(source_content).encode()).hexdigest()
        deadline_key = extraction.deadline.isoformat() if extraction.deadline else "none"
        dedupe_material = "|".join(
            [
                _normalize(extraction.company),
                _normalize(extraction.role),
                deadline_key,
                source_hash,
            ]
        )
        dedupe_key = hashlib.sha256(dedupe_material.encode()).hexdigest()
        requirements = {
            "eligible_branches": extraction.eligible_branches,
            "minimum_cgpa": extraction.minimum_cgpa,
            "backlogs_allowed": extraction.backlogs_allowed,
            "graduation_years": extraction.graduation_years,
        }
        deadline_confirmed = bool(
            extraction.deadline
            and not extraction.deadline_ambiguous
            and extraction.confidence >= 0.85
        )
        status = "needs_review" if not deadline_confirmed else "untracked"
        with self.db.session() as session:
            existing = session.scalar(
                select(Notice).where(
                    Notice.user_id == user_id,
                    Notice.dedupe_key == dedupe_key,
                )
            )
            if existing:
                return existing, False
            replay = session.scalar(
                select(Notice).where(Notice.source_message_id == source_message_id)
            )
            if replay:
                return replay, False
            notice = Notice(
                user_id=user_id,
                source_message_id=source_message_id,
                source_hash=source_hash,
                dedupe_key=dedupe_key,
                company=extraction.company,
                role=extraction.role,
                locations=extraction.locations,
                requirements=requirements,
                required_documents=extraction.required_documents,
                application_url=(
                    str(extraction.application_url) if extraction.application_url else None
                ),
                deadline_at=extraction.deadline,
                deadline_text=extraction.deadline_text,
                deadline_confirmed=deadline_confirmed,
                confidence=extraction.confidence,
                source_quotes=extraction.source_quotes,
                source_excerpt=source_content[:1200],
                missing_fields=extraction.missing_fields,
                status=status,
            )
            session.add(notice)
            session.flush()
            session.add(
                NoticeEvent(
                    notice_id=notice.id,
                    from_status=None,
                    to_status=status,
                    actor="agent",
                )
            )
            return notice, True

    def get_notice_for_user(self, notice_id: str, user_id: str) -> Notice | None:
        with self.db.session() as session:
            return session.scalar(
                select(Notice).where(Notice.id == notice_id, Notice.user_id == user_id)
            )

    def set_notice_status(
        self,
        notice_id: str,
        user_id: str,
        status: str,
        *,
        actor: str = "user",
    ) -> Notice:
        with self.db.session() as session:
            notice = session.scalar(
                select(Notice).where(Notice.id == notice_id, Notice.user_id == user_id)
            )
            if not notice:
                raise LookupError("Notice not found")
            old = notice.status
            notice.status = status
            notice.updated_at = utcnow()
            if old != status:
                session.add(
                    NoticeEvent(
                        notice_id=notice.id,
                        from_status=old,
                        to_status=status,
                        actor=actor,
                    )
                )
            if status in {"applied", "skipped"}:
                session.execute(
                    update(Reminder)
                    .where(
                        Reminder.notice_id == notice.id,
                        Reminder.status.in_(["pending", "processing"]),
                    )
                    .values(status="cancelled")
                )
            return notice

    def confirm_deadline(self, notice_id: str, user_id: str) -> Notice:
        with self.db.session() as session:
            notice = session.scalar(
                select(Notice).where(Notice.id == notice_id, Notice.user_id == user_id)
            )
            if not notice or not notice.deadline_at:
                raise LookupError("Notice or deadline not found")
            notice.deadline_confirmed = True
            return notice

    def correct_deadline(
        self,
        notice_id: str,
        user_id: str,
        deadline: datetime,
    ) -> Notice:
        with self.db.session() as session:
            notice = session.scalar(
                select(Notice).where(Notice.id == notice_id, Notice.user_id == user_id)
            )
            if not notice:
                raise LookupError("Notice not found")
            notice.deadline_at = deadline
            notice.deadline_text = deadline.isoformat()
            notice.deadline_confirmed = True
            old = notice.status
            notice.status = "untracked"
            session.execute(
                update(Reminder)
                .where(
                    Reminder.notice_id == notice.id,
                    Reminder.status.in_(["pending", "processing"]),
                )
                .values(status="cancelled")
            )
            if old != "untracked":
                session.add(
                    NoticeEvent(
                        notice_id=notice.id,
                        from_status=old,
                        to_status="untracked",
                        actor="user",
                    )
                )
            return notice

    def list_active_notices(
        self,
        user_id: str,
        *,
        now: datetime | None = None,
        limit: int = 20,
    ) -> list[Notice]:
        now = now or utcnow()
        with self.db.session() as session:
            return list(
                session.scalars(
                    select(Notice)
                    .where(
                        Notice.user_id == user_id,
                        Notice.status.not_in(["applied", "skipped"]),
                        or_(Notice.deadline_at.is_(None), Notice.deadline_at >= now),
                    )
                    .order_by(Notice.deadline_at.asc().nulls_last(), Notice.created_at.desc())
                    .limit(limit)
                )
            )

    def schedule_reminders(
        self,
        notice_id: str,
        user_id: str,
        *,
        now: datetime | None = None,
    ) -> list[Reminder]:
        now = now or utcnow()
        with self.db.session() as session:
            notice = session.scalar(
                select(Notice).where(Notice.id == notice_id, Notice.user_id == user_id)
            )
            if not notice or not notice.deadline_at or not notice.deadline_confirmed:
                return []
            deadline = _as_utc(notice.deadline_at)
            delta = deadline - now
            schedule: list[tuple[str, datetime]] = []
            if delta > timedelta(hours=24):
                schedule.append(("24h", deadline - timedelta(hours=24)))
                schedule.append(("3h", deadline - timedelta(hours=3)))
            elif delta > timedelta(hours=3):
                schedule.append(("immediate", now))
                schedule.append(("3h", deadline - timedelta(hours=3)))
            elif delta.total_seconds() > 0:
                schedule.append(("immediate", now))
            for kind, due_at in schedule:
                exists = session.scalar(
                    select(Reminder).where(
                        Reminder.notice_id == notice.id,
                        Reminder.kind == kind,
                    )
                )
                if not exists:
                    session.add(
                        Reminder(
                            notice_id=notice.id,
                            user_id=user_id,
                            kind=kind,
                            due_at=due_at,
                        )
                    )
            session.flush()
            return list(
                session.scalars(
                    select(Reminder).where(Reminder.notice_id == notice.id)
                )
            )

    def claim_due_reminders(
        self,
        *,
        now: datetime | None = None,
        limit: int = 20,
    ) -> list[Reminder]:
        now = now or utcnow()
        stale = now - timedelta(minutes=10)
        claimed: list[Reminder] = []
        with self.db.session() as session:
            ids = list(
                session.scalars(
                    select(Reminder.id)
                    .where(
                        Reminder.due_at <= now,
                        or_(
                            Reminder.status == "pending",
                            (
                                (Reminder.status == "processing")
                                & (Reminder.claimed_at < stale)
                            ),
                        ),
                    )
                    .order_by(Reminder.due_at.asc())
                    .limit(limit)
                )
            )
            for reminder_id in ids:
                result = session.execute(
                    update(Reminder)
                    .where(
                        Reminder.id == reminder_id,
                        or_(
                            Reminder.status == "pending",
                            and_(
                                Reminder.status == "processing",
                                Reminder.claimed_at < stale,
                            ),
                        ),
                    )
                    .values(
                        status="processing",
                        claimed_at=now,
                        attempts=Reminder.attempts + 1,
                    )
                )
                if cast(CursorResult[Any], result).rowcount:
                    reminder = session.scalar(
                        select(Reminder)
                        .options(selectinload(Reminder.notice))
                        .where(Reminder.id == reminder_id)
                    )
                    if reminder:
                        claimed.append(reminder)
        return claimed

    def complete_reminder(self, reminder_id: str, *, now: datetime | None = None) -> None:
        with self.db.session() as session:
            session.execute(
                update(Reminder)
                .where(Reminder.id == reminder_id)
                .values(
                    status="sent",
                    delivered_at=now or utcnow(),
                    claimed_at=None,
                    last_error=None,
                )
            )

    def fail_reminder(
        self,
        reminder_id: str,
        error: str,
        *,
        now: datetime | None = None,
    ) -> None:
        now = now or utcnow()
        with self.db.session() as session:
            reminder = session.get(Reminder, reminder_id)
            if not reminder:
                return
            if reminder.attempts >= 3:
                reminder.status = "failed"
            else:
                reminder.status = "pending"
                reminder.due_at = now + timedelta(minutes=2**reminder.attempts)
            reminder.claimed_at = None
            reminder.last_error = error[:500]

    def due_digest_users(self, *, now: datetime | None = None) -> list[tuple[User, str]]:
        now = now or utcnow()
        results: list[tuple[User, str]] = []
        with self.db.session() as session:
            for user in session.scalars(select(User)):
                local = now.astimezone(ZoneInfo(user.timezone))
                if local.weekday() != 0 or local.hour not in {8, 9}:
                    continue
                week_key = f"{local.isocalendar().year}-W{local.isocalendar().week:02d}"
                exists = session.scalar(
                    select(DigestDelivery).where(
                        DigestDelivery.user_id == user.id,
                        DigestDelivery.week_key == week_key,
                    )
                )
                if not exists:
                    session.add(
                        DigestDelivery(
                            user_id=user.id,
                            week_key=week_key,
                            status="processing",
                        )
                    )
                    results.append((user, week_key))
        return results

    def complete_digest(
        self,
        user_id: str,
        week_key: str,
        *,
        error: str | None = None,
        now: datetime | None = None,
    ) -> None:
        with self.db.session() as session:
            delivery = session.scalar(
                select(DigestDelivery).where(
                    DigestDelivery.user_id == user_id,
                    DigestDelivery.week_key == week_key,
                )
            )
            if delivery:
                delivery.status = "failed" if error else "sent"
                delivery.last_error = error[:500] if error else None
                delivery.delivered_at = None if error else (now or utcnow())

    def unlink_identity(self, user_id: str, channel: str) -> bool:
        with self.db.session() as session:
            result = session.execute(
                delete(Identity).where(
                    Identity.user_id == user_id,
                    Identity.channel == channel,
                )
            )
            return bool(cast(CursorResult[Any], result).rowcount)

    def delete_user(self, user_id: str) -> bool:
        with self.db.session() as session:
            result = session.execute(delete(User).where(User.id == user_id))
            return bool(cast(CursorResult[Any], result).rowcount)

    def usage_metrics(self) -> dict[str, int]:
        """Aggregate adoption signals without returning identities or notice content."""
        with self.db.session() as session:
            linked_users = session.scalar(
                select(func.count(func.distinct(Identity.user_id))).where(
                    Identity.channel == "email"
                )
            )
            notices_processed = session.scalar(select(func.count(Notice.id)))
            confirmed_deadlines = session.scalar(
                select(func.count(Notice.id)).where(Notice.deadline_confirmed.is_(True))
            )
            status_actions = session.scalar(
                select(func.count(NoticeEvent.id)).where(NoticeEvent.actor == "user")
            )
            return {
                "linked_users": int(linked_users or 0),
                "notices_processed": int(notices_processed or 0),
                "confirmed_deadlines": int(confirmed_deadlines or 0),
                "status_actions": int(status_actions or 0),
            }


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.strip().upper().encode()).hexdigest()


def _normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def _profile(user: User) -> StudentProfile:
    return StudentProfile(
        branch=user.branch,
        cgpa=user.cgpa,
        graduation_year=user.graduation_year,
        active_backlogs=user.active_backlogs,
    )


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
