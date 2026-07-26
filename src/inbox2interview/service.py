from __future__ import annotations

import logging
import re
import shlex
from datetime import UTC, datetime
from typing import Any, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import ValidationError

from inbox2interview.eligibility import evaluate_eligibility
from inbox2interview.extraction import ExtractionError, NoticeExtractor
from inbox2interview.media import MediaError, SafePdfReader, compose_notice_content
from inbox2interview.models import Notice, User
from inbox2interview.rendering import digest_text, notice_blocks, notice_text
from inbox2interview.repository import IdentityConflict, Repository
from inbox2interview.schemas import NoticeExtraction, StudentProfile

logger = logging.getLogger(__name__)

LINK_PATTERN = re.compile(r"\[\s*LINK\s+([A-Z2-9]{8})\s*\]", re.IGNORECASE)


class CaspianClient(Protocol):
    def send_message(
        self,
        conversation_id: str,
        text: str | None = None,
        html: str | None = None,
        blocks: list[dict[str, Any]] | None = None,
        media: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]: ...


class MessageLike(Protocol):
    id: str
    conversation_id: str
    channel: str
    sender: dict[str, Any] | None
    subject: str | None
    text: str | None
    html: str | None
    media: list[dict[str, Any]]

    def reply(
        self,
        text: str | None = None,
        html: str | None = None,
        blocks: list[dict[str, Any]] | None = None,
        media: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]: ...


class InteractionLike(Protocol):
    conversation_id: str | None
    value: str | None
    sender: dict[str, Any] | None

    def reply(
        self,
        text: str | None = None,
        html: str | None = None,
        blocks: list[dict[str, Any]] | None = None,
        media: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]: ...


class AgentService:
    def __init__(
        self,
        *,
        repository: Repository,
        extractor: NoticeExtractor,
        client: CaspianClient,
        pdf_reader: SafePdfReader | None = None,
    ) -> None:
        self.repository = repository
        self.extractor = extractor
        self.client = client
        self.pdf_reader = pdf_reader or SafePdfReader()

    def handle_message(self, message: MessageLike) -> None:
        channel = (message.channel or "").casefold()
        sender = _sender_address(message.sender)
        logger.info(
            "message received",
            extra={
                "message_id": message.id,
                "channel": channel,
                "has_media": bool(message.media),
            },
        )
        if channel == "telegram":
            self._handle_telegram(message, sender)
            return
        if channel == "email":
            self._handle_email(message, sender)
            return
        message.reply("Inbox2Interview currently accepts placement notices on email and Telegram.")

    def handle_interaction(self, interaction: InteractionLike) -> None:
        if not interaction.conversation_id:
            logger.warning("interaction missing conversation context")
            return
        if not interaction.value:
            self._respond_to_interaction(interaction, "This action is missing its value.")
            return
        user = self.repository.resolve_user_by_conversation(interaction.conversation_id)
        if not user:
            self._respond_to_interaction(
                interaction,
                "Your identity is not linked. Send /start to the Telegram bot.",
            )
            return
        try:
            action, notice_id = interaction.value.split(":", 1)
        except ValueError:
            self._respond_to_interaction(interaction, "Unknown action.")
            return
        notice = self.repository.get_notice_for_user(notice_id, user.id)
        if not notice:
            self._respond_to_interaction(
                interaction,
                "That placement notice no longer exists.",
            )
            return

        if action == "confirm":
            try:
                notice = self.repository.confirm_deadline(notice.id, user.id)
            except LookupError:
                self._respond_to_interaction(
                    interaction,
                    "There is no deadline to confirm.",
                )
                return
            notice = self.repository.set_notice_status(notice.id, user.id, "tracked")
            reminders = self.repository.schedule_reminders(notice.id, user.id)
            self._respond_to_interaction(
                interaction,
                f"Deadline confirmed and tracked. {len(reminders)} reminder(s) scheduled.",
            )
        elif action == "track":
            if notice.deadline_at and not notice.deadline_confirmed:
                self._respond_to_interaction(
                    interaction,
                    "Confirm the extracted deadline before tracking this notice.",
                )
                return
            notice = self.repository.set_notice_status(notice.id, user.id, "tracked")
            reminders = self.repository.schedule_reminders(notice.id, user.id)
            suffix = (
                f"{len(reminders)} reminder(s) scheduled."
                if notice.deadline_at
                else "No deadline was available, so no reminders were scheduled."
            )
            self._respond_to_interaction(
                interaction,
                f"Tracking {notice.company} — {notice.role}. {suffix}",
            )
        elif action in {"applied", "skip"}:
            status = "applied" if action == "applied" else "skipped"
            notice = self.repository.set_notice_status(notice.id, user.id, status)
            self._respond_to_interaction(
                interaction,
                f"Marked {notice.company} — {notice.role} as {status}.",
            )
        elif action == "correct":
            self.repository.set_notice_status(notice.id, user.id, "needs_review")
            self._respond_to_interaction(
                interaction,
                "Send this on Telegram with the corrected ISO timestamp:\n"
                f"/correct {notice.id} deadline=2026-08-15T18:00:00+05:30",
            )
        else:
            self._respond_to_interaction(interaction, "Unknown action.")

    def _respond_to_interaction(
        self,
        interaction: InteractionLike,
        text: str,
    ) -> None:
        """A button lives on an outbound card, so send into its conversation.

        Caspian's reply endpoint accepts inbound source messages only. Interaction
        source cards are outbound messages and must not be passed to reply().
        """
        if not interaction.conversation_id:
            logger.warning("cannot respond to interaction without conversation")
            return
        self.client.send_message(interaction.conversation_id, text=text)

    def _handle_telegram(self, message: MessageLike, sender: str) -> None:
        user = self.repository.resolve_user(
            channel="telegram",
            sender_address=sender,
            conversation_id=message.conversation_id,
        )
        text = (message.text or "").strip()
        command = text.split(maxsplit=1)[0].casefold() if text else ""
        if command == "/start" or not user:
            if not user:
                try:
                    user = self.repository.create_telegram_user(
                        sender_address=sender,
                        conversation_id=message.conversation_id,
                    )
                except IdentityConflict:
                    message.reply("This Telegram account is already linked.")
                    return
            code = self.repository.issue_link_code(user.id)
            message.reply(
                "Welcome to Inbox2Interview.\n\n"
                f"Forward a placement email to the agent with [LINK {code}] in the subject. "
                "This code expires in 15 minutes and works once.\n\n"
                "Then add your profile:\n"
                "/profile branch=CSE cgpa=8.2 year=2027 backlogs=0"
            )
            return
        self._handle_command(message, user, text)

    def _handle_email(self, message: MessageLike, sender: str) -> None:
        candidate = "\n".join(
            value for value in [message.subject or "", message.text or ""] if value
        )
        link_match = LINK_PATTERN.search(candidate)
        user: User | None = None
        if link_match:
            try:
                user = self.repository.consume_link_code(
                    link_match.group(1),
                    email_address=sender,
                    conversation_id=message.conversation_id,
                )
            except IdentityConflict as exc:
                message.reply(str(exc))
                return
            if not user:
                message.reply(
                    "That link code is invalid or expired. Send /start to the Telegram bot "
                    "to generate a new one."
                )
                return
            message.reply("Email linked. I am now extracting this placement notice.")
            telegram = self.repository.channel_identity(user.id, "telegram")
            if telegram:
                self.client.send_message(
                    telegram.conversation_id,
                    text=f"Email {sender} is now linked. Processing your forwarded notice.",
                )
        if not user:
            user = self.repository.resolve_user(
                channel="email",
                sender_address=sender,
                conversation_id=message.conversation_id,
            )
        if not user:
            message.reply(
                "This email is not linked yet. Send /start to the Inbox2Interview Telegram "
                "bot, then forward this email again with the generated [LINK code] subject."
            )
            return
        text = (message.text or "").strip()
        if text.startswith("/"):
            self._handle_command(message, user, text)
            return
        self._ingest_notice(message, user)

    def _handle_command(self, message: MessageLike, user: User, text: str) -> None:
        if not text:
            message.reply(_help_text())
            return
        command, _, args = text.partition(" ")
        command = command.casefold()
        try:
            if command in {"help", "/help"}:
                message.reply(_help_text())
            elif command == "/profile":
                self._profile_command(message, user, args)
            elif command == "/list":
                self._list_command(message, user)
            elif command == "/digest":
                self._digest_command(message, user)
            elif command == "/timezone":
                self._timezone_command(message, user, args)
            elif command == "/unlink":
                self._unlink_command(message, user, args)
            elif command == "/delete_me":
                self._delete_command(message, user, args)
            elif command == "/correct":
                self._correct_command(message, user, args)
            else:
                message.reply(_help_text())
        except (ValueError, ValidationError) as exc:
            message.reply(f"Invalid command: {_safe_validation_message(exc)}")

    def _profile_command(self, message: MessageLike, user: User, args: str) -> None:
        if not args.strip():
            message.reply(_profile_text(self.repository.get_profile(user.id)))
            return
        raw = _key_values(args)
        values: dict[str, Any] = {}
        aliases = {
            "branch": "branch",
            "cgpa": "cgpa",
            "year": "graduation_year",
            "graduation_year": "graduation_year",
            "backlogs": "active_backlogs",
            "active_backlogs": "active_backlogs",
        }
        for key, value in raw.items():
            field = aliases.get(key)
            if not field:
                raise ValueError(f"unknown profile field {key}")
            if field == "cgpa":
                values[field] = float(value)
            elif field in {"graduation_year", "active_backlogs"}:
                values[field] = int(value)
            else:
                values[field] = value.replace("_", " ")
        validated = StudentProfile.model_validate(
            {**self.repository.get_profile(user.id).model_dump(), **values}
        )
        profile = self.repository.update_profile(user.id, validated.model_dump())
        message.reply("Profile saved.\n\n" + _profile_text(profile))

    def _list_command(self, message: MessageLike, user: User) -> None:
        notices = self.repository.list_active_notices(user.id)
        if not notices:
            message.reply("No active placement notices. Forward one to the agent email.")
            return
        lines = ["Active placement notices", ""]
        for notice in notices:
            deadline = _format_deadline(notice.deadline_at, user.timezone)
            lines.append(
                f"• {notice.company} — {notice.role}\n"
                f"  {deadline} · {notice.status.replace('_', ' ')} · {notice.id[:8]}"
            )
        message.reply("\n".join(lines))

    def _digest_command(self, message: MessageLike, user: User) -> None:
        notices = self.repository.list_active_notices(user.id)
        digest = digest_text(user, notices, now=datetime.now(UTC))
        email = self.repository.channel_identity(user.id, "email")
        if message.channel == "email":
            message.reply(digest)
        elif email:
            self.client.send_message(email.conversation_id, text=digest)
            message.reply("I sent the current digest to your linked email.")
        else:
            message.reply("Link an email first; send /start for a new linking code.")

    def _timezone_command(self, message: MessageLike, user: User, args: str) -> None:
        timezone = args.strip()
        if not timezone:
            message.reply(f"Current timezone: {user.timezone}\nUsage: /timezone Asia/Kolkata")
            return
        try:
            ZoneInfo(timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("unknown IANA timezone") from exc
        self.repository.set_timezone(user.id, timezone)
        message.reply(f"Timezone updated to {timezone}.")

    def _unlink_command(self, message: MessageLike, user: User, args: str) -> None:
        channel = args.strip().casefold()
        if channel not in {"email", "telegram"}:
            message.reply("Usage: /unlink email or /unlink telegram")
            return
        message.reply(f"Unlinked {channel}.")
        self.repository.unlink_identity(user.id, channel)

    def _delete_command(self, message: MessageLike, user: User, args: str) -> None:
        if args.strip() != "CONFIRM":
            message.reply(
                "This permanently deletes your profile, identities, notices, and reminders.\n"
                "Type /delete_me CONFIRM to continue."
            )
            return
        message.reply("Your Inbox2Interview data has been deleted.")
        self.repository.delete_user(user.id)

    def _correct_command(self, message: MessageLike, user: User, args: str) -> None:
        parts = shlex.split(args)
        if len(parts) != 2 or not parts[1].startswith("deadline="):
            message.reply(
                "Usage: /correct NOTICE_ID deadline=2026-08-15T18:00:00+05:30"
            )
            return
        deadline = datetime.fromisoformat(parts[1].split("=", 1)[1])
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=ZoneInfo(user.timezone))
        notice = self.repository.correct_deadline(
            parts[0], user.id, deadline.astimezone(UTC)
        )
        message.reply(
            f"Corrected deadline for {notice.company} — {notice.role}. "
            "Tap Track on the original card to schedule reminders."
        )

    def _ingest_notice(self, message: MessageLike, user: User) -> None:
        try:
            content = compose_notice_content(
                subject=LINK_PATTERN.sub("", message.subject or ""),
                text=message.text,
                html=message.html,
                media=message.media,
                pdf_reader=self.pdf_reader,
            )
            extraction = self.extractor.extract(content, timezone=user.timezone)
        except (MediaError, ExtractionError) as exc:
            message.reply(f"I could not process this notice: {exc}")
            return
        notice, created = self.repository.create_notice(
            user_id=user.id,
            source_message_id=message.id,
            source_content=content,
            extraction=extraction,
        )
        profile = self.repository.get_profile(user.id)
        decision = evaluate_eligibility(profile, extraction)
        telegram = self.repository.channel_identity(user.id, "telegram")
        text = notice_text(notice, decision, user.timezone)
        blocks = notice_blocks(notice, decision, user.timezone)
        if telegram:
            self.client.send_message(telegram.conversation_id, text=text, blocks=blocks)
        if created:
            message.reply(
                "Notice extracted and sent to Telegram for review. "
                "Reminders start only after you track it."
            )
        else:
            message.reply(
                f"This is a duplicate of {notice.company} — {notice.role}; "
                f"its current status is {notice.status}."
            )


def extraction_from_notice(notice: Notice) -> NoticeExtraction:
    requirements = notice.requirements
    return NoticeExtraction.model_validate(
        {
            "company": notice.company,
            "role": notice.role,
            "locations": notice.locations,
            "eligible_branches": requirements.get("eligible_branches", []),
            "minimum_cgpa": requirements.get("minimum_cgpa"),
            "backlogs_allowed": requirements.get("backlogs_allowed"),
            "graduation_years": requirements.get("graduation_years", []),
            "deadline": notice.deadline_at,
            "deadline_text": notice.deadline_text,
            "deadline_ambiguous": not notice.deadline_confirmed,
            "application_url": notice.application_url,
            "required_documents": notice.required_documents,
            "confidence": notice.confidence,
            "source_quotes": notice.source_quotes,
            "missing_fields": notice.missing_fields,
        }
    )


def _sender_address(sender: dict[str, Any] | None) -> str:
    if not sender:
        return "unknown"
    return str(sender.get("address") or sender.get("id") or "unknown").strip().casefold()


def _key_values(value: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for token in shlex.split(value):
        key, separator, item = token.partition("=")
        if not separator or not key or not item:
            raise ValueError("profile fields must use key=value")
        result[key.casefold()] = item
    return result


def _profile_text(profile: StudentProfile) -> str:
    return (
        f"Branch: {profile.branch or 'not set'}\n"
        f"CGPA: {profile.cgpa if profile.cgpa is not None else 'not set'}\n"
        f"Graduation year: {profile.graduation_year or 'not set'}\n"
        "Active backlogs: "
        f"{profile.active_backlogs if profile.active_backlogs is not None else 'not set'}"
    )


def _format_deadline(value: datetime | None, timezone: str) -> str:
    if not value:
        return "No deadline"
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(ZoneInfo(timezone)).strftime("%d %b %Y, %I:%M %p %Z")


def _safe_validation_message(exc: ValueError | ValidationError) -> str:
    if isinstance(exc, ValidationError):
        first = exc.errors()[0]
        return f"{first['loc'][-1]}: {first['msg']}"
    return str(exc)


def _help_text() -> str:
    return (
        "Inbox2Interview commands\n\n"
        "/start — generate an email linking code\n"
        "/profile branch=CSE cgpa=8.2 year=2027 backlogs=0\n"
        "/list — active placement notices\n"
        "/digest — send a digest to linked email\n"
        "/timezone Asia/Kolkata\n"
        "/unlink email|telegram\n"
        "/delete_me — delete your data\n"
        "help — show this message"
    )
