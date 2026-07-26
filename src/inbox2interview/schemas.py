from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, HttpUrl, field_validator


class NoticeExtraction(BaseModel):
    """Grounded, model-produced facts from one placement notice."""

    company: str = Field(min_length=1, max_length=200)
    role: str = Field(min_length=1, max_length=250)
    locations: list[str] = Field(default_factory=list, max_length=20)
    eligible_branches: list[str] = Field(default_factory=list, max_length=30)
    minimum_cgpa: float | None = Field(default=None, ge=0, le=10)
    backlogs_allowed: int | None = Field(default=None, ge=0, le=100)
    graduation_years: list[int] = Field(default_factory=list, max_length=10)
    deadline: datetime | None = None
    deadline_text: str | None = Field(default=None, max_length=300)
    deadline_ambiguous: bool = False
    application_url: HttpUrl | None = None
    required_documents: list[str] = Field(default_factory=list, max_length=30)
    confidence: float = Field(ge=0, le=1)
    source_quotes: dict[str, str] = Field(default_factory=dict)
    missing_fields: list[str] = Field(default_factory=list)

    @field_validator(
        "locations",
        "eligible_branches",
        "required_documents",
        "missing_fields",
        mode="after",
    )
    @classmethod
    def strip_list_values(cls, values: list[str]) -> list[str]:
        return [value.strip() for value in values if value.strip()]

    @field_validator("source_quotes", mode="after")
    @classmethod
    def bound_quotes(cls, values: dict[str, str]) -> dict[str, str]:
        return {
            str(key)[:80]: str(value).strip()[:500]
            for key, value in values.items()
            if str(value).strip()
        }


class EligibilityStatus(StrEnum):
    MATCHES_KNOWN_RULES = "matches_known_rules"
    INELIGIBLE = "ineligible"
    NEEDS_PROFILE = "needs_profile"
    NEEDS_REVIEW = "needs_review"


class EligibilityDecision(BaseModel):
    status: EligibilityStatus
    reasons: list[str] = Field(default_factory=list)
    missing_profile_fields: list[str] = Field(default_factory=list)


class StudentProfile(BaseModel):
    branch: str | None = Field(default=None, max_length=100)
    cgpa: float | None = Field(default=None, ge=0, le=10)
    graduation_year: int | None = Field(default=None, ge=2000, le=2200)
    active_backlogs: int | None = Field(default=None, ge=0, le=100)


class DeliveryResult(BaseModel):
    delivered: bool
    detail: str | None = None
