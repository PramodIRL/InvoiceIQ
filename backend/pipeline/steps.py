"""The 9 pipeline steps (CLAUDE.md section 8).

Each step is fn(ctx, conn) -> (status, message):
  passed  = nothing wrong (only info findings)
  warning = added a "review" finding
  failed  = added a "reject"/"block" finding, or the step could not do its job
Steps only RECORD findings. decision.py turns findings into a decision.
"""
from datetime import date

from backend import config, repository
from backend.pipeline import extractor, matching, reader
from backend.pipeline.matching import format_inr, format_pct

HEADER_FIELDS = ("vendor_name", "vendor_gstin", "invoice_number", "invoice_date",
                 "po_number", "subtotal", "tax_total", "total")
FIELD_LABELS = {f: f.replace("_", " ") for f in HEADER_FIELDS}
FIELD_LABELS["vendor_gstin"] = "vendor GSTIN"


def _status(ctx, step_no):
    """passed / warning / failed from the worst finding this step added."""
    severities = {f.severity for f in ctx.findings_for(step_no)}
    if severities & {"reject", "block"}:
        return "failed"
    if "review" in severities:
        return "warning"
    return "passed"


def _value(ctx, field):
    return getattr(ctx.invoice, field).value


# ------------------------------------------------------------------ 1
def check_duplicate_file(ctx, conn):
    """Has this exact file (same SHA-256) already been approved or sent to review?"""
    earlier = repository.find_file_duplicates(conn, ctx.file_hash, exclude_run_id=ctx.run_id)
    if earlier:
        first = earlier[0]
        ctx.add(1, "DUPLICATE_INVOICE", "reject",
                f"Exact same file as run #{first['run_id']} ({first['file_name']}, {first['decision']})",
                original_run=first["run_id"], match="file_hash")
        return "failed", ctx.findings_for(1)[-1].message
    ctx.add(1, "NO_DUPLICATE_FILE", "info", "This file has not been processed before")
    return "passed", "New file (no earlier run with the same file hash)"


# ------------------------------------------------------------------ 2
def read_document(ctx, conn):
    """Text PDF or scan? Fill ctx.text or ctx.images."""
    try:
        doc = reader.read_pdf(ctx.file_path)
    except reader.UnreadableDocument as e:
        ctx.add(2, "UNREADABLE_DOCUMENT", "review", f"Could not read the PDF: {e}")
        return "failed", f"Could not read the PDF: {e}"

    ctx.source_type, ctx.text, ctx.images = doc["source_type"], doc["text"], doc["images"]
    pages = f"{doc['pages']} page" + ("s" if doc["pages"] != 1 else "")
    if doc["source_type"] == "scanned":
        return "passed", f"Scanned PDF · {pages} · read via image"
    return "passed", f"Text PDF · {pages} · {doc['chars']:,} characters"


# ------------------------------------------------------------------ 3
def extract_fields(ctx, conn):
    """Ask the AI to READ the fields (cached after the first time)."""
    doc = {"source_type": ctx.source_type, "text": ctx.text, "images": ctx.images}
    try:
        ctx.invoice = extractor.extract(doc, ctx.file_hash)
    except extractor.ExtractionFailed as e:
        ctx.add(3, "EXTRACTION_FAILED", "review", f"AI extraction failed: {e}")
        return "failed", f"AI extraction failed: {e}"

    inv = ctx.invoice
    present = [getattr(inv, f) for f in HEADER_FIELDS if getattr(inv, f).value is not None]
    line_values = sum(v is not None for line in inv.line_items
                      for v in (line.description, line.qty, line.unit_price, line.amount))
    avg = sum(f.confidence for f in present) / len(present) if present else 0
    return "passed", f"{len(present) + line_values} fields read · average confidence {avg:.0%}"


# ------------------------------------------------------------------ 4
def check_fields(ctx, conn):
    """Required fields present, confident enough, and a sensible date."""
    inv = ctx.invoice

    missing = []
    if _value(ctx, "vendor_name") is None and _value(ctx, "vendor_gstin") is None:
        missing.append("vendor name or GSTIN")
    for field in ("invoice_number", "invoice_date", "total"):
        if _value(ctx, field) is None:
            missing.append(FIELD_LABELS[field])
    if missing:
        ctx.add(4, "MISSING_REQUIRED_FIELD", "review", "Missing " + ", ".join(missing), fields=missing)

    low = [(f, getattr(inv, f).confidence) for f in HEADER_FIELDS
           if getattr(inv, f).value is not None and getattr(inv, f).confidence < config.MIN_CONFIDENCE]
    if low:
        listed = ", ".join(f"{FIELD_LABELS[f]} ({c:.0%})" for f, c in low)
        ctx.add(4, "LOW_CONFIDENCE_FIELD", "review",
                f"Low reading confidence (below {config.MIN_CONFIDENCE:.0%}): {listed}",
                fields={f: c for f, c in low})

    raw_date = _value(ctx, "invoice_date")
    if raw_date:
        invoice_date = date.fromisoformat(raw_date)
        age = (ctx.today - invoice_date).days
        if invoice_date > ctx.today:
            ctx.add(4, "INVALID_DATE", "review",
                    f"Invoice date {raw_date} is in the future (today is {ctx.today.isoformat()})",
                    invoice_date=raw_date)
        elif age > config.MAX_INVOICE_AGE_DAYS:
            ctx.add(4, "INVALID_DATE", "review",
                    f"Invoice date {raw_date} is {age} days old (limit {config.MAX_INVOICE_AGE_DAYS})",
                    invoice_date=raw_date, age_days=age)

    problems = ctx.findings_for(4)
    if problems:
        return "warning", " · ".join(f.message for f in problems)
    present = sum(getattr(inv, f).value is not None for f in HEADER_FIELDS)
    return "passed", f"All required fields present · {present} of {len(HEADER_FIELDS)} header fields read"


# ------------------------------------------------------------------ 5
def check_math(ctx, conn):
    """Do the printed numbers add up? (±₹1)"""
    inv = ctx.invoice
    tol = config.MATH_TOLERANCE
    subtotal, tax, total = _value(ctx, "subtotal"), _value(ctx, "tax_total"), _value(ctx, "total")
    skipped = []

    # a) each line: qty × unit price = amount
    for i, line in enumerate(inv.line_items, start=1):
        if None in (line.qty, line.unit_price, line.amount):
            continue
        expected = line.qty * line.unit_price
        if abs(expected - line.amount) > tol:
            ctx.add(5, "LINE_TOTAL_MISMATCH", "review",
                    f"Line {i} ({line.description}): {line.qty:g} × {format_inr(line.unit_price)} = "
                    f"{format_inr(expected)} but the line says {format_inr(line.amount)}",
                    line_no=i, expected=expected, printed=line.amount)

    # b) lines add up to the subtotal (or to the total, if prices include tax)
    amounts = [line.amount for line in inv.line_items]
    lines_sum = sum(amounts) if amounts and None not in amounts else None
    target_name, target = ("total", total) if inv.tax_inclusive else ("subtotal", subtotal)
    if lines_sum is None or target is None:
        skipped.append(f"line items vs {target_name}")
    elif abs(lines_sum - target) > tol:
        gap = target - lines_sum
        ctx.add(5, "LINE_TOTAL_MISMATCH", "review",
                f"Line items add up to {format_inr(lines_sum)} but {target_name} says "
                f"{format_inr(target)} ({format_inr(abs(gap))} gap)",
                lines_sum=lines_sum, printed=target, gap=gap)

    # c) subtotal + tax = total (only when prices exclude tax)
    if not inv.tax_inclusive:
        if None in (subtotal, tax, total):
            skipped.append("subtotal + tax vs total")
        elif abs(subtotal + tax - total) > tol:
            gap = total - (subtotal + tax)
            ctx.add(5, "TAX_MATH_MISMATCH", "review",
                    f"Subtotal {format_inr(subtotal)} + tax {format_inr(tax)} = "
                    f"{format_inr(subtotal + tax)} but total says {format_inr(total)} "
                    f"({format_inr(abs(gap))} gap)",
                    subtotal=subtotal, tax_total=tax, total=total, gap=gap)

    if skipped:
        ctx.add(5, "CHECK_SKIPPED", "info", "Math check skipped (values missing): " + ", ".join(skipped),
                check="math", skipped=skipped)

    problems = [f for f in ctx.findings_for(5) if f.severity == "review"]
    if problems:
        return "warning", " · ".join(f.message for f in problems)
    if skipped:
        return "passed", "Some math checks skipped: " + ", ".join(skipped)
    if inv.tax_inclusive:
        message = f"Lines add up to the tax-inclusive total {format_inr(total)}"
    else:
        message = f"Lines add up · {format_inr(subtotal)} + {format_inr(tax)} tax = {format_inr(total)}"
    ctx.add(5, "MATH_OK", "info", message)
    return "passed", message


# ------------------------------------------------------------------ 6
def check_vendor(ctx, conn):
    """Who sent this? GSTIN first, then fuzzy name. Must be an approved vendor."""
    name, gstin = _value(ctx, "vendor_name"), _value(ctx, "vendor_gstin")
    vendor = repository.vendor_by_gstin(conn, gstin)
    method = "GSTIN"

    if vendor is None:
        vendor, score = matching.best_vendor_match(name, repository.all_vendors(conn))
        method = f"name ({score:.0f}% match)"
        if vendor and gstin and gstin.strip().upper() != (vendor["gstin"] or "").upper():
            ctx.add(6, "VENDOR_GSTIN_MISMATCH", "review",
                    f"Name matches {vendor['name']} ({score:.0f}%) but GSTIN {gstin} differs from "
                    f"the one on file ({vendor['gstin']})",
                    vendor_id=vendor["vendor_id"], printed_gstin=gstin, gstin_on_file=vendor["gstin"])

    if vendor is None:
        who = name or "Vendor"
        ctx.add(6, "UNKNOWN_VENDOR", "block",
                f"{who}{f' ({gstin})' if gstin else ''} is not in the approved vendor list",
                vendor_name=name, gstin=gstin)
        return "failed", ctx.findings_for(6)[-1].message

    ctx.vendor = vendor   # set even if blocked, so the remaining checks still run and report
    if vendor["status"] == "blocked":
        ctx.add(6, "VENDOR_BLOCKED", "block",
                f"{vendor['name']} ({vendor['vendor_id']}) is blocked: do not pay",
                vendor_id=vendor["vendor_id"])
        return "failed", ctx.findings_for(6)[-1].message

    if not ctx.findings_for(6):
        ctx.add(6, "VENDOR_VERIFIED", "info",
                f"{vendor['name']} ({vendor['vendor_id']}) verified by {method}",
                vendor_id=vendor["vendor_id"], method="GSTIN" if method == "GSTIN" else "name")
    return _status(ctx, 6), ctx.findings_for(6)[-1].message


# ------------------------------------------------------------------ 7
def check_duplicate_invoice(ctx, conn):
    """Same vendor + same invoice number (after normalising) already seen?"""
    number = _value(ctx, "invoice_number")
    norm = matching.normalise_invoice_no(number)
    if not norm:
        ctx.add(7, "CHECK_SKIPPED", "info", "Duplicate check skipped: no invoice number printed",
                check="duplicate")
        return "passed", "Skipped exact duplicate check: no invoice number"

    others = repository.find_duplicates(conn, ctx.vendor["vendor_id"], exclude_run_id=ctx.run_id)

    for run in others:
        if run["invoice_number_norm"] == norm:
            ctx.add(7, "DUPLICATE_INVOICE", "reject",
                    f"Duplicate of run #{run['run_id']}: {number} matches {run['invoice_number']} "
                    f"({run['decision']}, {format_inr(run['total'])})",
                    original_run=run["run_id"], match="invoice_number")
            return "failed", ctx.findings_for(7)[-1].message

    total, inv_date = _value(ctx, "total"), _value(ctx, "invoice_date")
    if total is not None and inv_date:
        for run in others:
            if run["total"] is None or not run["invoice_date"]:
                continue
            days_apart = abs((date.fromisoformat(inv_date) - date.fromisoformat(run["invoice_date"])).days)
            if abs(run["total"] - total) <= config.MATH_TOLERANCE and days_apart <= config.DUP_DATE_WINDOW_DAYS:
                ctx.add(7, "POSSIBLE_DUPLICATE", "review",
                        f"Same total {format_inr(total)} as run #{run['run_id']} ({run['invoice_number']}), "
                        f"dated {days_apart} days apart, but a different invoice number",
                        original_run=run["run_id"], days_apart=days_apart)
                return "warning", ctx.findings_for(7)[-1].message

    message = f"No earlier invoice {number} from {ctx.vendor['name']} ({len(others)} checked)"
    ctx.add(7, "NO_DUPLICATE", "info", message, checked=len(others))
    return "passed", message


# ------------------------------------------------------------------ 8
def match_po(ctx, conn):
    """Find the PO: the one printed on the invoice, or infer it from the vendor's open POs."""
    printed = _value(ctx, "po_number")
    if printed:
        return _match_stated_po(ctx, conn, printed.strip().upper())
    return _infer_po(ctx, conn)


def _match_stated_po(ctx, conn, po_number):
    po = repository.get_po(conn, po_number)
    if po is None:
        ctx.add(8, "PO_NOT_FOUND", "review", f"{po_number} is not in the PO list", po_number=po_number)
        return "warning", ctx.findings_for(8)[-1].message
    if po["vendor_id"] != ctx.vendor["vendor_id"]:
        ctx.add(8, "PO_VENDOR_MISMATCH", "review",
                f"{po_number} belongs to vendor {po['vendor_id']}, not {ctx.vendor['name']} "
                f"({ctx.vendor['vendor_id']})",
                po_number=po_number, po_vendor_id=po["vendor_id"])
        return "warning", ctx.findings_for(8)[-1].message

    remaining = repository.po_remaining(conn, po_number)
    ctx.po, ctx.po_source, ctx.po_remaining = po, "stated", remaining
    if po["status"] == "closed":
        ctx.add(8, "PO_CLOSED", "reject", f"{po_number} is closed", po_number=po_number)
        return "failed", ctx.findings_for(8)[-1].message
    if remaining <= 0:
        ctx.add(8, "PO_CLOSED", "reject",
                f"{po_number} already fully billed ({format_inr(po['total_amount'])} approved)",
                po_number=po_number, remaining=remaining)
        return "failed", ctx.findings_for(8)[-1].message

    message = f"{po_number} open · {format_inr(remaining)} of {format_inr(po['total_amount'])} left"
    ctx.add(8, "PO_MATCHED", "info", message, po_number=po_number, remaining=remaining)
    return "passed", message


def _infer_po(ctx, conn):
    """No PO printed: score the vendor's open POs; accept only a clear winner (still → review)."""
    inv = ctx.invoice
    descriptions = [line.description for line in inv.line_items if line.description]
    subtotal = _value(ctx, "subtotal")

    scored = []
    for po in repository.open_pos_for_vendor(conn, ctx.vendor["vendor_id"]):
        po_descriptions = [l["description"] for l in repository.po_lines(conn, po["po_number"])]
        score = matching.score_po_candidate(subtotal, descriptions, po["remaining"], po_descriptions)
        scored.append({"po_number": po["po_number"], "score": round(score, 2), "remaining": po["remaining"]})
    scored.sort(key=lambda c: c["score"], reverse=True)

    if not scored:
        ctx.add(8, "PO_NOT_DETERMINABLE", "review",
                f"No PO printed and {ctx.vendor['name']} has no open PO with a balance left",
                candidates=[])
        return "warning", ctx.findings_for(8)[-1].message

    best = scored[0]
    runner_up = scored[1]["score"] if len(scored) > 1 else 0.0
    if best["score"] >= config.PO_INFER_MIN_SCORE and best["score"] - runner_up >= config.PO_INFER_MIN_GAP:
        ctx.po = repository.get_po(conn, best["po_number"])
        ctx.po_source, ctx.po_remaining = "inferred", best["remaining"]
        ctx.add(8, "PO_INFERRED", "review",
                f"No PO printed · likely {best['po_number']} (score {best['score']:.2f} vs next "
                f"{runner_up:.2f}): confirm before paying",
                po_number=best["po_number"], score=best["score"], runner_up=runner_up, candidates=scored[:3])
        return "warning", ctx.findings_for(8)[-1].message

    top = ", ".join(f"{c['po_number']} ({c['score']:.2f})" for c in scored[:3])
    ctx.add(8, "PO_NOT_DETERMINABLE", "review",
            f"No PO printed and no clear match among open POs: {top}", candidates=scored[:3])
    return "warning", ctx.findings_for(8)[-1].message


# ------------------------------------------------------------------ 9
def reconcile_po(ctx, conn):
    """Compare the invoice with the PO: lines, quantities, prices, and the remaining balance."""
    inv, po = ctx.invoice, ctx.po
    po_number, remaining = po["po_number"], ctx.po_remaining
    po_lines = repository.po_lines(conn, po_number)
    billed = repository.billed_qty_per_po_line(conn, po_number)

    # a) match each invoice line to a PO line, then check qty and unit price
    unmatched = []
    for i, line in enumerate(inv.line_items):
        po_line, score = matching.best_line_match(line.description, po_lines)
        ctx.line_matches.append({"line_index": i, "po_line": po_line, "score": round(score, 1)})
        if po_line is None:
            unmatched.append(line)
            continue
        available = po_line["qty"] - billed.get(po_line["po_line_id"], 0)
        if line.qty is not None and line.qty > available:
            ctx.add(9, "QTY_EXCEEDS_PO", "review",
                    f"{line.description}: invoice qty {line.qty:g} but only {available:g} of "
                    f"{po_line['qty']:g} still unbilled on {po_number}",
                    line_no=i + 1, qty=line.qty, available=available)
        if line.unit_price is not None and not matching.within_tolerance(line.unit_price, po_line["unit_price"]):
            diff = line.unit_price - po_line["unit_price"]
            ctx.add(9, "PRICE_VARIANCE", "review",
                    f"{line.description}: unit price {format_inr(line.unit_price)} vs "
                    f"{format_inr(po_line['unit_price'])} on {po_number} "
                    f"(+{format_inr(diff)}, {format_pct(diff, po_line['unit_price'])})",
                    line_no=i + 1, invoice_price=line.unit_price, po_price=po_line["unit_price"])

    # b) invoice subtotal vs what is left on the PO
    subtotal = _value(ctx, "subtotal")
    if subtotal is None:
        ctx.add(9, "CHECK_SKIPPED", "info", "Balance check skipped: no subtotal printed", check="po_balance")
    else:
        over = round(subtotal - remaining, 2)
        if over > 0 and not matching.within_tolerance(subtotal, remaining):
            if unmatched:
                names = ", ".join(f"{l.description} ({format_inr(l.amount)})" for l in unmatched)
                ctx.add(9, "UNMATCHED_LINE", "review",
                        f"{names} not on {po_number} · invoice is {format_inr(over)} "
                        f"({format_pct(over, remaining)}) over the PO balance",
                        lines=[l.description for l in unmatched], over=over, remaining=remaining)
            else:
                ctx.add(9, "EXCEEDS_PO_BALANCE", "review",
                        f"Invoice subtotal {format_inr(subtotal)} is {format_inr(over)} "
                        f"({format_pct(over, remaining)}) over the {format_inr(remaining)} left on {po_number}",
                        over=over, remaining=remaining)
        elif over > 0:
            ctx.add(9, "WITHIN_TOLERANCE", "info",
                    f"Within tolerance (+{format_inr(over)}, {format_pct(over, remaining)})",
                    over=over, remaining=remaining, po_number=po_number)
        elif over == 0:
            if remaining < po["total_amount"]:   # earlier invoices already used part of the PO
                ctx.add(9, "PO_NOW_FULLY_BILLED", "info", f"{po_number} now fully billed", po_number=po_number)
            else:
                ctx.add(9, "MATCHES_PO", "info", f"Matches {po_number}", po_number=po_number)
        else:
            ctx.add(9, "PARTIAL_BILLING", "info",
                    f"Partial billing · {format_inr(-over)} left on PO", left=-over, po_number=po_number)

    # c) large invoices always get a human look
    total = _value(ctx, "total")
    if total is not None and total > config.AUTO_APPROVE_LIMIT:
        ctx.add(9, "OVER_AUTO_APPROVE_LIMIT", "review",
                f"Total {format_inr(total)} is above the auto-approve limit of "
                f"{format_inr(config.AUTO_APPROVE_LIMIT)}", total=total)

    matched = len(inv.line_items) - len(unmatched)
    notes = [f.message for f in ctx.findings_for(9) if f.code != "CHECK_SKIPPED"]
    return _status(ctx, 9), f"{matched} of {len(inv.line_items)} lines matched · " + " · ".join(notes)
