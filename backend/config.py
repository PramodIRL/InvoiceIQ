"""All policy numbers and settings in one place.

Values that can change per machine (keys, paths, provider) come from
environment variables, loaded from a local .env file if one exists.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

# Project root = the folder that contains backend/
BASE_DIR = Path(__file__).resolve().parent.parent

# Read .env into environment variables (does nothing if the file is missing).
load_dotenv(BASE_DIR / ".env")

# --- Business rules (policy numbers) ---
TOLERANCE_PCT = 0.02          # PO variance allowed: 2% ...
TOLERANCE_ABS = 5000          # ... AND at most ₹5,000 (both must hold)
AUTO_APPROVE_LIMIT = 200000   # invoice TOTAL above this → review
MATH_TOLERANCE = 1.0          # ±₹1 for arithmetic checks
MIN_CONFIDENCE = 0.80
MIN_CHARS_PER_PAGE = 50       # below this → treat as scanned
MAX_INVOICE_AGE_DAYS = 180
VENDOR_NAME_MATCH = 90        # RapidFuzz score to accept vendor name match
LINE_MATCH = 80               # RapidFuzz score to match invoice line to PO line
DUP_DATE_WINDOW_DAYS = 7
PO_INFER_MIN_SCORE = 0.90
PO_INFER_MIN_GAP = 0.15

# --- AI provider (extraction only) ---
AI_PROVIDER = os.getenv("AI_PROVIDER", "gemini").strip().lower()   # "gemini", "claude" or "groq"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash"   # 2.5-flash is closed to new keys; 3.8 and 3.7 flash were overloaded (Nov 2026)
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL") or "claude-sonnet-5-5"
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL") or "qwen/qwen3.8-27b"   # must accept images (scanned invoices) and JSON mode
USE_EXTRACTION_CACHE = os.getenv("USE_EXTRACTION_CACHE", "1") == "1"

# --- App settings ---
APP_ENV = os.getenv("APP_ENV", "demo")
API_TOKEN = os.getenv("API_TOKEN") or None   # if set, backend requires X-API-Token header
API_URL = os.getenv("API_URL") or "http://localhost:8000"   # where the backend runs (the frontend reads this env var itself)
DB_PATH = os.getenv("DB_PATH") or str(BASE_DIR / "data" / "invoiceiq.db")
STEP_DELAY_SECONDS = float(os.getenv("STEP_DELAY_SECONDS") or 0)   # pause between pipeline steps (for the live demo)

# --- Folders ---
DATA_DIR = BASE_DIR / "data"
DEMO_INVOICES_DIR = DATA_DIR / "demo_invoices"
EXTRACTION_CACHE_DIR = DATA_DIR / "extraction_cache"
UPLOADS_DIR = DATA_DIR / "uploads"
