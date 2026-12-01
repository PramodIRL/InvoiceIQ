"""Field and math checks on hand-built invoices: no PDFs, no AI, no database."""
from datetime import date

from backend.models import ExtractedInvoice
from backend.pipeline import steps
from backend.pipeline.context import RunContext

TODAY = date(2026, 11, 30)


def make_invoice(lines=None, **fields):
    """A clean invoice; pass field=(value, confidence) to change one."""
    values = {
        "vendor_name": ("TechNova Solutions", 0.95), "vendor_gstin": ("29AAFCT7781Q1Z2", 0.95),
        "invoice_number": ("TN/1204", 0.95), "invoice_date": ("2026-11-28", 0.95),
        "po_number": (None, 0.0), "subtotal": (45000, 0.95), "tax_total": (8100, 0.95),
        "total": (53100, 0.95),
    }
    values.update(fields)
    data = {name: {"value": v, "confidence": c, "evidence": None} for name, (v, c) in values.items()}
    data["line_items"] = lines if lines is not None else [
        {"description": "Laptop stand", "qty": 30, "unit_price": 1000, "amount": 30000},
        {"description": "Wireless keyboard", "qty": 15, "unit_price": 1000, "amount": 15000},
    ]
    data["currency"] = "INR"
    return ExtractedInvoice.model_validate(data)


def make_ctx(invoice):
    return RunContext(run_id=0, file_path="", file_hash="", invoice=invoice, today=TODAY)


def codes(ctx):
    return [finding.code for finding in ctx.findings]


def test_clean_invoice_passes_field_and_math_checks():
    ctx = make_ctx(make_invoice())
    assert steps.check_fields(ctx, None)[0] == "passed"
    assert steps.check_math(ctx, None)[0] == "passed"
    assert codes(ctx) == ["MATH_OK"]


def test_math_gap_is_a_line_total_mismatch_but_tax_is_fine():
    # Lines add up to 45,000 but the printed subtotal is 47,000 (10_bad_math).
    ctx = make_ctx(make_invoice(subtotal=(47000, 0.95), tax_total=(8460, 0.95), total=(55460, 0.95)))
    status, message = steps.check_math(ctx, None)
    assert status == "warning"
    assert "LINE_TOTAL_MISMATCH" in codes(ctx)
    assert "TAX_MATH_MISMATCH" not in codes(ctx)
    assert "₹45,000" in message and "₹47,000" in message and "₹2,000 gap" in message


def test_missing_number_and_date():
    ctx = make_ctx(make_invoice(invoice_number=(None, 0.0), invoice_date=(None, 0.0)))
    steps.check_fields(ctx, None)
    finding = next(f for f in ctx.findings if f.code == "MISSING_REQUIRED_FIELD")
    assert finding.severity == "review"
    assert finding.details["fields"] == ["invoice number", "invoice date"]


def test_low_confidence_field():
    ctx = make_ctx(make_invoice(total=(53100, 0.62)))
    steps.check_fields(ctx, None)
    finding = next(f for f in ctx.findings if f.code == "LOW_CONFIDENCE_FIELD")
    assert finding.details["fields"] == {"total": 0.62}


def test_future_date():
    ctx = make_ctx(make_invoice(invoice_date=("2026-12-15", 0.95)))
    steps.check_fields(ctx, None)
    assert "INVALID_DATE" in codes(ctx)


def test_date_older_than_180_days():
    ctx = make_ctx(make_invoice(invoice_date=("2026-05-01", 0.95)))
    steps.check_fields(ctx, None)
    assert "INVALID_DATE" in codes(ctx)


def test_flexible_tax_inclusive_and_currency_answers_are_accepted():
    # Different AI providers answer these two fields in different shapes.
    for raw, expected in [({"value": False, "confidence": 0.9}, False), ("no", False), ("true", True),
                          (None, False), ("unknown", False), (1, True)]:
        inv = ExtractedInvoice.model_validate({"tax_inclusive": raw, "currency": {"value": "INR"}})
        assert inv.tax_inclusive is expected and inv.currency == "INR"
