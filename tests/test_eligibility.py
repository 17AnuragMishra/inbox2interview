from inbox2interview.eligibility import evaluate_eligibility, normalize_branch
from inbox2interview.schemas import (
    EligibilityStatus,
    NoticeExtraction,
    StudentProfile,
)


def notice(**overrides: object) -> NoticeExtraction:
    values: dict[str, object] = {
        "company": "Acme",
        "role": "Engineer",
        "eligible_branches": ["CSE", "IT"],
        "minimum_cgpa": 7.5,
        "backlogs_allowed": 0,
        "graduation_years": [2027],
        "confidence": 0.95,
    }
    values.update(overrides)
    return NoticeExtraction.model_validate(values)


def test_branch_aliases_are_deterministic() -> None:
    assert normalize_branch("Computer Science and Engineering") == "cse"
    assert normalize_branch("C.S.E.") == "cse"


def test_profile_matching_every_boundary_is_eligible() -> None:
    decision = evaluate_eligibility(
        StudentProfile(
            branch="Computer Science",
            cgpa=7.5,
            graduation_year=2027,
            active_backlogs=0,
        ),
        notice(),
    )
    assert decision.status == EligibilityStatus.MATCHES_KNOWN_RULES
    assert len(decision.reasons) == 4


def test_one_failed_rule_is_ineligible() -> None:
    decision = evaluate_eligibility(
        StudentProfile(
            branch="CSE",
            cgpa=7.49,
            graduation_year=2027,
            active_backlogs=0,
        ),
        notice(),
    )
    assert decision.status == EligibilityStatus.INELIGIBLE
    assert "below" in decision.reasons[0]


def test_missing_profile_never_becomes_an_eligibility_guess() -> None:
    decision = evaluate_eligibility(StudentProfile(branch="CSE"), notice())
    assert decision.status == EligibilityStatus.NEEDS_PROFILE
    assert decision.missing_profile_fields == ["active_backlogs", "cgpa", "graduation_year"]


def test_notice_without_explicit_rules_requires_manual_review() -> None:
    decision = evaluate_eligibility(
        StudentProfile(branch="CSE", cgpa=9, graduation_year=2027, active_backlogs=0),
        notice(
            eligible_branches=[],
            minimum_cgpa=None,
            backlogs_allowed=None,
            graduation_years=[],
        ),
    )
    assert decision.status == EligibilityStatus.NEEDS_REVIEW
    assert "does not state eligibility rules" in decision.reasons[0]
