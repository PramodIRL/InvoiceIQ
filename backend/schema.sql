-- InvoiceIQ database schema (SQLite).
-- Money is stored as REAL rounded to 2 decimal places.
-- PO balances are NOT stored: they are calculated from runs (see repository.po_balances).

CREATE TABLE IF NOT EXISTS vendors (
    vendor_id TEXT PRIMARY KEY,
    name      TEXT NOT NULL,
    gstin     TEXT UNIQUE,
    status    TEXT NOT NULL CHECK (status IN ('approved', 'blocked'))
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    po_number    TEXT PRIMARY KEY,
    vendor_id    TEXT NOT NULL REFERENCES vendors(vendor_id),
    total_amount REAL NOT NULL,          -- pre-tax
    status       TEXT NOT NULL CHECK (status IN ('open', 'closed'))
);

CREATE TABLE IF NOT EXISTS po_lines (
    po_line_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    po_number   TEXT NOT NULL REFERENCES purchase_orders(po_number),
    line_no     INTEGER NOT NULL,
    description TEXT NOT NULL,
    qty         REAL NOT NULL,
    unit_price  REAL NOT NULL,
    amount      REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    run_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    file_name           TEXT NOT NULL,
    file_path           TEXT NOT NULL,
    file_hash           TEXT NOT NULL,
    source_type         TEXT CHECK (source_type IN ('text', 'scanned')),
    status              TEXT NOT NULL DEFAULT 'processing'
                        CHECK (status IN ('processing', 'done', 'error')),
    auto_decision       TEXT,
    decision            TEXT,
    headline            TEXT,
    summary             TEXT,
    next_step           TEXT,
    vendor_name         TEXT,            -- as printed on the invoice
    vendor_id           TEXT REFERENCES vendors(vendor_id),
    po_number           TEXT REFERENCES purchase_orders(po_number),
    po_source           TEXT CHECK (po_source IN ('stated', 'inferred')),
    invoice_number      TEXT,
    invoice_number_norm TEXT,
    invoice_date        TEXT,            -- ISO YYYY-MM-DD
    subtotal            REAL,
    tax_total           REAL,
    total               REAL,
    extracted_json      TEXT,
    error               TEXT,
    started_at          TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at         TEXT
);

CREATE TABLE IF NOT EXISTS run_steps (
    step_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       INTEGER NOT NULL REFERENCES runs(run_id),
    step_no      INTEGER NOT NULL,
    name         TEXT NOT NULL,
    status       TEXT NOT NULL
                 CHECK (status IN ('pending', 'running', 'passed', 'warning', 'failed', 'skipped')),
    message      TEXT,
    details_json TEXT,
    duration_ms  INTEGER,
    UNIQUE (run_id, step_no)
);

CREATE TABLE IF NOT EXISTS findings (
    finding_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       INTEGER NOT NULL REFERENCES runs(run_id),
    step_no      INTEGER NOT NULL,
    code         TEXT NOT NULL,
    severity     TEXT NOT NULL CHECK (severity IN ('info', 'review', 'reject', 'block')),
    message      TEXT NOT NULL,
    details_json TEXT
);

CREATE TABLE IF NOT EXISTS invoice_lines (
    line_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id             INTEGER NOT NULL REFERENCES runs(run_id),
    line_no            INTEGER NOT NULL,
    description        TEXT,
    qty                REAL,
    unit_price         REAL,
    amount             REAL,
    matched_po_line_id INTEGER REFERENCES po_lines(po_line_id)
);

-- Manual approve/reject by a reviewer (STRETCH feature; table created now so the schema never changes).
CREATE TABLE IF NOT EXISTS review_actions (
    action_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id        INTEGER NOT NULL REFERENCES runs(run_id),
    action        TEXT NOT NULL CHECK (action IN ('approve', 'reject')),
    note          TEXT,
    from_decision TEXT,
    to_decision   TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_runs_vendor_invno ON runs(vendor_id, invoice_number_norm);
CREATE INDEX IF NOT EXISTS idx_runs_po_decision  ON runs(po_number, decision);
