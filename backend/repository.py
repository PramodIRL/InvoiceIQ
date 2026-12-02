"""All SQL queries live here. Other code calls these functions instead of writing SQL.

Every function takes an open connection (from db.connect()) and returns plain
dicts (or None), so callers never deal with sqlite3 objects.
"""
import json


def _row_to_dict(row):
    return dict(row) if row is not None else None


# --- Vendors ---

def vendor_by_gstin(conn, gstin):
    """Return the vendor with this exact GSTIN, or None."""
    if not gstin:
        return None
    row = conn.execute(
        "SELECT * FROM vendors WHERE gstin = ?", (gstin.strip().upper(),)
    ).fetchone()
    return _row_to_dict(row)


def all_vendors(conn):
    """Return every vendor (used for fuzzy name matching)."""
    rows = conn.execute("SELECT * FROM vendors ORDER BY vendor_id").fetchall()
    return [dict(r) for r in rows]


# --- Purchase orders ---

def get_po(conn, po_number):
    """Return one purchase order, or None if it does not exist."""
    if not po_number:
        return None
    row = conn.execute(
        "SELECT * FROM purchase_orders WHERE po_number = ?", (po_number.strip().upper(),)
    ).fetchone()
    return _row_to_dict(row)


def po_lines(conn, po_number):
    """Return the lines of a purchase order, in line order."""
    rows = conn.execute(
        "SELECT * FROM po_lines WHERE po_number = ? ORDER BY line_no", (po_number,)
    ).fetchall()
    return [dict(r) for r in rows]


def po_balances(conn):
    """Return every PO with its balances, calculated from runs (never stored).

    approved         = sum of subtotals of APPROVED runs on the PO
    pending_review   = sum of subtotals of NEEDS_REVIEW runs on the PO
    remaining        = total_amount - approved
    fully_billed     = approved >= total_amount
    """
    rows = conn.execute(
        """
        SELECT
            po.po_number,
            po.vendor_id,
            v.name AS vendor_name,
            po.total_amount,
            po.status,
            COALESCE(SUM(CASE WHEN r.decision = 'APPROVED' THEN r.subtotal END), 0)     AS approved,
            COALESCE(SUM(CASE WHEN r.decision = 'NEEDS_REVIEW' THEN r.subtotal END), 0) AS pending_review,
            COUNT(CASE WHEN r.decision = 'APPROVED' THEN 1 END)                         AS approved_invoices
        FROM purchase_orders po
        JOIN vendors v ON v.vendor_id = po.vendor_id
        LEFT JOIN runs r ON r.po_number = po.po_number
        GROUP BY po.po_number
        ORDER BY po.po_number
        """
    ).fetchall()

    balances = []
    for r in rows:
        b = dict(r)
        b["approved"] = round(b["approved"], 2)
        b["pending_review"] = round(b["pending_review"], 2)
        b["remaining"] = round(b["total_amount"] - b["approved"], 2)
        b["fully_billed"] = b["approved"] >= b["total_amount"]
        balances.append(b)
    return balances


# --- Runs: create, record progress, save the result ---

DECIDING = ("APPROVED", "NEEDS_REVIEW")   # only these runs count as "already seen"


def create_run(conn, file_name, file_hash):
    """Insert a new run (status 'processing') and return its run_id. Caller commits.

    file_path is filled in afterwards with set_run_file_path(), because the
    saved file's name contains the run_id.
    """
    cur = conn.execute(
        "INSERT INTO runs (file_name, file_path, file_hash, status) VALUES (?, '', ?, 'processing')",
        (file_name, file_hash),
    )
    return cur.lastrowid


def set_run_file_path(conn, run_id, file_path):
    """Store where the uploaded file was saved. Caller commits."""
    conn.execute("UPDATE runs SET file_path = ? WHERE run_id = ?", (file_path, run_id))


def get_run(conn, run_id):
    """Return the run row as a dict, or None."""
    return _row_to_dict(conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone())


def record_step(conn, run_id, step_no, name, status, message=None, details=None, duration_ms=None):
    """Insert or update one step row and COMMIT, so the live view sees it at once."""
    conn.execute(
        """
        INSERT INTO run_steps (run_id, step_no, name, status, message, details_json, duration_ms)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (run_id, step_no) DO UPDATE SET
            status = excluded.status, message = excluded.message,
            details_json = excluded.details_json, duration_ms = excluded.duration_ms
        """,
        (run_id, step_no, name, status, message,
         json.dumps(details) if details is not None else None, duration_ms),
    )
    conn.commit()


def save_result(conn, run_id, header, outcome, findings, lines):
    """Save decision, header fields, findings and invoice lines in ONE transaction.

    header:   dict of runs columns (vendor_id, po_number, invoice_number, total, ...)
    outcome:  decision.Outcome
    findings: list of context.Finding
    lines:    list of dicts (line_no, description, qty, unit_price, amount, matched_po_line_id)
    """
    with conn:   # commit at the end, or roll back everything on error
        conn.execute(
            """
            UPDATE runs SET
                status = 'done', finished_at = datetime('now'),
                auto_decision = :decision, decision = :decision,
                headline = :headline, summary = :summary, next_step = :next_step,
                source_type = :source_type, vendor_name = :vendor_name, vendor_id = :vendor_id,
                po_number = :po_number, po_source = :po_source,
                invoice_number = :invoice_number, invoice_number_norm = :invoice_number_norm,
                invoice_date = :invoice_date, subtotal = :subtotal, tax_total = :tax_total,
                total = :total, extracted_json = :extracted_json
            WHERE run_id = :run_id
            """,
            {**header, "run_id": run_id, "decision": outcome.decision, "headline": outcome.headline,
             "summary": outcome.summary, "next_step": outcome.next_step},
        )
        conn.executemany(
            "INSERT INTO findings (run_id, step_no, code, severity, message, details_json) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(run_id, f.step_no, f.code, f.severity, f.message, json.dumps(f.details)) for f in findings],
        )
        conn.executemany(
            "INSERT INTO invoice_lines (run_id, line_no, description, qty, unit_price, amount, matched_po_line_id) "
            "VALUES (:run_id, :line_no, :description, :qty, :unit_price, :amount, :matched_po_line_id)",
            [{**line, "run_id": run_id} for line in lines],
        )


def mark_error(conn, run_id, message):
    """The pipeline crashed: status 'error', decision stays NULL (balances unaffected)."""
    conn.execute(
        "UPDATE runs SET status = 'error', error = ?, finished_at = datetime('now') WHERE run_id = ?",
        (message, run_id),
    )
    conn.commit()


def count_processing_runs(conn):
    """How many runs are still being processed right now."""
    return conn.execute("SELECT COUNT(*) FROM runs WHERE status = 'processing'").fetchone()[0]


def fail_stale_runs(conn):
    """On start-up: runs still 'processing' were interrupted. Returns how many were fixed."""
    cur = conn.execute(
        "UPDATE runs SET status = 'error', error = 'Interrupted: the server restarted during processing', "
        "finished_at = datetime('now') WHERE status = 'processing'"
    )
    conn.commit()
    return cur.rowcount


# --- Duplicate checks (only APPROVED / NEEDS_REVIEW runs, never the current run) ---

def find_file_duplicates(conn, file_hash, exclude_run_id):
    """Earlier runs of the exact same file."""
    rows = conn.execute(
        "SELECT run_id, file_name, decision FROM runs "
        "WHERE file_hash = ? AND run_id != ? AND decision IN (?, ?) ORDER BY run_id",
        (file_hash, exclude_run_id, *DECIDING),
    ).fetchall()
    return [dict(r) for r in rows]


def find_duplicates(conn, vendor_id, exclude_run_id):
    """The vendor's other invoices, to compare numbers, totals and dates."""
    rows = conn.execute(
        "SELECT run_id, file_name, invoice_number, invoice_number_norm, invoice_date, total, decision "
        "FROM runs WHERE vendor_id = ? AND run_id != ? AND decision IN (?, ?) ORDER BY run_id",
        (vendor_id, exclude_run_id, *DECIDING),
    ).fetchall()
    return [dict(r) for r in rows]


# --- PO balances used by the pipeline ---

def po_remaining(conn, po_number):
    """PO total minus the subtotals of APPROVED invoices on it."""
    row = conn.execute(
        """
        SELECT po.total_amount - COALESCE(SUM(r.subtotal), 0) AS remaining
        FROM purchase_orders po
        LEFT JOIN runs r ON r.po_number = po.po_number AND r.decision = 'APPROVED'
        WHERE po.po_number = ?
        GROUP BY po.po_number
        """,
        (po_number,),
    ).fetchone()
    return round(row["remaining"], 2) if row else None


def open_pos_for_vendor(conn, vendor_id):
    """The vendor's open POs that still have money left (candidates for PO inference)."""
    rows = conn.execute(
        """
        SELECT po.po_number, po.total_amount,
               po.total_amount - COALESCE(SUM(r.subtotal), 0) AS remaining
        FROM purchase_orders po
        LEFT JOIN runs r ON r.po_number = po.po_number AND r.decision = 'APPROVED'
        WHERE po.vendor_id = ? AND po.status = 'open'
        GROUP BY po.po_number
        HAVING remaining > 0
        ORDER BY po.po_number
        """,
        (vendor_id,),
    ).fetchall()
    return [{**dict(r), "remaining": round(r["remaining"], 2)} for r in rows]


def billed_qty_per_po_line(conn, po_number):
    """{po_line_id: qty already billed on APPROVED invoices} for one PO."""
    rows = conn.execute(
        """
        SELECT il.matched_po_line_id, SUM(il.qty) AS billed
        FROM invoice_lines il
        JOIN runs r ON r.run_id = il.run_id
        JOIN po_lines pl ON pl.po_line_id = il.matched_po_line_id
        WHERE r.decision = 'APPROVED' AND pl.po_number = ?
        GROUP BY il.matched_po_line_id
        """,
        (po_number,),
    ).fetchall()
    return {r["matched_po_line_id"]: r["billed"] for r in rows}


# --- Reading results back (API / UI / scripts) ---

def _with_json(row, *json_columns):
    """Row → dict, with JSON text columns turned into Python objects."""
    d = dict(row)
    for col in json_columns:
        d[col.replace("_json", "")] = json.loads(d.pop(col)) if d.get(col) else None
    return d


def get_run_full(conn, run_id):
    """Run + steps + findings + invoice lines + PO line comparison, as plain dicts. None if missing."""
    run = conn.execute(
        "SELECT r.*, v.name AS vendor_name_on_file FROM runs r "
        "LEFT JOIN vendors v ON v.vendor_id = r.vendor_id WHERE r.run_id = ?",
        (run_id,),
    ).fetchone()
    if run is None:
        return None

    steps = conn.execute("SELECT * FROM run_steps WHERE run_id = ? ORDER BY step_no", (run_id,)).fetchall()
    findings = conn.execute(
        "SELECT * FROM findings WHERE run_id = ? ORDER BY step_no, finding_id", (run_id,)
    ).fetchall()
    lines = conn.execute(
        """
        SELECT il.*, pl.line_no AS po_line_no, pl.description AS po_description,
               pl.qty AS po_qty, pl.unit_price AS po_unit_price, pl.amount AS po_amount
        FROM invoice_lines il
        LEFT JOIN po_lines pl ON pl.po_line_id = il.matched_po_line_id
        WHERE il.run_id = ? ORDER BY il.line_no
        """,
        (run_id,),
    ).fetchall()

    invoice_lines, po_comparison = [], []
    for line in lines:
        line = dict(line)
        invoice_lines.append({k: line[k] for k in
                              ("line_id", "line_no", "description", "qty", "unit_price", "amount",
                               "matched_po_line_id")})
        po_comparison.append(_compare_line(line))

    return {
        "run": _with_json(run, "extracted_json"),
        "steps": [_with_json(s, "details_json") for s in steps],
        "findings": [_with_json(f, "details_json") for f in findings],
        "invoice_lines": invoice_lines,
        "po_comparison": po_comparison,
    }


def _compare_line(line):
    """Invoice line vs its PO line: price variance in ₹ (× qty) and %."""
    row = {
        "line_no": line["line_no"], "description": line["description"],
        "qty": line["qty"], "unit_price": line["unit_price"], "amount": line["amount"],
        "matched": line["matched_po_line_id"] is not None,
        "po_line_no": line["po_line_no"], "po_description": line["po_description"],
        "po_qty": line["po_qty"], "po_unit_price": line["po_unit_price"], "po_amount": line["po_amount"],
    }
    if not row["matched"]:
        row["variance_amount"], row["variance_pct"] = line["amount"], None   # whole line is extra
    elif None not in (line["unit_price"], line["po_unit_price"], line["qty"]):
        diff = line["unit_price"] - line["po_unit_price"]
        row["variance_amount"] = round(diff * line["qty"], 2)
        row["variance_pct"] = round(diff / line["po_unit_price"] * 100, 1) if line["po_unit_price"] else None
    else:
        row["variance_amount"], row["variance_pct"] = None, None
    return row


def list_runs(conn, decision=None, limit=50):
    """Recent runs, newest first. vendor_display is the vendor on file, or the printed name."""
    sql = (
        "SELECT r.run_id, r.started_at, r.file_name, r.status, r.decision, r.headline, "
        "r.invoice_number, r.total, r.po_number, "
        "COALESCE(v.name, r.vendor_name) AS vendor_display "
        "FROM runs r LEFT JOIN vendors v ON v.vendor_id = r.vendor_id"
    )
    params = []
    if decision:
        sql += " WHERE r.decision = ?"
        params.append(decision)
    sql += " ORDER BY r.run_id DESC LIMIT ?"
    params.append(limit)
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def dashboard_summary(conn):
    """Counts per decision, processed total, and the value of approved invoices."""
    row = conn.execute(
        """
        SELECT
            COUNT(decision)                                         AS processed,
            SUM(decision = 'APPROVED')                              AS approved,
            SUM(decision = 'NEEDS_REVIEW')                          AS needs_review,
            SUM(decision = 'REJECTED')                              AS rejected,
            SUM(decision = 'BLOCKED')                               AS blocked,
            COALESCE(SUM(CASE WHEN decision = 'APPROVED' THEN total END), 0) AS approved_value
        FROM runs
        """
    ).fetchone()
    summary = {k: (row[k] or 0) for k in row.keys()}
    summary["approved_value"] = round(summary["approved_value"], 2)
    return summary
