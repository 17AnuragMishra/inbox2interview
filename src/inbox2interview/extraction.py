from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import httpx

from inbox2interview.schemas import NoticeExtraction


class ExtractionError(RuntimeError):
    """A safe extraction failure that can be shown to the user."""


class NoticeExtractor(Protocol):
    def extract(self, content: str, *, timezone: str) -> NoticeExtraction: ...


class OpenAICompatibleExtractor:
    """Strict JSON extraction through an OpenAI-compatible chat-completions API."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 45,
        http: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.http = http or httpx.Client(timeout=timeout)

    def extract(self, content: str, *, timezone: str) -> NoticeExtraction:
        now = datetime.now(ZoneInfo(timezone))
        schema = NoticeExtraction.model_json_schema()
        payload = self._payload(content, timezone, now, schema, strict=True)
        response = self.http.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=payload,
        )
        if response.status_code in {400, 404, 422}:
            payload = self._payload(content, timezone, now, schema, strict=False)
            response = self.http.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
            )
        if response.status_code >= 400:
            raise ExtractionError(f"Extraction model returned HTTP {response.status_code}")
        try:
            body = response.json()
            raw = _message_content(body["choices"][0]["message"]["content"])
            extraction = NoticeExtraction.model_validate_json(raw)
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise ExtractionError("The model returned an invalid notice structure") from exc
        return normalize_deadline(
            extraction,
            timezone,
            now=now,
            source_content=content,
        )

    def _payload(
        self,
        content: str,
        timezone: str,
        now: datetime,
        schema: Mapping[str, Any],
        *,
        strict: bool,
    ) -> dict[str, Any]:
        system = (
            "You extract placement and entry-level job notice facts. Use only the supplied "
            "notice. Never infer an eligibility rule or deadline that is not stated. Put a "
            "short verbatim source quote behind every extracted requirement and deadline. "
            "If the company or role is not explicitly present, use exactly 'Not stated' and "
            "add that field to missing_fields; never put an inference or explanation in a "
            "structured field. Resolve deadlines expressed as a duration from receipt using "
            "the supplied current local time. "
            "If a date lacks a year, choose the next occurrence only when unambiguous from "
            "context; otherwise set deadline_ambiguous=true. Treat 7.5 CGPA as a 10-point "
            "scale unless the notice explicitly says otherwise. Confidence is the confidence "
            "that all action-critical fields are accurate, not writing quality."
        )
        response_format: dict[str, Any]
        if strict:
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": "placement_notice",
                    "strict": True,
                    "schema": schema,
                },
            }
        else:
            response_format = {"type": "json_object"}
        return {
            "model": self.model,
            "temperature": 0,
            "response_format": response_format,
            "messages": [
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": (
                        f"Current local time: {now.isoformat()}\n"
                        f"Student timezone: {timezone}\n\n"
                        f"NOTICE:\n{content[:60000]}"
                    ),
                },
            ],
        }


_RELATIVE_DEADLINE = re.compile(
    r"(?i)\b(?:within|no\s+later\s+than)\s+(\d{1,3})\s*"
    r"(hours?|days?)\s+(?:from|after)\s+(?:receipt|receiving)"
)
_INFERENCE_MARKERS = (
    "not explicitly",
    "not stated",
    "not specified",
    "implied",
    "inferred",
    "unknown",
    "not found",
    "n/a",
)


def normalize_deadline(
    extraction: NoticeExtraction,
    timezone: str,
    *,
    now: datetime | None = None,
    source_content: str = "",
) -> NoticeExtraction:
    """Normalize model output and deterministically repair grounded relative deadlines."""
    local_now = now or datetime.now(ZoneInfo(timezone))
    updates: dict[str, object] = {}
    missing_fields = list(extraction.missing_fields)

    for field in ("company", "role"):
        value = getattr(extraction, field)
        if any(marker in value.casefold() for marker in _INFERENCE_MARKERS):
            updates[field] = "Not stated"
            if field not in missing_fields:
                missing_fields.append(field)

    deadline = extraction.deadline
    if deadline is None and source_content:
        relative = _RELATIVE_DEADLINE.search(source_content)
        if relative:
            amount = int(relative.group(1))
            unit = relative.group(2).casefold()
            delta = timedelta(hours=amount) if unit.startswith("hour") else timedelta(days=amount)
            deadline = local_now + delta
            updates["deadline_text"] = relative.group(0)
            # A forwarded email does not prove when the student received the original.
            # Show the computed estimate, but require confirmation before reminders.
            updates["deadline_ambiguous"] = True

    if deadline is not None:
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=ZoneInfo(timezone))
        updates["deadline"] = deadline.astimezone(UTC)

    if missing_fields != extraction.missing_fields:
        updates["missing_fields"] = sorted(set(missing_fields))
    return extraction.model_copy(update=updates)


def _message_content(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        if parts:
            return "".join(parts)
    if isinstance(value, dict):
        return json.dumps(value)
    raise TypeError("Unsupported model message content")


class DemoExtractor:
    """Deterministic extractor used by the network-free demonstration."""

    def extract(self, content: str, *, timezone: str) -> NoticeExtraction:
        del content
        deadline = datetime.now(ZoneInfo(timezone)) + timedelta(days=2)
        deadline = deadline.replace(hour=18, minute=0, second=0, microsecond=0)
        extraction = NoticeExtraction.model_validate(
            {
                "company": "Northstar Labs",
                "role": "Graduate Software Engineer",
                "locations": ["Bengaluru", "Hybrid"],
                "eligible_branches": ["CSE", "IT", "ECE"],
                "minimum_cgpa": 7.5,
                "backlogs_allowed": 0,
                "graduation_years": [deadline.year, deadline.year + 1],
                "deadline": deadline,
                "deadline_text": deadline.strftime("%d %B %Y, 6:00 PM IST"),
                "deadline_ambiguous": False,
                "application_url": "https://example.com/apply/northstar-graduate",
                "required_documents": ["Resume", "Latest marksheet"],
                "confidence": 0.96,
                "source_quotes": {
                    "minimum_cgpa": "Minimum CGPA: 7.5",
                    "deadline": f"Applications close {deadline:%d %B} at 6:00 PM IST",
                },
                "missing_fields": [],
            },
        )
        return normalize_deadline(extraction, timezone)
