from __future__ import annotations

import re

from inbox2interview.schemas import (
    EligibilityDecision,
    EligibilityStatus,
    NoticeExtraction,
    StudentProfile,
)

_BRANCH_ALIASES = {
    "computer science": "cse",
    "computer science and engineering": "cse",
    "computer engineering": "cse",
    "information technology": "it",
    "electronics and communication": "ece",
    "electronics and communication engineering": "ece",
    "electronics engineering": "ee",
    "electrical engineering": "ee",
    "mechanical engineering": "me",
    "civil engineering": "ce",
    "artificial intelligence": "ai",
    "artificial intelligence and data science": "aids",
    "data science": "ds",
}


def normalize_branch(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
    return _BRANCH_ALIASES.get(normalized, normalized.replace(" ", ""))


def evaluate_eligibility(
    profile: StudentProfile,
    notice: NoticeExtraction,
) -> EligibilityDecision:
    """Compare model-extracted facts with a profile using deterministic rules only."""
    failures: list[str] = []
    passes: list[str] = []
    missing: list[str] = []

    if notice.eligible_branches:
        if not profile.branch:
            missing.append("branch")
        else:
            allowed = {normalize_branch(value) for value in notice.eligible_branches}
            branch = normalize_branch(profile.branch)
            if branch in allowed or "all" in allowed or "any" in allowed:
                passes.append(f"Branch {profile.branch} matches the notice")
            else:
                failures.append(f"Branch {profile.branch} is not in the listed eligible branches")

    if notice.minimum_cgpa is not None:
        if profile.cgpa is None:
            missing.append("cgpa")
        elif profile.cgpa >= notice.minimum_cgpa:
            passes.append(f"CGPA {profile.cgpa:g} meets the {notice.minimum_cgpa:g} minimum")
        else:
            failures.append(f"CGPA {profile.cgpa:g} is below the {notice.minimum_cgpa:g} minimum")

    if notice.backlogs_allowed is not None:
        if profile.active_backlogs is None:
            missing.append("active_backlogs")
        elif profile.active_backlogs <= notice.backlogs_allowed:
            passes.append(
                f"{profile.active_backlogs} active backlog(s) meets the "
                f"maximum of {notice.backlogs_allowed}"
            )
        else:
            failures.append(
                f"{profile.active_backlogs} active backlog(s) exceeds the "
                f"maximum of {notice.backlogs_allowed}"
            )

    if notice.graduation_years:
        if profile.graduation_year is None:
            missing.append("graduation_year")
        elif profile.graduation_year in notice.graduation_years:
            passes.append(f"Graduation year {profile.graduation_year} matches the notice")
        else:
            failures.append(
                f"Graduation year {profile.graduation_year} is not listed as eligible"
            )

    has_explicit_rules = bool(
        notice.eligible_branches
        or notice.minimum_cgpa is not None
        or notice.backlogs_allowed is not None
        or notice.graduation_years
    )

    if failures:
        status = EligibilityStatus.INELIGIBLE
        reasons = failures + passes
    elif missing:
        status = EligibilityStatus.NEEDS_PROFILE
        reasons = passes
    elif not has_explicit_rules:
        status = EligibilityStatus.NEEDS_REVIEW
        reasons = ["The notice does not state eligibility rules; review it manually"]
    else:
        status = EligibilityStatus.MATCHES_KNOWN_RULES
        reasons = passes
    return EligibilityDecision(
        status=status,
        reasons=reasons,
        missing_profile_fields=sorted(set(missing)),
    )
