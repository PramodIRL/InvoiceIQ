"""decide(): the worst severity wins, and the headline is chosen predictably."""
from backend.pipeline.context import Finding
from backend.pipeline.decision import NEXT_STEPS, decide


def f(step_no, code, severity, message=None):
    return Finding(step_no, code, severity, message or code)


def test_block_beats_reject_and_review():
    findings = [f(4, "MISSING_REQUIRED_FIELD", "review"), f(7, "DUPLICATE_INVOICE", "reject"),
                f(6, "UNKNOWN_VENDOR", "block")]
    assert decide(findings).decision == "BLOCKED"


def test_reject_beats_review():
    findings = [f(4, "MISSING_REQUIRED_FIELD", "review"), f(8, "PO_CLOSED", "reject")]
    assert decide(findings).decision == "REJECTED"


def test_review_only():
    findings = [f(1, "NO_DUPLICATE_FILE", "info"), f(9, "UNMATCHED_LINE", "review")]
    outcome = decide(findings)
    assert outcome.decision == "NEEDS_REVIEW"
    assert outcome.headline_code == "UNMATCHED_LINE"
    assert outcome.next_step == NEXT_STEPS["UNMATCHED_LINE"]


def test_info_only_is_approved_with_latest_step_as_headline():
    findings = [f(5, "MATH_OK", "info"), f(8, "PO_MATCHED", "info"), f(9, "MATCHES_PO", "info", "Matches PO-1001")]
    outcome = decide(findings)
    assert outcome.decision == "APPROVED"
    assert outcome.headline == "Matches PO-1001"


def test_headline_tie_goes_to_the_earliest_step():
    # Two findings with the same (worst) severity: the earlier step is the headline.
    findings = [f(8, "PO_CLOSED", "reject"), f(7, "DUPLICATE_INVOICE", "reject"), f(4, "INVALID_DATE", "review")]
    outcome = decide(findings)
    assert outcome.decision == "REJECTED"
    assert outcome.headline_code == "DUPLICATE_INVOICE"


def test_summary_lists_the_info_checks():
    findings = [f(5, "MATH_OK", "info"), f(9, "UNMATCHED_LINE", "review")]
    assert decide(findings).summary == "Also checked: math correct"
