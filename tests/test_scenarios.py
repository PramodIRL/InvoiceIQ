"""Whole-pipeline scenarios on the real demo PDFs, read from the extraction cache."""
from backend import repository
from backend.pipeline import runner
from tests.conftest import demo_pdf

DEMO_ORDER = ["01_normal", "08_scanned", "04b_rounding", "04_freight_extra", "05a_split",
              "05b_split", "05c_split", "02_duplicate_resend", "06_unknown_vendor",
              "07_no_po", "10_bad_math", "03_missing_fields"]

EXPECTED_DECISIONS = {
    "01_normal": "APPROVED", "08_scanned": "APPROVED", "04b_rounding": "APPROVED",
    "04_freight_extra": "NEEDS_REVIEW", "05a_split": "APPROVED", "05b_split": "APPROVED",
    "05c_split": "REJECTED", "02_duplicate_resend": "REJECTED", "06_unknown_vendor": "BLOCKED",
    "07_no_po": "NEEDS_REVIEW", "10_bad_math": "NEEDS_REVIEW", "03_missing_fields": "NEEDS_REVIEW",
}


def run(name):
    """Process one demo invoice and return get_run_full()."""
    return runner.process_file(demo_pdf(name))


def balance(conn, po_number):
    return next(b for b in repository.po_balances(conn) if b["po_number"] == po_number)


def test_split_invoices_use_up_the_po_then_reject_the_extra(conn):
    assert run("05a_split")["run"]["decision"] == "APPROVED"
    assert repository.po_remaining(conn, "PO-1002") == 80000

    assert run("05b_split")["run"]["decision"] == "APPROVED"
    assert repository.po_remaining(conn, "PO-1002") == 0

    third = run("05c_split")
    assert third["run"]["decision"] == "REJECTED"
    assert third["run"]["headline"].startswith("PO-1002 already fully billed")
    assert balance(conn, "PO-1002")["approved"] == 200000   # the rejected invoice did not count


def test_disguised_duplicate_points_to_the_original_run(conn):
    original = run("01_normal")["run"]
    assert original["decision"] == "APPROVED"

    resend = run("02_duplicate_resend")
    assert resend["run"]["decision"] == "REJECTED"
    duplicate = next(f for f in resend["findings"] if f["code"] == "DUPLICATE_INVOICE")
    assert duplicate["details"]["original_run"] == original["run_id"]


def test_full_demo_matches_the_expected_dashboard(conn):
    for name in DEMO_ORDER:
        decision = run(name)["run"]["decision"]
        assert decision == EXPECTED_DECISIONS[name], f"{name}: got {decision}"

    summary = repository.dashboard_summary(conn)
    assert (summary["processed"], summary["approved"], summary["needs_review"],
            summary["rejected"], summary["blocked"]) == (12, 5, 4, 2, 1)
    assert summary["approved_value"] == 291991

    assert balance(conn, "PO-1004")["pending_review"] == 61800
    assert balance(conn, "PO-1006")["pending_review"] == 18500
    assert balance(conn, "PO-1003")["approved"] == 25450   # +₹450 within tolerance
    assert balance(conn, "PO-1005")["remaining"] == 20000


def test_same_invoice_processed_in_parallel_is_approved_only_once(conn):
    # Two uploads of the same invoice at the same moment must not both be approved
    # (the pipeline lock makes the second one see the first one's decision).
    import threading
    data = demo_pdf("05a_split").read_bytes()
    run_ids = [runner.create_run_from_bytes("05a_split.pdf", data) for _ in range(2)]
    threads = [threading.Thread(target=runner.run_pipeline, args=(r,)) for r in run_ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    decisions = sorted(repository.get_run(conn, r)["decision"] for r in run_ids)
    assert decisions == ["APPROVED", "REJECTED"]
    assert balance(conn, "PO-1002")["approved"] == 120000
