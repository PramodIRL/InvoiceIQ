# InvoiceIQ: project spec for Claude Code

You are helping a **beginner** build a take-home case study (Zamp, AI Solutions Analyst, PS-1:
"Invoice processing, from PDF to decision"). The owner must understand and explain every line in a
live interview. So:

- Build **one phase at a time**, exactly as asked. Don't build ahead.
- Keep code **simple and readable**: small functions, clear names, short docstrings. No clever abstractions.
- After each task, give a **short summary**: files changed, what each does, how to test.
- Never put secrets in code. Never commit `.env`, `*.db`, `data/uploads/`, `.streamlit/secrets.toml`.
- Ask before adding any library not listed below.
- Reference docs in `docs/`: `PS1_PROCESS_MAP.md` (business rules), `Invoice Processing – UI Mockups.pdf`
  (3 screens to match), `InvoiceIQ_Beginner_Implementation_Guide.pdf` (full design). **This file wins
  where they differ.**

Core principle: **AI reads, rules decide.** Claude only extracts fields. Deterministic Python makes
every decision.

---

## 1. Stack (do not change)

Python 3.11+ · Streamlit (frontend) · FastAPI + uvicorn (backend API) · SQLite via `sqlite3` (no ORM) ·
Claude API (`anthropic` SDK) for extraction · pdfplumber (text) · PyMuPDF/`fitz` (scans → PNG) ·
RapidFuzz (fuzzy matching) · Pydantic (validation) · reportlab (demo PDFs) · pytest.
**Extraction AI is switchable (everything must stay free):** `AI_PROVIDER=gemini` (Google AI Studio free tier,
`google-genai` SDK), `AI_PROVIDER=claude` (Anthropic SDK, one-time free credit) or `AI_PROVIDER=groq` (Groq free
tier, OpenAI-compatible API called with `requests`; the model must accept images). Same output either way.

requirements.txt:
```
streamlit
fastapi
uvicorn[standard]
python-multipart
requests
anthropic
pdfplumber
pymupdf
rapidfuzz
pydantic
python-dotenv
google-genai
reportlab
pytest
httpx
```

## 2. Architecture rules

- Two processes: Streamlit (`frontend/`, port 8501) calls FastAPI (`backend/`, port 8000) over HTTP.
- **`frontend/` never imports from `backend/`.** All calls go through `frontend/api_client.py` (`requests`).
- **All SQL lives in `backend/repository.py`** (plus schema/seed). Pipeline steps call repository functions.
- **All policy numbers live in `backend/config.py`.**
- AI API keys (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`) are read only by the backend, from env vars.
- `POST /runs` creates a run, returns `202 {"run_id": n}` immediately, and runs the pipeline as a FastAPI
  `BackgroundTasks` task. The UI polls `GET /runs/{id}` every 0.5 s to show live steps.

```
invoiceiq/
├── backend/
│   ├── __init__.py  main.py  config.py  db.py  schema.sql  seed.py  repository.py  models.py
│   └── pipeline/
│       ├── __init__.py  context.py  runner.py  reader.py  extractor.py
│       ├── steps.py  matching.py  decision.py
├── frontend/
│   ├── app.py  api_client.py  components.py
│   └── pages/ 1_Process_invoice.py  2_Dashboard.py  3_Run_detail.py
├── data/ vendors.csv  purchase_orders.csv  po_lines.csv
│   ├── demo_invoices/  extraction_cache/  uploads/
├── scripts/ generate_invoices.py  try_extract.py
├── tests/
├── docs/
├── requirements.txt  .env.example  .gitignore  README.md  start.sh
```

## 3. config.py values

```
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
AI_PROVIDER = env, "gemini", "claude" or "groq" (default "gemini")
GROQ_API_KEY / GROQ_MODEL = env, default model "qwen/qwen3.8-27b" (vision + JSON mode; verify in the Groq console)
GEMINI_API_KEY / GEMINI_MODEL = env, default model "gemini-2.5-flash" (verify current free-tier model name in Google AI Studio)
ANTHROPIC_API_KEY / CLAUDE_MODEL = env, default "claude-sonnet-5-5"
USE_EXTRACTION_CACHE = env, default "1"
APP_ENV = env, default "demo"
API_TOKEN = env, optional (if set, backend requires header X-API-Token)
DB_PATH = env, default data/invoiceiq.db
```

## 4. Database (SQLite)

`PRAGMA foreign_keys = ON` and `PRAGMA journal_mode = WAL` on every connection. Use `?`/named
placeholders, never f-strings for values. Money is REAL rounded to 2 dp.

- **vendors**(vendor_id TEXT PK, name, gstin UNIQUE, status 'approved'|'blocked')
- **purchase_orders**(po_number TEXT PK, vendor_id FK, total_amount REAL *pre-tax*, status 'open'|'closed')
- **po_lines**(po_line_id INTEGER PK AUTOINCREMENT, po_number FK, line_no, description, qty, unit_price, amount)
- **runs**(run_id INTEGER PK AUTOINCREMENT, file_name, file_path, file_hash, source_type 'text'|'scanned',
  status 'processing'|'done'|'error', auto_decision, decision, headline, summary, next_step,
  vendor_name (as printed), vendor_id FK NULL, po_number FK NULL, po_source 'stated'|'inferred'|NULL,
  invoice_number, invoice_number_norm, invoice_date (ISO), subtotal, tax_total, total,
  extracted_json, error, started_at DEFAULT now, finished_at)
- **run_steps**(step_id PK, run_id FK, step_no, name, status 'pending'|'running'|'passed'|'warning'|'failed'|'skipped',
  message, details_json, duration_ms, UNIQUE(run_id, step_no))
- **findings**(finding_id PK, run_id FK, step_no, code, severity 'info'|'review'|'reject'|'block', message, details_json)
- **invoice_lines**(line_id PK, run_id FK, line_no, description, qty, unit_price, amount, matched_po_line_id FK NULL)
- **review_actions** (STRETCH only)(action_id PK, run_id FK, action, note, from_decision, to_decision, created_at)

Indexes: runs(vendor_id, invoice_number_norm), runs(po_number, decision).

**PO balances are calculated, never stored:**
approved = Σ subtotal of runs with decision='APPROVED' for that PO; pending_review = Σ subtotal where
decision='NEEDS_REVIEW'; remaining = total_amount − approved. Fully billed = approved ≥ total_amount.

**Saving a result:** `run_steps` rows are written and committed after each step (for the live view).
Decision + header fields + findings + invoice_lines are written in **one transaction** at the end. On
crash: run.status='error', error text saved, decision stays NULL (so balances are never affected).
On backend start-up, mark runs stuck in 'processing' as 'error'.

## 5. Seed data (CSV)

vendors.csv
```
vendor_id,name,gstin,status
V001,Sharma Office Supplies,27AABCS1234F1Z5,approved
V002,TechNova Solutions,29AAFCT7781Q1Z2,approved
V003,Greenleaf Logistics,29AAGCG4521K1Z3,approved
V004,QuickPrint Services,27AAKFQ0099M1Z8,blocked
```
purchase_orders.csv
```
po_number,vendor_id,total_amount,status
PO-1001,V001,12000,open
PO-1002,V002,200000,open
PO-1003,V003,25000,open
PO-1004,V003,60000,open
PO-1005,V001,30000,open
PO-1006,V001,18500,open
```
po_lines.csv
```
po_number,line_no,description,qty,unit_price,amount
PO-1001,1,A4 Notebook 200pg,200,60,12000
PO-1002,1,Office chair ergonomic mesh,50,4000,200000
PO-1003,1,Pallet storage - Oct,1,25000,25000
PO-1004,1,Warehouse storage - Nov,1,40000,40000
PO-1004,2,Last-mile delivery,200,100,20000
PO-1005,1,Whiteboard markers (box),300,100,30000
PO-1006,1,Desk organiser set,50,370,18500
```

## 6. Demo invoices (generated by scripts/generate_invoices.py, GST 18%, buyer "Demo Buyer Pvt Ltd")

| File | Vendor (GSTIN) | Inv no. | Date | PO printed | Lines (desc · qty × rate) | Subtotal | GST | Total | Expected |
|---|---|---|---|---|---|---|---|---|---|
| 01_normal | Sharma | SOS/24-25/0412 | 2026-11-20 | PO-1001 | A4 Notebook 200pg · 200×60 | 12000 | 2160 | 14160 | APPROVED "Matches PO-1001" |
| 02_duplicate_resend (**scanned**) | Sharma | SOS-24-25-412 | 2026-11-20 | PO-1001 | same as 01 | 12000 | 2160 | 14160 | REJECTED duplicate of run of 01 |
| 03_missing_fields | Sharma | *(none)* | *(none)* | *(none)* | Sticky notes pack · 100×80 | 8000 | 1440 | 9440 | NEEDS_REVIEW missing number, date |
| 04_freight_extra | Greenleaf | GL/889 | 2026-11-24 | PO-1004 | Warehouse storage - Nov 1×40000; Last-mile delivery 200×100; Freight charges 1×1800 | 61800 | 11124 | 72924 | NEEDS_REVIEW unexpected line (+₹1,800, 3.0%) |
| 04b_rounding | Greenleaf | GL/874 | 2026-11-10 | PO-1003 | Pallet storage - Oct 1×25450 | 25450 | 4581 | 30031 | APPROVED within tolerance (+₹450, 1.8%) |
| 05a_split | TechNova | TN/1158 | 2026-11-15 | PO-1002 | Office chair ergonomic mesh 30×4000 | 120000 | 21600 | 141600 | APPROVED, ₹80,000 left |
| 05b_split | TechNova | TN/1172 | 2026-11-22 | PO-1002 | chair 20×4000 | 80000 | 14400 | 94400 | APPROVED, PO fully billed |
| 05c_split | TechNova | TN/1189 | 2026-11-26 | PO-1002 | chair 10×4000 | 40000 | 7200 | 47200 | REJECTED PO-1002 already fully billed |
| 06_unknown_vendor | Bright Star Traders (07AAHFB3321L1Z9) | BST/077 | 2026-11-25 | *(none)* | Packaging cartons 400×70 | 28000 | 5040 | 33040 | BLOCKED vendor not in approved list |
| 07_no_po | Sharma | SOS/24-25/0430 | 2026-11-27 | *(none)* | Desk organiser set 50×370 | 18500 | 3330 | 21830 | NEEDS_REVIEW likely PO-1006 |
| 08_scanned (**scanned**) | Sharma | SOS/24-25/0419 | 2026-11-21 | PO-1005 | Whiteboard markers (box) 100×100 | 10000 | 1800 | 11800 | APPROVED (read via image) |
| 09_blocked_vendor (optional) | QuickPrint | QP/552 | 2026-11-23 | *(none)* | Flyers printing 1000×5 | 5000 | 900 | 5900 | BLOCKED vendor blocked |
| 10_bad_math | TechNova | TN/1204 | 2026-11-28 | *(none)* | Laptop stand 30×1000; Wireless keyboard 15×1000 (lines = 45000) | **printed 47000** | 8460 | 55460 | NEEDS_REVIEW lines don't add up (₹2,000 gap) |

"Scanned" = generate normally, then convert to image-only PDF with PyMuPDF (render each page at ~110 dpi
grayscale, insert as image into a new PDF). pdfplumber must return ~0 characters for it.

**Demo order** (after Reset): 01, 08, 04b, 04, 05a, 05b, 05c, 02, 06, 07, 10, 03.
Expected dashboard afterwards: processed 12 · approved 5 · needs review 4 · rejected 2 · blocked 1 ·
approved value ₹2,91,991 (Σ totals of approved). PO bars: PO-1001 12,000/12,000 fully billed;
PO-1002 2,00,000/2,00,000 fully billed (2 invoices); PO-1003 25,450/25,000 fully billed (+₹450 in
tolerance); PO-1004 0/60,000 with ₹61,800 pending review; PO-1005 10,000/30,000 (₹20,000 open);
PO-1006 0/18,500 with ₹18,500 pending review.

## 7. Extraction (AI provider: Gemini or Claude)

- reader: pdfplumber text; count non-whitespace chars; if < MIN_CHARS_PER_PAGE × pages → scanned →
  PyMuPDF `page.get_pixmap(dpi=200).tobytes("png")` per page.
- extractor: `extract(doc, file_hash)` → cache check → call the provider chosen by AI_PROVIDER → validate → cache.
  Two small functions, `_extract_gemini()` and `_extract_claude()`, return the same raw dict.
  - Gemini: `google-genai` client, `generate_content` with `response_mime_type="application/json"` and a
    response schema built from the Pydantic model (simplify the schema if the SDK rejects it); text as a
    text part, scanned pages as PNG image parts (`types.Part.from_bytes(data=png, mime_type="image/png")`).
  - Claude: forced tool `record_invoice` (input_schema from the Pydantic model), `tool_choice` set to that
    tool; text block or base64 PNG image blocks.
  - Groq: POST to the OpenAI-compatible chat completions URL with `requests`, `response_format` json_object,
    the JSON shape spelled out in the prompt (built from the Pydantic model); text, or base64 PNG `image_url` parts.
  - On HTTP 429 / quota errors: wait and retry once, then raise ExtractionFailed with a clear message
    ("free-tier rate limit reached, try again in a minute").
- Each header field is `{"value": ..., "confidence": 0-1, "evidence": "text read"}`. Fields: vendor_name,
  vendor_gstin, invoice_number, invoice_date (YYYY-MM-DD), po_number, subtotal, tax_total, total.
  Plus `line_items: [{description, qty, unit_price, amount}]`, `tax_inclusive: bool`, `currency`.
- System prompt rules: copy values exactly as printed; never compute, correct or guess; missing → null
  with confidence 0; amounts as plain numbers; include charges such as freight as line items; do not judge validity.
- Validate with Pydantic. Retry once (2 s) on connection/rate-limit/server errors, then raise ExtractionFailed.
- Cache: `data/extraction_cache/<file_hash>.json`. If USE_EXTRACTION_CACHE and the file exists, load it
  instead of calling the API. Save after every successful call.

## 8. Pipeline

`RunContext` dataclass carries: run_id, file_path, file_hash, source_type, text, images, invoice,
vendor, po, po_source, po_remaining, line_matches, findings. `ctx.add(step_no, code, severity, message, **details)`.
`ctx.has(*needs)` checks: "document", "invoice", "vendor", "po", "po_open" (po set and remaining > 0).

Each step: `fn(ctx, conn) -> (status, message)`. status ∈ passed | warning (added review finding) |
failed (added reject/block finding or couldn't run). The runner: for each step, if `ctx.has(*needs)` is
false → record 'skipped' with a reason; else record 'running', call, record result + duration. Catch
exceptions → step 'failed', run 'error'. Then `decide()` → save in one transaction.

| # | Name | needs | Logic → findings |
|---|---|---|---|
| 1 | Duplicate file check | – | earlier run with same file_hash and decision IN (APPROVED, NEEDS_REVIEW) → DUPLICATE_INVOICE (reject); else NO_DUPLICATE_FILE (info) |
| 2 | Read PDF | – | reader; exception → UNREADABLE_DOCUMENT (review). Message e.g. "Text PDF · 1 page · 1,412 characters" / "Scanned PDF · 1 page · read via image" |
| 3 | AI extraction | document | extractor; failure → EXTRACTION_FAILED (review). Message "12 fields read · average confidence 96%" |
| 4 | Field checks | invoice | vendor_name/gstin (at least one), invoice_number, invoice_date, total missing → one MISSING_REQUIRED_FIELD (review) listing all missing; any present field with confidence < 0.80 → LOW_CONFIDENCE_FIELD (review); date in future or > 180 days old → INVALID_DATE (review) |
| 5 | Math checks | invoice | each line qty×unit_price ≈ amount; Σ lines vs subtotal (±₹1) → LINE_TOTAL_MISMATCH (review) "Line items add up to ₹45,000 but subtotal says ₹47,000 (₹2,000 gap)"; subtotal + tax = total (±₹1) → TAX_MATH_MISMATCH (review) (if tax_inclusive: Σ lines = total); inputs missing → CHECK_SKIPPED (info); all good → MATH_OK (info) |
| 6 | Vendor | invoice | GSTIN exact match → else RapidFuzz token_sort_ratio on cleaned names (lowercase, strip punctuation and pvt/private/ltd/limited/llp/inc/co) ≥ 90; name match but different GSTIN → VENDOR_GSTIN_MISMATCH (review); no match → UNKNOWN_VENDOR (block); status blocked → VENDOR_BLOCKED (block); ok → VENDOR_VERIFIED (info) |
| 7 | Duplicate invoice | invoice, vendor | against same vendor's other runs with decision IN (APPROVED, NEEDS_REVIEW): equal normalised number → DUPLICATE_INVOICE (reject, details.original_run); else same total (±₹1) + dates ≤ 7 days + different number → POSSIBLE_DUPLICATE (review); no number → CHECK_SKIPPED (info) for exact check; else NO_DUPLICATE (info) |
| 8 | PO match | invoice, vendor | PO printed: not found → PO_NOT_FOUND (review); other vendor → PO_VENDOR_MISMATCH (review); status closed or remaining ≤ 0 → PO_CLOSED (reject) "PO-1002 already fully billed"; ok → PO_MATCHED (info). No PO printed → inference (below) |
| 9 | PO reconciliation | invoice, po_open | match each invoice line to a PO line (RapidFuzz ≥ 80); qty > PO qty − qty already billed on approved runs → QTY_EXCEEDS_PO (review); unit price outside tolerance → PRICE_VARIANCE (review); over = subtotal − remaining: over ≤ 0 → fine; within tolerance → WITHIN_TOLERANCE (info); beyond & unmatched lines exist → UNMATCHED_LINE (review) naming line + ₹ + %; beyond otherwise → EXCEEDS_PO_BALANCE (review); total > AUTO_APPROVE_LIMIT → OVER_AUTO_APPROVE_LIMIT (review) |

Helpers (pure functions in `matching.py`, unit-tested):
```python
def normalise_invoice_no(raw):   # "SOS/24-25/0412" and "SOS-24-25-412" → "SOS2425412"
    if not raw: return None
    parts = re.split(r"[^A-Za-z0-9]+", raw.upper())
    return "".join(p.lstrip("0") or "0" for p in parts if p)

def within_tolerance(amount, allowed):
    over = amount - allowed
    if over <= 0: return True
    return over <= TOLERANCE_ABS and over <= allowed * TOLERANCE_PCT
```

**PO inference** (no PO printed): candidates = vendor's open POs with remaining > 0.
score = 0.5 × amount_score + 0.5 × line_score; amount_score = 1 − |subtotal − remaining| / max(subtotal, remaining);
line_score = average over invoice lines of best RapidFuzz similarity/100 to that PO's lines.
Best ≥ 0.90 and ≥ 0.15 ahead of the runner-up → PO_INFERRED (**review**), set po, po_source='inferred',
step 9 still runs. Otherwise PO_NOT_DETERMINABLE (review), listing top candidates; po stays None.
Store inferred po_number on the run (that's why PO-1006 shows "pending review").

**Decision** (`decision.py`): RANK info 0, review 1, reject 2, block 3 → APPROVED / NEEDS_REVIEW /
REJECTED / BLOCKED (worst wins). Headline: the most severe finding (ties → earliest step); for APPROVED,
the latest-step info finding (e.g. "Matches PO-1001", "Within tolerance (+₹450, 1.8%)",
"Partial billing · ₹80,000 left on PO", "PO-1002 now fully billed"). `next_step` from a template dict
keyed by headline code (e.g. UNMATCHED_LINE → "Confirm with procurement whether freight was agreed,
then approve, or ask the vendor for a revised invoice."; UNKNOWN_VENDOR → "Route to vendor onboarding. Do not pay.").
Summary lists the info checks: "Also checked: vendor verified by GSTIN · no duplicate · math correct · PO-1004 open".
Messages always include real numbers (₹ with Indian grouping, e.g. ₹2,91,991, and %).

## 9. API (FastAPI)

- `POST /runs` (multipart `file`) → reject non-PDF (must start with `%PDF`, max 5 MB) → save to uploads,
  hash, INSERT run → background pipeline → `202 {"run_id"}`
- `GET /runs/{id}` → run + steps + findings + invoice_lines (+ PO line comparison) as JSON; 404 if missing
- `GET /runs?decision=` → recent runs (LEFT JOIN vendors; show vendor_name if unmatched), newest first
- `GET /runs/{id}/file` → original PDF bytes; `GET /runs/{id}/preview.png` → page 1 rendered (PyMuPDF)
- `GET /dashboard` → counts per decision, processed, approved_value
- `GET /pos` → per PO: vendor, total, approved, pending_review, remaining, approved_invoices, label
- `GET /demo/invoices` → list of demo PDF names; `POST /demo/run/{name}` → same as upload, from data/demo_invoices
- `POST /demo/reset` → only if APP_ENV=demo: one transaction deleting children→parents, reset sqlite_sequence,
  reseed CSVs; delete files in uploads/. Keep extraction_cache.
- `GET /config` → tolerance/limits for the sidebar
- If API_TOKEN is set, every route requires header `X-API-Token`.
- STRETCH `POST /runs/{id}/review {action: approve|reject, note (min 5 chars)}` → BEGIN IMMEDIATE, must be
  NEEDS_REVIEW, re-check PO remaining for approve, insert review_actions, update runs.decision (keep auto_decision).

## 10. UI (Streamlit), match the mockups in docs/

Wide layout. Dark navy sidebar ("InvoiceIQ · PDF to decision"; nav: Process invoice, Dashboard, Run detail;
footer: "Tolerance 2% / ₹5,000 · Auto-approve limit ₹2,00,000" and a **Reset demo data** button with confirmation).
Accent indigo #4F46E5. Status colours: approved green, needs review amber, rejected red, blocked dark slate.
Light custom CSS via `st.markdown(unsafe_allow_html=True)` is fine. Keep it tidy, not fancy.
`API_URL` from env var (default http://localhost:8000); send `X-API-Token` if `API_TOKEN` env var is set.
If the backend doesn't answer, show "Waking up the server, this can take ~30 seconds…" and retry.

1. **Process invoice**: file uploader (PDF) + "Or run a demo invoice" selectbox + Run button. Store
   `run_id` in `st.session_state`. Left: live stepper (9 rows: ✓ passed, ! warning, ✗ failed, – skipped,
   spinner running; message + duration), redrawn every 0.5 s in an `st.empty()` until status done/error.
   Right: decision card (badge, headline, summary, "Also checked…", next step, "Open run details →") and
   invoice preview (vendor, number, date, PO, lines; unmatched lines highlighted; totals).
2. **Dashboard**: 6 tiles (Processed, Approved, Needs review, Rejected, Blocked, Approved value); filter
   pills; recent runs table (Time, File, Vendor, Invoice no., Amount, Status badge, Reason); clicking a
   file opens Run detail (session_state + `st.switch_page`); PO balances panel with progress bars
   (green approved, amber note for pending review).
3. **Run detail**: header (badge, headline, "GL/889 · Greenleaf Logistics · ₹72,924 · PO-1004 (stated on
   invoice)", time), next-step box, tabs: Why (findings sorted severity then step), Extracted fields
   (value, confidence bar, evidence), PO match (invoice line vs PO line, variance ₹ and %), Audit trail
   (steps with durations). Right column: original invoice image. STRETCH: note + Approve/Reject.

## 11. Testing

pytest, offline, using the extraction cache. Fixture: temp DB via monkeypatched DB_PATH, schema + seed.
Unit tests for matching helpers and decide(); scenario test running the 12 demo files in demo order and
asserting each decision plus the dashboard numbers in section 6.
