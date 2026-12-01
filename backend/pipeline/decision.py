"""Turn findings into ONE decision. Rules decide, not the AI.

Worst severity wins:  block > reject > review > info
  block → BLOCKED · reject → REJECTED · review → NEEDS_REVIEW · only info → APPROVED
"""
from dataclasses import dataclass

RANK = {"info": 0, "review": 1, "reject": 2, "block": 3}
DECISION_BY_RANK = {0: "APPROVED", 1: "NEEDS_REVIEW", 2: "REJECTED", 3: "BLOCKED"}

# What a person should do next, keyed by the headline finding's code.
NEXT_STEPS = {
    # review
    "UNREADABLE_DOCUMENT": "Open the file. If it is damaged, ask the vendor to resend it as a PDF.",
    "EXTRACTION_FAILED": "Re-run the invoice in a minute, or enter the fields by hand.",
    "MISSING_REQUIRED_FIELD": "Ask the vendor for a corrected invoice with the missing details.",
    "LOW_CONFIDENCE_FIELD": "Compare the low-confidence fields with the original PDF before approving.",
    "INVALID_DATE": "Check the invoice date with the vendor; very old or future-dated invoices need sign-off.",
    "LINE_TOTAL_MISMATCH": "Ask the vendor for a corrected invoice; the line items and totals do not agree.",
    "TAX_MATH_MISMATCH": "Check the tax calculation with the vendor before paying.",
    "VENDOR_GSTIN_MISMATCH": "Confirm the vendor's GSTIN with procurement; a changed GSTIN can be a fraud signal.",
    "POSSIBLE_DUPLICATE": "Compare with the earlier invoice; approve only if it is genuinely a separate bill.",
    "PO_NOT_FOUND": "Check the PO number with procurement, or ask the vendor for the correct PO.",
    "PO_VENDOR_MISMATCH": "Check with procurement: the PO on the invoice belongs to another vendor.",
    "PO_INFERRED": "Confirm the suggested PO with procurement, then approve.",
    "PO_NOT_DETERMINABLE": "Ask the vendor or procurement which PO this invoice belongs to.",
    "QTY_EXCEEDS_PO": "Check goods received with the warehouse; the quantity is more than is left on the PO.",
    "PRICE_VARIANCE": "Check the agreed price with procurement, or ask the vendor for a revised invoice.",
    "UNMATCHED_LINE": "Confirm with procurement whether freight was agreed, then approve, "
                      "or ask the vendor for a revised invoice.",
    "EXCEEDS_PO_BALANCE": "Ask procurement to extend the PO, or ask the vendor for a revised invoice.",
    "OVER_AUTO_APPROVE_LIMIT": "Get a finance manager's approval for this large invoice.",
    # reject
    "DUPLICATE_INVOICE": "Do not pay. Tell the vendor this invoice was already received.",
    "PO_CLOSED": "Do not pay against this PO. Ask procurement whether a new PO is needed.",
    # block
    "UNKNOWN_VENDOR": "Route to vendor onboarding. Do not pay.",
    "VENDOR_BLOCKED": "Do not pay. Escalate to procurement: this vendor is blocked.",
    # approved
    "APPROVED": "Ready for payment. No action needed.",
}

# Short labels for the "Also checked: …" line (info findings only).
SUMMARY_LABELS = {
    "NO_DUPLICATE_FILE": "new file",
    "MATH_OK": "math correct",
    "VENDOR_VERIFIED": "vendor verified by {method}",
    "NO_DUPLICATE": "no duplicate",
    "PO_MATCHED": "{po_number} open",
    "WITHIN_TOLERANCE": "within tolerance",
    "MATCHES_PO": "matches {po_number}",
    "PARTIAL_BILLING": "partial billing",
    "PO_NOW_FULLY_BILLED": "{po_number} now fully billed",
}


@dataclass
class Outcome:
    decision: str
    headline_code: str | None
    headline: str
    summary: str
    next_step: str


def decide(findings):
    """Return the Outcome for a list of Finding objects."""
    worst = max((RANK[f.severity] for f in findings), default=0)
    decision = DECISION_BY_RANK[worst]

    if decision == "APPROVED":
        # The latest-step info finding (e.g. "Matches PO-1001") is the headline.
        infos = [f for f in findings if f.severity == "info" and f.code != "CHECK_SKIPPED"]
        headline_finding = max(infos, key=lambda f: f.step_no, default=None)
        next_step = NEXT_STEPS["APPROVED"]
    else:
        # The most severe finding; ties go to the earliest step.
        headline_finding = min(
            (f for f in findings if RANK[f.severity] == worst), key=lambda f: f.step_no
        )
        next_step = NEXT_STEPS.get(headline_finding.code, "Review the findings below.")

    return Outcome(
        decision=decision,
        headline_code=headline_finding.code if headline_finding else None,
        headline=headline_finding.message if headline_finding else "All checks passed",
        summary=_summary(findings, headline_finding),
        next_step=next_step,
    )


def _summary(findings, headline_finding):
    """"Also checked: vendor verified by GSTIN · no duplicate · math correct · PO-1004 open"."""
    labels = []
    for f in findings:
        if f.severity != "info" or f is headline_finding or f.code not in SUMMARY_LABELS:
            continue
        try:
            label = SUMMARY_LABELS[f.code].format(**f.details)
        except KeyError:   # a detail is missing: a summary line must never crash the run
            label = f.code.replace("_", " ").lower()
        if label not in labels:
            labels.append(label)
    return "Also checked: " + " · ".join(labels) if labels else ""
