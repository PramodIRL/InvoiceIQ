# InvoiceIQ: invoice processing, from PDF to decision

InvoiceIQ reads a vendor invoice PDF (text or scanned), checks it against vendors and purchase orders,
and decides: **APPROVED**, **NEEDS REVIEW**, **REJECTED** or **BLOCKED**, with the reasons and a next step.
Core principle: **AI reads, rules decide.** The AI only extracts fields; plain Python rules make every decision.

## Live demo

**▶ https://invoiceiq-pramodirl.streamlit.app**

- Backend API: https://invoiceiq-api-rgs4.onrender.com (interactive docs at
  [/docs](https://invoiceiq-api-rgs4.onrender.com/docs); other routes need the API token)
- Free hosting: if the demo has been idle, the first request can take about a minute while the backend
  wakes up. Data resets on every restart, so click **Reset demo data**, then follow the [demo order](#demo-order).
- Please don't upload real invoices: the demo is public.

## Architecture

```
 Browser
   │
   ▼
 Streamlit UI (frontend/, port 8501)          Process invoice · Dashboard · Run detail
   │   HTTP + JSON only (frontend/api_client.py), polls GET /runs/{id} every 0.5 s
   ▼
 FastAPI backend (backend/main.py, port 8000)
   │   POST /runs → 202 {"run_id"} at once; the pipeline runs as a background task
   ▼
 Pipeline (backend/pipeline/)
   1 Duplicate file  2 Read PDF  3 AI extraction  4 Field checks  5 Math
   6 Vendor  7 Duplicate invoice  8 PO match  9 PO reconciliation  →  decide()
   │                     │
   │                     └─ extractor.py ──► Gemini, Groq (free tiers) or Claude
   │                                         cached in data/extraction_cache/<hash>.json
   ▼
 SQLite (data/invoiceiq.db) via backend/repository.py (all SQL lives there)
```

## Setup

Python 3.11 or newer.

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Open `.env` and fill in at least:

```
AI_PROVIDER=gemini
GEMINI_API_KEY=<your key from aistudio.google.com>
APP_ENV=demo
USE_EXTRACTION_CACHE=1
```

Or `AI_PROVIDER=groq` with `GROQ_API_KEY` (free tier at console.groq.com; default model `qwen/qwen3.8-27b`,
which can read scanned pages), or `AI_PROVIDER=claude` with `ANTHROPIC_API_KEY`. The default Gemini model is
`gemini-3.5-flash`; set `GEMINI_MODEL` / `GROQ_MODEL` to change a model. Never commit `.env`: it is in `.gitignore`.

The 13 demo invoices are already extracted in `data/extraction_cache/`, so the demo and the tests
work **without a key and without internet**. A key is only needed for new PDFs.

## Run it (two terminals)

Terminal 1, backend:

```bash
source .venv/bin/activate && uvicorn backend.main:app --reload --port 8000
```

Terminal 2, frontend:

```bash
source .venv/bin/activate && streamlit run frontend/app.py
```

Open http://localhost:8501 (API docs: http://localhost:8000/docs).
Open the main URL first after starting Streamlit; deep links like `/Dashboard` work after that.

Other useful commands:

| Command | What it does |
|---|---|
| `python -m scripts.run_demo` | Reset the DB and run all 12 demo invoices; prints decisions, dashboard and PO balances |
| `python -m scripts.try_extract data/demo_invoices/01_normal.pdf` | Extract one PDF and print the JSON |
| `python -m scripts.extract_all` | Extract every demo PDF once (skips cached files) |
| `python -m scripts.generate_invoices` | Rebuild the demo PDFs (byte-identical, so the cache stays valid) |
| `python -m backend.seed` | Reset the database to the seed vendors and POs |

## Tests

```bash
python -m pytest -q
```

Tests are fully offline: a temporary database, the extraction cache, and a guard that fails any test
that tries to call the AI. They cover the matching helpers, decision precedence, field and math
checks, three end-to-end scenarios (split billing, disguised duplicate, the full demo with dashboard
totals) and the API (202 upload, 400 non-PDF, 404, API token).

## Demo order

Click **Reset demo data** first, then run, in this order:
01 → 08 → 04b → 04 → 05a → 05b → 05c → 02 → 06 → 07 → 10 → 03.

Expected dashboard: processed 12 · approved 5 · needs review 4 · rejected 2 · blocked 1 ·
approved value ₹2,91,991. PO-1004 shows ₹61,800 pending review; PO-1006 shows ₹18,500 pending review.

## The 4 edge cases

| Edge case | Invoices | Expected outcome |
|---|---|---|
| **Duplicate** | 01, then 02 (a scan of the same invoice, numbered `SOS-24-25-412` instead of `SOS/24-25/0412`) | 01 APPROVED; 02 **REJECTED**: the numbers match after normalising, and the finding links run #1 |
| **Split invoices** | 05a, 05b, 05c on PO-1002 (₹2,00,000) | 05a APPROVED (₹80,000 left), 05b APPROVED (PO fully billed), 05c **REJECTED** "PO-1002 already fully billed" |
| **Amount mismatch** | 04b (+₹450) vs 04 (+₹1,800 freight line) | 04b **APPROVED** within tolerance (+₹450, 1.8%); 04 **NEEDS REVIEW**: freight is not on PO-1004, ₹1,800 (3.0%) over |
| **Poor or missing data** | 08 (scanned), 07 (no PO), 10 (bad math), 03 (no number/date), 06 (unknown vendor) | 08 APPROVED, read from the image; 07 NEEDS REVIEW, likely PO-1006; 10 NEEDS REVIEW, ₹2,000 gap; 03 NEEDS REVIEW, missing invoice number and date; 06 **BLOCKED**, vendor not in the approved list |

## Assumptions

- PO amounts are **pre-tax**; invoices are matched on the subtotal, and the tax maths is checked separately.
- Tolerance: an invoice may exceed the PO balance by at most **2% AND ₹5,000** (both must hold).
- Auto-approve limit: invoice **total above ₹2,00,000** always goes to review.
- A PO **inferred** from the vendor's open POs (none printed) always needs human review.
- Only **approved** invoices use up a PO; amounts in review are shown separately, never subtracted.
- Currency is **INR** with **18% GST** (CGST 9% + SGST 9% on the demo invoices).
- Vendors, POs, invoices and **GSTINs are made up** for the demo.
- The AI runs on a **free tier**; every result is cached by file hash, so each invoice is read once.

## Free deployment (Render + Streamlit Community Cloud)

- **Backend on Render** (free web service): build `pip install -r requirements.txt`, start `./start.sh`,
  health check `/health`. `render.yaml` holds the same settings for **New → Blueprint**.
  Python comes from `.python-version` (3.11.15).
- **Frontend on Streamlit Community Cloud:** main file `frontend/app.py`, Python 3.11 chosen under
  *Advanced settings*, and these secrets (TOML):
  `API_URL = "https://<your-render-url>"` and `API_TOKEN = "<same token as on Render>"`.
  Root-level secrets become environment variables, which is where the frontend reads them.
- Secrets (`GEMINI_API_KEY`, `API_TOKEN`) are typed into each host's dashboard. They are never in the repo.

Limitations of the free public demo:

- **It sleeps.** The free Render service stops after a while without traffic; the first request can take
  about a minute while it wakes up (the UI shows "Waking up the server…").
- **Data resets on every restart.** There is no persistent disk: `start.sh` reseeds the database, so all
  runs disappear when the service restarts, redeploys or wakes up.
- **Uploaded PDFs are temporary** and are deleted on restart or by *Reset demo data*.
- **Do not upload real invoices** to the public demo: anyone with the link can see every run.
- New (non-demo) PDFs call the AI with the owner's key; keep that account on the free tier or set a spending limit.

## Limitations and next steps

- **Reviewer actions** (approve/reject with a note) are designed (`review_actions` table) but not built.
- **Intake** is upload only; email intake (a forwarding address or the Gmail API) is the natural next step.
- **Three-way match** with goods receipt notes (GRN), multi-currency, TDS and IGST are out of scope.
- **ERP posting** (Tally, SAP) of approved invoices is not built.
- **Scale:** SQLite and FastAPI background tasks suit a demo; production would use Postgres and a job queue.
- **Security:** one shared API token; production would add user logins and roles.
- **Free-tier AI** can be rate-limited or overloaded (HTTP 429/503); the app retries once, then asks you to try again.
- The vendor and PO lists are CSV seed data; a real deployment would sync them from the ERP.
