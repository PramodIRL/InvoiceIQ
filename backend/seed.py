"""Load the reference data (vendors, POs, PO lines) from the CSV files.

Run with:  python -m backend.seed
"""
import csv

from backend import config, db


def read_csv(name):
    """Return the rows of data/<name> as a list of dicts."""
    with open(config.DATA_DIR / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def seed_reference_data(conn):
    """Insert vendors, purchase orders and PO lines. Caller commits."""
    for v in read_csv("vendors.csv"):
        conn.execute(
            "INSERT INTO vendors (vendor_id, name, gstin, status) VALUES (?, ?, ?, ?)",
            (v["vendor_id"], v["name"], v["gstin"], v["status"]),
        )
    for po in read_csv("purchase_orders.csv"):
        conn.execute(
            "INSERT INTO purchase_orders (po_number, vendor_id, total_amount, status) VALUES (?, ?, ?, ?)",
            (po["po_number"], po["vendor_id"], round(float(po["total_amount"]), 2), po["status"]),
        )
    for line in read_csv("po_lines.csv"):
        conn.execute(
            "INSERT INTO po_lines (po_number, line_no, description, qty, unit_price, amount) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                line["po_number"],
                int(line["line_no"]),
                line["description"],
                float(line["qty"]),
                round(float(line["unit_price"]), 2),
                round(float(line["amount"]), 2),
            ),
        )


# Children first, parents last, so foreign keys are never broken mid-delete.
TABLES_CHILD_FIRST = [
    "findings", "run_steps", "invoice_lines", "review_actions",
    "runs", "po_lines", "purchase_orders", "vendors",
]


def is_seeded(conn):
    """True if the vendors table already has rows."""
    return conn.execute("SELECT COUNT(*) FROM vendors").fetchone()[0] > 0


def seed_if_empty(conn):
    """Startup helper: load the CSVs only if the database has no vendors yet.

    Returns True if it seeded, False if data was already there.
    """
    if is_seeded(conn):
        return False
    with conn:  # one transaction: all rows or none
        seed_reference_data(conn)
    return True


def reset_and_seed(conn):
    """Wipe ALL data (runs included) and reload the CSVs, in ONE transaction."""
    with conn:  # commits at the end, or rolls everything back on error
        for table in TABLES_CHILD_FIRST:
            conn.execute(f"DELETE FROM {table}")  # table names are fixed above, not user input
        # sqlite_sequence (the AUTOINCREMENT counters) only exists once an
        # AUTOINCREMENT table has been used, so check before touching it.
        has_sequence = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sqlite_sequence'"
        ).fetchone()
        if has_sequence:
            conn.execute("DELETE FROM sqlite_sequence")
        seed_reference_data(conn)


def main():
    """Create the tables (if needed), then wipe and reload the reference data."""
    conn = db.connect()
    db.init_db(conn)
    reset_and_seed(conn)
    print(f"Reset and seeded database: {config.DB_PATH}")
    for table in TABLES_CHILD_FIRST:
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table}: {count} rows")
    conn.close()


if __name__ == "__main__":
    main()
