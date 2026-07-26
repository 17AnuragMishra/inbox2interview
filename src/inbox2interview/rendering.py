from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from inbox2interview.models import Notice, User
from inbox2interview.schemas import EligibilityDecision, EligibilityStatus


def notice_text(
    notice: Notice,
    decision: EligibilityDecision,
    timezone: str,
) -> str:
    deadline = _deadline_label(notice, timezone)
    eligibility = {
        EligibilityStatus.MATCHES_KNOWN_RULES: "Matches your known profile",
        EligibilityStatus.INELIGIBLE: "Does not match one or more listed rules",
        EligibilityStatus.NEEDS_PROFILE: "Complete your profile to check eligibility",
        EligibilityStatus.NEEDS_REVIEW: "Eligibility rules not found — review manually",
    }[decision.status]
    lines = [
        f"{notice.company} — {notice.role}",
        f"Eligibility: {eligibility}",
        f"Deadline: {deadline}",
        f"Status: {notice.status.replace('_', ' ').title()}",
    ]
    if decision.reasons:
        lines.append("Why: " + "; ".join(decision.reasons[:3]))
    if decision.missing_profile_fields:
        lines.append("Missing profile: " + ", ".join(decision.missing_profile_fields))
    if notice.application_url:
        lines.append(f"Apply: {notice.application_url}")
    if not notice.deadline_confirmed and notice.deadline_at:
        lines.append("Confirm the extracted deadline before reminders are scheduled.")
    return "\n".join(lines)


def notice_blocks(
    notice: Notice,
    decision: EligibilityDecision,
    timezone: str,
) -> list[dict[str, Any]]:
    buttons: list[dict[str, Any]] = [
        {"label": "Track", "value": f"track:{notice.id}"},
        {"label": "Applied", "value": f"applied:{notice.id}"},
        {"label": "Skip", "value": f"skip:{notice.id}"},
        {"label": "Correct details", "value": f"correct:{notice.id}"},
    ]
    if notice.deadline_at and not notice.deadline_confirmed:
        buttons.insert(0, {"label": "Confirm deadline", "value": f"confirm:{notice.id}"})
    return [
        {
            "type": "card",
            "title": f"{notice.company} · {notice.role}",
            "subtitle": _deadline_label(notice, timezone),
            "text": notice_text(notice, decision, timezone),
            "buttons": buttons,
        }
    ]


def digest_text(user: User, notices: list[Notice], *, now: datetime) -> str:
    if not notices:
        return "Inbox2Interview weekly digest\n\nNo active placement deadlines this week."
    lines = ["Inbox2Interview weekly digest", ""]
    for notice in notices[:20]:
        lines.append(
            f"• {notice.company} — {notice.role}\n"
            f"  {_deadline_label(notice, user.timezone)} · "
            f"{notice.status.replace('_', ' ')}"
        )
    lines.extend(["", f"Generated {now.astimezone(ZoneInfo(user.timezone)):%d %b, %I:%M %p}."])
    return "\n".join(lines)


def reminder_text(notice: Notice, timezone: str, kind: str) -> str:
    lead = {
        "24h": "Deadline in about 24 hours",
        "3h": "Urgent: deadline in about 3 hours",
        "immediate": "Urgent placement deadline",
    }.get(kind, "Placement deadline reminder")
    return (
        f"{lead}\n\n{notice.company} — {notice.role}\n"
        f"Deadline: {_deadline_label(notice, timezone)}\n"
        f"Status: {notice.status.title()}"
        + (f"\nApply: {notice.application_url}" if notice.application_url else "")
    )


def _deadline_label(notice: Notice, timezone: str) -> str:
    if notice.deadline_at:
        value = notice.deadline_at
        if value.tzinfo is None:
            value = value.replace(tzinfo=ZoneInfo("UTC"))
        return value.astimezone(ZoneInfo(timezone)).strftime("%d %b %Y, %I:%M %p %Z")
    return notice.deadline_text or "Not found"
