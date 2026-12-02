# InvoiceIQ

**Upload a vendor invoice PDF. Get a payment decision, with the reasons, in seconds.**

InvoiceIQ checks every invoice the way a careful accounts-payable clerk would: is the vendor approved,
have we seen this invoice before, do the numbers add up, and does it match what we agreed to buy?
Then it decides **Approved**, **Needs review**, **Rejected** or **Blocked**, and shows exactly why.

### ▶ [Try the live demo](https://invoiceiq-pramodirl.streamlit.app)
### ▶ [Watch the demo video](https://youtu.be/oMQH9hSWPNg)


![InvoiceIQ dashboard: 12 invoices processed, with decisions, reasons and purchase-order balances](docs/screenshots/dashboard.png)

> The demo runs on free hosting. If nobody has used it for a while, the first click can take about a
> minute while the server wakes up. Please don't upload real invoices: the demo is public.

---

## Contents

1. [The problem](#the-problem)
2. [How it works](#how-it-works)
3. [The four decisions](#the-four-decisions)
4. [Try the demo](#try-the-demo)
5. [Run it on your computer](#run-it-on-your-computer)
6. [Under the hood](#under-the-hood)
7. [Key design decisions](#key-design-decisions)
8. [Assumptions](#assumptions)
9. [Deployment](#deployment)
10. [Limitations and what's next](#limitations-and-whats-next)

---

## The problem

A company buys from vendors using **purchase orders (POs)**: "we'll buy 50 chairs at ₹4,000 each".
Later the vendor sends an **invoice**: "please pay us for what we delivered". Before paying, someone in
Accounts Payable has to check it. Done by hand, that's slow, and it's where expensive mistakes happen:

- **paying the same invoice twice** (a resend, a reformatted number),
- **paying a vendor nobody approved**,
- **paying more than the PO allows** (extra charges, a PO that's already used up).

InvoiceIQ automates those checks, and keeps a person in the loop whenever something needs judgement.

## How it works

```
  📄 Invoice PDF
       │
       ▼
  1. Read the PDF ─────────── text PDF, or a scan turned into an image
       │
       ▼
  2. AI extracts the fields ─ vendor, GSTIN, invoice no., date, PO, lines, totals
       │                      (each with a confidence score and the exact text it read)
       ▼
  3. Python rules check it ── duplicates · required fields · arithmetic · vendor
       │                      · purchase order · remaining balance · tolerance
       ▼
  ✅ Decision + reasons + the next step to take
```

**The core idea: AI reads, rules decide.** The AI is only used to *read* the invoice, because it handles
any layout and even scanned images. Every *decision* is made by plain, tested Python rules, so the same
invoice always gets the same answer, and every answer can be explained to an auditor.

You watch all **9 checks** run live, one by one, and every result is saved, so you can open any past
invoice and see exactly why it got its decision:

![Run detail: why an invoice with an unexpected freight charge needs review, with the original invoice beside it](docs/screenshots/run_detail.png)

## The four decisions

| Decision | Meaning | Example |
|---|---|---|
| 🟢 **Approved** | Everything checks out. Safe to pay; the PO's balance goes down. | The invoice matches its PO exactly. |
| 🟠 **Needs review** | Something a person should look at. It may be fine. | An extra ₹1,800 freight charge that isn't on the PO. |
| 🔴 **Rejected** | Must not be paid as it is. | A duplicate, or the PO has no money left. |
| ⚫ **Blocked** | We can't deal with this vendor at all. | The vendor isn't on the approved list. |

If several problems are found, the most serious one wins (Blocked → Rejected → Needs review), and all of
them are listed.

## Try the demo

Open the [live demo](https://invoiceiq-pramodirl.streamlit.app), click **Reset demo data** in the
sidebar, then run the demo invoices from the dropdown in this order:

**01 → 08 → 04b → 04 → 05a → 05b → 05c → 02 → 06 → 07 → 10 → 03**

Each one shows a different situation:

| Situation | Invoices | What happens |
|---|---|---|
| **Normal invoice** | 01 | ✅ Approved: matches PO-1001 exactly. |
| **Scanned invoice** | 08 | ✅ Approved: no text in the PDF, so the AI reads the page image. |
| **Small difference** | 04b | ✅ Approved: ₹450 (1.8%) over the PO, inside the tolerance. |
| **Unexpected charge** | 04 | 🟠 Needs review: a ₹1,800 freight line isn't on the PO (3.0% over). |
| **One PO, three invoices** | 05a, 05b, 05c | ✅ ₹80,000 left · ✅ PO now fully billed · 🔴 Rejected: nothing left to bill. |
| **Disguised duplicate** | 02 | 🔴 Rejected: a scanned resend of 01 with the number reformatted (`SOS-24-25-412` vs `SOS/24-25/0412`). |
| **Unknown vendor** | 06 | ⚫ Blocked: "Bright Star Traders" isn't an approved vendor. |
| **No PO number** | 07 | 🟠 Needs review: the system suggests PO-1006 as the likely match, and a person confirms. |
| **Numbers don't add up** | 10 | 🟠 Needs review: lines total ₹45,000 but the invoice says ₹47,000. |
| **Missing details** | 03 | 🟠 Needs review: no invoice number or date. |

When you're done, the dashboard shows **12 processed · 5 approved · 4 need review · 2 rejected ·
1 blocked · ₹2,91,991 approved**, and the PO balances update to match.

## Run it on your computer

You need **Python 3.11 or newer**.

**1. Install**

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

**2. Add an AI key (optional for the demo)**

The 13 demo invoices are already read and cached in `data/extraction_cache/`, so **the demo and all tests
work without any key and without internet**. To read *new* invoices, open `.env` and set one provider:

| Provider | Settings in `.env` | Free key from |
|---|---|---|
| Gemini (default) | `AI_PROVIDER=gemini` · `GEMINI_API_KEY=…` | aistudio.google.com |
| Groq | `AI_PROVIDER=groq` · `GROQ_API_KEY=…` | console.groq.com |
| Claude | `AI_PROVIDER=claude` · `ANTHROPIC_API_KEY=…` | console.anthropic.com |

Never commit `.env`: it's already in `.gitignore`.

**3. Start it (two terminals)**

```bash
source .venv/bin/activate && uvicorn backend.main:app --reload --port 8000
```

```bash
source .venv/bin/activate && streamlit run frontend/app.py
```

Then open **http://localhost:8501**. The API has interactive docs at http://localhost:8000/docs.

**Handy commands**

| Command | What it does |
|---|---|
| `python -m scripts.run_demo` | Resets the data and runs all 12 demo invoices, printing each decision |
| `python -m scripts.try_extract data/demo_invoices/01_normal.pdf` | Shows what the AI reads from one PDF |
| `python -m pytest -q` | Runs the 35 automated tests (fully offline) |
| `python -m backend.seed` | Resets the database to the starting vendors and POs |

## Under the hood

```
 Browser
   │
   ▼
 Streamlit app  (frontend/)          the three screens: Process invoice · Dashboard · Run detail
   │  HTTP + JSON, checks progress every 0.5 s
   ▼
 FastAPI backend  (backend/main.py)  answers at once with a run id, then works in the background
   │
   ▼
 9-step pipeline  (backend/pipeline/)
   │     └── AI extraction ──► Gemini, Groq or Claude (results cached by file fingerprint)
   ▼
 SQLite database  (backend/repository.py holds all the SQL)
```

| Part | Built with | Why |
|---|---|---|
| Screens | Streamlit | Clean web UI written in Python |
| API | FastAPI + Uvicorn | A real backend boundary: runs keep going even if the browser closes, and the AI key never leaves the server |
| Reading PDFs | pdfplumber, PyMuPDF | Text from normal PDFs; page images for scans |
| AI extraction | Gemini / Groq / Claude | Reads any invoice layout, including scans |
| Matching | RapidFuzz | Tolerant matching of vendor names and line descriptions |
| Validation | Pydantic | Checks the AI's answer has the right shape before it's used |
| Data | SQLite | One file, no server to run |
| Tests | pytest | 35 offline tests, including all 12 demo scenarios |

**Project layout**

```
backend/            API, database access, settings
  pipeline/         the 9 checks, the decision, PDF reading and AI extraction
frontend/           the Streamlit screens
data/               starting vendors and POs (CSV), demo invoices, AI cache
scripts/            demo and maintenance commands
tests/              automated tests
docs/               process map, UI mockups, screenshots
```

## Key design decisions

- **The AI never decides.** An AI model's judgement isn't repeatable or auditable, so it only extracts
  fields. If it's unsure (confidence below 80%), the invoice goes to review.
- **PO balances are calculated, never stored.** The remaining balance is always worked out from approved
  invoices, so it can't drift out of sync. Invoices waiting for review don't use up a PO.
- **Duplicates are caught even when disguised.** Invoice numbers are normalised before comparing, so
  `SOS/24-25/0412` and `SOS-24-25-412` are recognised as the same invoice.
- **A guessed PO always needs a person.** When no PO is printed, the system suggests the most likely one,
  but a wrong guess would spend the wrong budget, so a human confirms it.
- **One invoice is processed at a time.** Two invoices for the same PO can't both be approved past its limit.
- **Every step is recorded.** Each check, its result and its timing are saved, giving a full audit trail.

## Assumptions

- PO amounts are **before tax**. Invoices are matched on their subtotal, and the tax is checked separately.
- **Tolerance:** an invoice may be over its PO by at most **2% and at most ₹5,000** (both must hold).
- Invoices with a total **above ₹2,00,000** always go to review.
- Currency is **INR** with **18% GST**.
- All vendors, POs, invoices and GSTINs are **made up** for the demo.

## Deployment

The live demo runs on two free services, both deployed from this repository:

- **Backend** on Render: `start.sh` loads the starting data, then starts the API. Settings are in
  `render.yaml`; secrets (AI key, API token) are entered in Render's dashboard, never in the code.
- **Frontend** on Streamlit Community Cloud: `frontend/app.py`, with the backend address and the shared
  API token stored as Streamlit secrets.

Because the hosting is free: the backend **sleeps** when idle (the first request then takes about a
minute), and **data resets** whenever it restarts. That's fine for a demo, and the app always starts
from a clean, known state.

## Limitations and what's next

| Today | Next step |
|---|---|
| Invoices are uploaded by hand | Read them straight from an email inbox |
| One shared API token, no logins | User accounts, roles, and who-approved-what |
| Reviewers can't approve or reject in the app | A review queue with approve / reject and notes |
| Free hosting: data resets on restart | A permanent database (e.g. Postgres) and file storage |
| Invoice ↔ PO check only | Three-way match with goods receipts |
| INR only, GST checked by arithmetic | Multi-currency, GST rate rules, TDS |
| Vendors and POs come from CSV files | Sync them from the company's ERP (Tally, SAP) |
