"""Run the 9 steps for one invoice and save the result.

create_run_from_bytes()  → saves the upload, creates the run row, returns run_id
run_pipeline(run_id)     → runs the steps (live progress in run_steps), then decides and saves
process_file(path)       → both of the above, synchronously (scripts and tests)
"""
import hashlib
import os
import threading
import time
import traceback
from pathlib import Path

from backend import config, db, repository
from backend.pipeline import matching, steps
from backend.pipeline.context import RunContext
from backend.pipeline.decision import decide

# (name, function, needs): the 9 checks, in order. A step runs only if its needs are met.
STEPS = [
    ("Duplicate file check", steps.check_duplicate_file, ()),
    ("Read PDF", steps.read_document, ()),
    ("AI extraction", steps.extract_fields, ("document",)),
    ("Field checks", steps.check_fields, ("invoice",)),
    ("Math checks", steps.check_math, ("invoice",)),
    ("Vendor", steps.check_vendor, ("invoice",)),
    ("Duplicate invoice", steps.check_duplicate_invoice, ("invoice", "vendor")),
    ("PO match", steps.match_po, ("invoice", "vendor")),
    ("PO reconciliation", steps.reconcile_po, ("invoice", "po_open")),
]

# Only one invoice is checked and saved at a time. Without this, two invoices for the
# same PO (or the same invoice uploaded twice) processed in parallel could both read the
# same "remaining balance" / "no duplicate yet" and both be approved. One backend process
# runs all pipelines, so a simple lock is enough; a second upload just waits its turn.
PIPELINE_LOCK = threading.Lock()

# Why a step was skipped, in plain words.
SKIP_REASONS = {
    "document": "the PDF could not be read",
    "invoice": "no invoice data was extracted",
    "vendor": "the vendor is not verified",
    "po": "no PO was found",
    "po_open": "no PO with an open balance",
}


def create_run_from_bytes(filename, data):
    """Save the uploaded bytes and create a run. Returns run_id.

    The file is saved as data/uploads/<run_id>_<hash12>.pdf. The user's
    filename is only stored in the database, never used as a path.
    """
    file_hash = hashlib.sha256(data).hexdigest()
    config.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    conn = db.connect()
    try:
        with conn:   # one transaction: run row + file path, or nothing
            run_id = repository.create_run(conn, filename, file_hash)
            path = config.UPLOADS_DIR / f"{run_id}_{file_hash[:12]}.pdf"
            path.write_bytes(data)
            repository.set_run_file_path(conn, run_id, str(path))
        return run_id
    finally:
        conn.close()


def run_pipeline(run_id):
    """Run every step, decide, save. Never raises: errors mark the run 'error'."""
    with PIPELINE_LOCK:
        _run_pipeline(run_id)


def _run_pipeline(run_id):
    """The pipeline itself. Always called while holding PIPELINE_LOCK."""
    conn = db.connect()
    current_step = None
    try:
        run = repository.get_run(conn, run_id)
        ctx = RunContext(run_id=run_id, file_path=run["file_path"], file_hash=run["file_hash"])

        for step_no, (name, _, _) in enumerate(STEPS, start=1):
            repository.record_step(conn, run_id, step_no, name, "pending")

        for step_no, (name, fn, needs) in enumerate(STEPS, start=1):
            current_step = (step_no, name)
            missing = ctx.missing(*needs)
            if missing:
                reason = "; ".join(SKIP_REASONS[m] for m in missing)
                repository.record_step(conn, run_id, step_no, name, "skipped", f"Skipped: {reason}")
                continue

            repository.record_step(conn, run_id, step_no, name, "running")
            started = time.perf_counter()
            status, message = fn(ctx, conn)
            duration_ms = int((time.perf_counter() - started) * 1000)
            details = [{"code": f.code, "severity": f.severity, **f.details} for f in ctx.findings_for(step_no)]
            repository.record_step(conn, run_id, step_no, name, status, message, details, duration_ms)

            delay = _step_delay()
            if delay > 0 and step_no < len(STEPS):
                time.sleep(delay)

        current_step = None
        outcome = decide(ctx.findings)
        repository.save_result(conn, run_id, _header(ctx), outcome, ctx.findings, _lines(ctx))

    except Exception as e:
        conn.rollback()
        traceback.print_exc()   # full detail in the console; a short message in the database
        short = f"{type(e).__name__}: {e}"[:300]
        try:
            if current_step:
                repository.record_step(conn, run_id, current_step[0], current_step[1], "failed",
                                       f"Error: {short}")
            repository.mark_error(conn, run_id, short)
        except Exception:
            traceback.print_exc()
    finally:
        conn.close()


def process_file(path):
    """Create a run from a file on disk, run it, and return get_run_full()."""
    path = Path(path)
    run_id = create_run_from_bytes(path.name, path.read_bytes())
    run_pipeline(run_id)
    conn = db.connect()
    try:
        return repository.get_run_full(conn, run_id)
    finally:
        conn.close()


def _step_delay():
    """STEP_DELAY_SECONDS, read now (not at import) so scripts can change it."""
    try:
        return float(os.getenv("STEP_DELAY_SECONDS") or 0)
    except ValueError:
        return 0.0


def _header(ctx):
    """The run's header columns, from what the steps found."""
    inv = ctx.invoice

    def value(field):
        return getattr(inv, field).value if inv else None

    return {
        "source_type": ctx.source_type,
        "vendor_name": value("vendor_name"),
        "vendor_id": ctx.vendor["vendor_id"] if ctx.vendor else None,
        "po_number": ctx.po["po_number"] if ctx.po else None,
        "po_source": ctx.po_source if ctx.po else None,
        "invoice_number": value("invoice_number"),
        "invoice_number_norm": matching.normalise_invoice_no(value("invoice_number")),
        "invoice_date": value("invoice_date"),
        "subtotal": _money(value("subtotal")),
        "tax_total": _money(value("tax_total")),
        "total": _money(value("total")),
        "extracted_json": inv.model_dump_json() if inv else None,
    }


def _lines(ctx):
    """Invoice lines with the PO line each one matched (if step 9 ran)."""
    if not ctx.invoice:
        return []
    matched = {m["line_index"]: m["po_line"] for m in ctx.line_matches}
    rows = []
    for i, line in enumerate(ctx.invoice.line_items):
        po_line = matched.get(i)
        rows.append({
            "line_no": i + 1, "description": line.description, "qty": line.qty,
            "unit_price": _money(line.unit_price), "amount": _money(line.amount),
            "matched_po_line_id": po_line["po_line_id"] if po_line else None,
        })
    return rows


def _money(x):
    return round(x, 2) if x is not None else None
