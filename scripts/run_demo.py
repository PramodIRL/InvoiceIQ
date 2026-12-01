"""Reset the local database and run all 12 demo invoices in the demo order.

Usage:  python -m scripts.run_demo
Uses ONLY the extraction cache (no AI calls). If a cache file is missing,
it stops and tells you to run  python -m scripts.extract_all  first.
"""
import os
import sys

from backend import config, db, repository, seed
from backend.pipeline import extractor, reader, runner
from backend.pipeline.matching import format_inr

DEMO_ORDER = ["01_normal", "08_scanned", "04b_rounding", "04_freight_extra", "05a_split",
              "05b_split", "05c_split", "02_duplicate_resend", "06_unknown_vendor",
              "07_no_po", "10_bad_math", "03_missing_fields"]


def check_cache(paths):
    """Stop (without calling the AI) if any demo file is not cached yet."""
    if not config.USE_EXTRACTION_CACHE:
        sys.exit("USE_EXTRACTION_CACHE is off. Set USE_EXTRACTION_CACHE=1 in .env to run the demo.")
    missing = [p.name for p in paths if not extractor.is_cached(reader.hash_file(p))]
    if missing:
        sys.exit(f"Not cached yet: {', '.join(missing)}\nRun  python -m scripts.extract_all  first.")


def main():
    os.environ["STEP_DELAY_SECONDS"] = "0"   # no pauses in the script
    paths = [config.DEMO_INVOICES_DIR / f"{name}.pdf" for name in DEMO_ORDER]
    check_cache(paths)

    print(f"WARNING: this resets the local database ({config.DB_PATH}).\n")
    conn = db.connect()
    db.init_db(conn)
    seed.reset_and_seed(conn)

    print(f"{'File':<26} {'Decision':<13} Headline")
    print("-" * 100)
    for path in paths:
        result = runner.process_file(path)
        run = result["run"]
        decision = run["decision"] or f"ERROR ({run['error']})"
        print(f"{path.stem:<26} {decision:<13} {run['headline'] or ''}")

    s = repository.dashboard_summary(conn)
    print(f"\nDashboard: processed {s['processed']} · approved {s['approved']} · "
          f"needs review {s['needs_review']} · rejected {s['rejected']} · blocked {s['blocked']} · "
          f"approved value {format_inr(s['approved_value'])}")

    print("\nPO balances:")
    for b in repository.po_balances(conn):
        line = (f"  {b['po_number']}  {format_inr(b['approved']):>10} / {format_inr(b['total_amount']):<10} "
                f"approved ({b['approved_invoices']} inv)")
        if b["fully_billed"]:
            line += " · fully billed"
        else:
            line += f" · {format_inr(b['remaining'])} open"
        if b["pending_review"]:
            line += f" · {format_inr(b['pending_review'])} pending review"
        print(line)
    conn.close()


if __name__ == "__main__":
    main()
