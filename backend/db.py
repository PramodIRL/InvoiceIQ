"""Opening the SQLite database and creating the tables."""
import sqlite3
from pathlib import Path

from backend import config

SCHEMA_FILE = Path(__file__).resolve().parent / "schema.sql"


def connect(check_same_thread=True):
    """Open a connection with foreign keys and WAL mode switched on.

    Rows come back as sqlite3.Row, so you can use row["column_name"].
    check_same_thread=False is only for the API's per-request connection:
    FastAPI may open it on one worker thread and use it on another, one
    after the other. It is still used by ONE request only, never shared.
    """
    Path(config.DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(conn):
    """Create all tables and indexes (safe to run more than once)."""
    conn.executescript(SCHEMA_FILE.read_text())
    conn.commit()
