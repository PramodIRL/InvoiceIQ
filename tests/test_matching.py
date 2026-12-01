"""Pure helper functions: no database, no AI."""
from backend.pipeline.matching import format_inr, normalise_invoice_no, within_tolerance


def test_normalise_invoice_no_treats_reformatted_numbers_as_equal():
    assert normalise_invoice_no("SOS/24-25/0412") == normalise_invoice_no("SOS-24-25-412")
    assert normalise_invoice_no("INV-0041") == normalise_invoice_no("INV 41")


def test_normalise_invoice_no_handles_missing():
    assert normalise_invoice_no(None) is None
    assert normalise_invoice_no("") is None


def test_within_tolerance():
    assert within_tolerance(25450, 25000) is True     # +450 (1.8%): inside 2% and ₹5,000
    assert within_tolerance(61800, 60000) is False    # +1,800 (3.0%): over 2%
    assert within_tolerance(506000, 500000) is False  # +6,000 (1.2%): over ₹5,000
    assert within_tolerance(40000, 80000) is True     # under the allowed amount


def test_format_inr_uses_indian_grouping():
    assert format_inr(291991) == "₹2,91,991"
    assert format_inr(200000) == "₹2,00,000"
    assert format_inr(450) == "₹450"
