# PS-1 · Invoice Processing — Process Map

> Step 1 of the guide: map the process on paper before building anything.
> This file is the spec. Every stage, decision point, rule and edge case is defined here first.

---

## 0. One-line summary

**Input:** a vendor invoice PDF (clean or scanned).
**Output:** a decision (APPROVE / REVIEW / REJECT) plus the reasons for it, with every step of the run visible.

**Core design principle:** *AI reads, rules decide.*
- The LLM handles the messy part: reading invoices in any layout, scanned or digital.
- Deterministic code makes the decision. Finance needs decisions that are auditable and repeatable, and an LLM's judgement is neither.

---

## 1. Assumptions (note these down for the interview)

| # | Assumption | Why |
|---|---|---|
| A1 | Currency is INR and tax is GST (CGST+SGST or IGST) | Realistic Indian mid-size company |
| A2 | PO amounts are stored **pre-tax**; we match on subtotal, then verify the tax math separately | Tax is shown differently across vendors; the subtotal is the stable thing to compare |
| A3 | Tolerance: auto-approve if variance is **≤ 2% AND ≤ ₹5,000** | Percent-only lets big invoices drift by a lot; absolute-only is too strict on small ones |
| A4 | One invoice maps to **one** PO; one PO can have **many** invoices (partial billing) | The most common real-world pattern |
| A5 | Unknown vendors are rejected and routed to vendor onboarding | Paying a vendor nobody has vetted is a fraud risk |
| A6 | Invoices arrive by upload (email intake is out of scope; noted as a next step) | Keeps the demo reliable |
| A7 | A PO's "billed so far" balance only changes when an invoice is **APPROVED** | Invoices under review or rejected mustn't use up the PO |

---

## 2. The process, end to end

```mermaid
flowchart TD
    A[Upload invoice PDF] --> B[1. Intake<br/>store file, create run, file hash]
    B --> C[2. Read<br/>text PDF or scanned image?]
    C --> D[3. Extract<br/>LLM → structured JSON + confidence]
    D --> E[4. Validate<br/>required fields, math, dates]
    E --> F[5. Vendor match<br/>GSTIN, then fuzzy name]
    F --> G[6. PO match<br/>explicit PO no. or infer]
    G --> H[7. Duplicate check<br/>exact, normalised, fuzzy]
    H --> I[8. Reconcile<br/>lines + amounts vs PO balance]
    I --> J{9. Decide<br/>rules in priority order}
    J -->|all clear| K[APPROVE<br/>update PO billed amount]
    J -->|needs a human| L[REVIEW<br/>specific reason + what to check]
    J -->|must not pay| M[REJECT<br/>reason code]
```

Every stage **always runs and logs** (except intake/read failures). Stages record findings; **only stage 9 decides.** This means the reviewer sees every problem at once, not just the first one.

---

## 3. Stage-by-stage

Each stage writes one row to `run_steps` with status `running → passed | warning | failed`, a one-line message, and a details JSON. That's what powers the live run view.

### Stage 1 · Intake
- **In:** uploaded PDF
- **Does:** save the file to storage, create a `runs` row (status `processing`), compute a SHA-256 hash of the file
- **Out:** `run_id`, `file_url`, `file_hash`
- **Finding:** an identical file hash already processed → `EXACT_FILE_RESUBMITTED` (feeds the duplicate check)

### Stage 2 · Read
- **In:** PDF
- **Does:** extract text with `pdfplumber`. If there are fewer than ~50 meaningful characters per page, treat it as **scanned** and render the pages to PNG (PyMuPDF)
- **Out:** `source_type: "digital" | "scanned"`, text and/or page images
- **Fail:** the file is corrupt or unreadable → run ends as REVIEW (`UNREADABLE_DOCUMENT`)

### Stage 3 · Extract (LLM)
- **In:** text or images
- **Does:** one LLM call with a strict JSON schema. For each field, return the **value, a confidence score (0–1), and the source snippet** it was read from
- **Out:**
```json
{
  "vendor_name": {"value": "Sharma Office Supplies", "confidence": 0.98, "evidence": "Sharma Office Supplies Pvt Ltd"},
  "vendor_gstin": {"value": "27AABCS1234F1Z5", "confidence": 0.95},
  "invoice_number": {"value": "SOS/24-25/0412", "confidence": 0.97},
  "invoice_date": {"value": "2026-11-20", "confidence": 0.96},
  "po_number": {"value": "PO-1001", "confidence": 0.93},
  "line_items": [
    {"description": "A4 Notebook 200pg", "qty": 200, "unit_price": 60.0, "amount": 12000.0}
  ],
  "subtotal": {"value": 12000.0, "confidence": 0.97},
  "tax_total": {"value": 2160.0, "confidence": 0.95},
  "tax_inclusive": false,
  "total": {"value": 14160.0, "confidence": 0.98},
  "currency": "INR"
}
```
- **Rule:** the LLM only *extracts*. It never decides anything and never fills in a value it can't see; a missing value comes back as `null`.

### Stage 4 · Validate
| Check | Rule | Finding if it fails |
|---|---|---|
| Required fields | vendor name, invoice number, invoice date, total are present | `MISSING_REQUIRED_FIELD` |
| Confidence | every required field has confidence ≥ 0.80 | `LOW_CONFIDENCE_FIELD` |
| Line math | Σ line amounts = subtotal (±₹1) | `LINE_TOTAL_MISMATCH` |
| Tax math | subtotal + tax = total (±₹1), or total already includes tax | `TAX_MATH_MISMATCH` |
| Date sanity | not in the future, not older than 180 days | `INVALID_DATE` |

### Stage 5 · Vendor match
1. Exact GSTIN match → done (strongest)
2. Otherwise, fuzzy name match (`rapidfuzz`, score ≥ 90 after removing "Pvt Ltd", "LLP", punctuation, case)
3. Check vendor status

| Result | Finding |
|---|---|
| No match | `UNKNOWN_VENDOR` |
| Vendor status = blocked | `VENDOR_BLOCKED` |
| Name matches but GSTIN differs from the one on file | `VENDOR_GSTIN_MISMATCH` (possible fraud signal) |

### Stage 6 · PO match
**Path A: PO number on the invoice**
- Look it up. Not found → `PO_NOT_FOUND`
- The PO belongs to a different vendor → `PO_VENDOR_MISMATCH`
- PO status is closed or fully billed → `PO_CLOSED`

**Path B: no PO number (inferred)**
- Candidates = open POs for this vendor
- Score each one: amount closeness to the remaining balance (50%) + line-item description/qty overlap (50%)
- Best score ≥ 0.90 and clearly ahead of the runner-up (gap ≥ 0.15) → use it, finding `PO_INFERRED` (info, with the score shown)
- Otherwise → `PO_NOT_DETERMINABLE` (list the top candidates for the reviewer)

### Stage 7 · Duplicate check
| Level | Rule | Finding |
|---|---|---|
| Exact | same vendor + same invoice number | `DUPLICATE_INVOICE` |
| Normalised | same vendor + same invoice number after stripping spaces, `-`, `/` and leading zeros (`INV-0041` = `INV41`) | `DUPLICATE_INVOICE` |
| Exact file | same file hash as an earlier run | `DUPLICATE_INVOICE` |
| Fuzzy | same vendor + same total + dates within 7 days, different number | `POSSIBLE_DUPLICATE` |

Only invoices that ended as APPROVE or REVIEW count as "seen" (a rejected invoice can be fixed and resent).

### Stage 8 · Reconcile against the PO
- **Remaining balance** = PO total − Σ approved invoices against it
- **Header check:** invoice subtotal vs. remaining balance
  - subtotal > remaining balance → `EXCEEDS_PO_BALANCE`
- **Line check** (each invoice line matched to a PO line by description similarity):
  - unit price differs from the PO price → variance; within tolerance (A3) is fine, beyond it → `PRICE_VARIANCE`
  - qty > PO qty still unbilled → `QTY_EXCEEDS_PO`
  - line not on the PO at all (e.g. freight) → `UNPLANNED_LINE_ITEM`
- **Out:** a variance table (invoice vs. PO, per line, in ₹ and %), shown in the UI

### Stage 9 · Decide
Rules are evaluated in priority order. **REJECT outranks REVIEW, which outranks APPROVE.** All findings are reported, and the decision comes from the most severe one.

| Priority | Outcome | Triggered by |
|---|---|---|
| 1 | **REJECT** | `DUPLICATE_INVOICE`, `UNKNOWN_VENDOR`, `VENDOR_BLOCKED`, `PO_CLOSED` |
| 2 | **REVIEW** | `MISSING_REQUIRED_FIELD`, `LOW_CONFIDENCE_FIELD`, `LINE_TOTAL_MISMATCH`, `TAX_MATH_MISMATCH`, `INVALID_DATE`, `VENDOR_GSTIN_MISMATCH`, `PO_NOT_FOUND`, `PO_VENDOR_MISMATCH`, `PO_NOT_DETERMINABLE`, `POSSIBLE_DUPLICATE`, `EXCEEDS_PO_BALANCE`, `PRICE_VARIANCE`, `QTY_EXCEEDS_PO`, `UNPLANNED_LINE_ITEM`, `UNREADABLE_DOCUMENT` |
| 3 | **APPROVE** | no REJECT/REVIEW findings (info findings like `PO_INFERRED` or "within tolerance" are allowed) |

**On APPROVE:** add the invoice subtotal to the PO's `billed_amount`. If the PO is now fully billed, set its status to `fully_billed`.

**Decision output:**
```json
{
  "decision": "REVIEW",
  "summary": "Invoice is ₹1,800 (3.0%) above PO-1004 because of a freight line not on the PO.",
  "findings": [
    {"code": "UNPLANNED_LINE_ITEM", "severity": "review", "message": "Line 'Freight charges' (₹1,800) is not on PO-1004."},
    {"code": "VENDOR_MATCHED", "severity": "info", "message": "Matched Greenleaf Logistics by GSTIN."}
  ],
  "next_action": "Confirm with Procurement whether freight was agreed; approve or ask the vendor for a revised invoice.",
  "matched_vendor_id": "V003",
  "matched_po": "PO-1004"
}
```
`summary` and `next_action` can be written by the LLM **from the findings** (it's turning facts into plain English, not making the decision). There's a template fallback if the LLM call fails.

---

## 4. Data model (Supabase / Postgres)

```
vendors          (id, name, gstin, status[approved|blocked], created_at)
purchase_orders  (id, po_number, vendor_id, total_amount, billed_amount, status[open|fully_billed|closed], created_at)
po_lines         (id, po_id, description, qty, unit_price, amount)
invoices         (id, run_id, vendor_id, po_id, invoice_number, invoice_number_norm, invoice_date,
                  subtotal, tax_total, total, file_hash, decision, created_at)
invoice_lines    (id, invoice_id, description, qty, unit_price, amount, matched_po_line_id)
runs             (id, file_name, file_url, status[processing|done|error], decision, summary,
                  findings jsonb, extracted jsonb, started_at, finished_at)
run_steps        (id, run_id, step_no, step_name, status[pending|running|passed|warning|failed],
                  message, details jsonb, started_at, finished_at)
```

---

## 5. Edge cases (the 4 we'll build)

Each one makes the process behave differently from the happy path, for a real-world reason.

### EC1 · One PO split across three invoices (shows the system remembers state)
- **PO-1002** (TechNova): 50 office chairs @ ₹4,000 = ₹2,00,000
- Invoice A: 30 chairs (₹1,20,000) → **APPROVE**, PO balance is now ₹80,000
- Invoice B: 20 chairs (₹80,000) → **APPROVE**, PO is now `fully_billed`
- Invoice C: 10 more chairs (₹40,000) → **REJECT** `PO_CLOSED`
- **Why it matters:** the same kind of invoice gets a different decision depending on history. A naive matcher would approve all three.

### EC2 · Close, but not exact (shows tolerance judgement)
- **PO-1004** (Greenleaf): ₹60,000
- Invoice: ₹60,000 of goods + ₹1,800 "Freight charges" line → **REVIEW** `UNPLANNED_LINE_ITEM` (3% over)
- Contrast: a separate invoice that is ₹450 over (0.75%) from rounding → **APPROVE** with an info note "within tolerance"
- **Why it matters:** not every mismatch is a problem. The system tells real issues apart from noise, and explains which is which.

### EC3 · Disguised duplicate (shows fraud/error protection)
- Invoice `SOS/24-25/0412` already approved
- A new scanned copy arrives numbered `SOS-24-25-412`, same amount → **REJECT** `DUPLICATE_INVOICE` (normalised match), and the UI links the original run
- **Why it matters:** duplicate payments are among the most common and costly AP mistakes, and humans miss reformatted numbers.

### EC4 · Scanned invoice with no PO number (shows the AI earning its place)
- A phone photo of an invoice from Sharma Office Supplies with no PO reference
- The vendor has 2 open POs; the line items and amount clearly fit **PO-1006** (score 0.94 vs 0.41)
- → **APPROVE** with info `PO_INFERRED` and the score shown
- Variant (optional): two POs that look alike → **REVIEW** `PO_NOT_DETERMINABLE`, listing both candidates
- **Why it matters:** this is where rule-based systems give up. The AI extracts from a messy image, and the inference is still explainable through the score.

---

## 6. Seed data (planned)

| Vendor | Status | Used by |
|---|---|---|
| V001 Sharma Office Supplies | approved | Happy path, EC3, EC4 |
| V002 TechNova Solutions | approved | EC1 |
| V003 Greenleaf Logistics | approved | EC2 |
| V004 QuickPrint Services | **blocked** | Bonus demo: blocked vendor |

| PO | Vendor | Purpose |
|---|---|---|
| PO-1001 | Sharma | Happy path |
| PO-1002 | TechNova | EC1 split billing |
| PO-1003 | Greenleaf | EC2 rounding (approve) |
| PO-1004 | Greenleaf | EC2 freight (review) |
| PO-1005 | Sharma | EC4 decoy candidate |
| PO-1006 | Sharma | EC4 correct match |

Test invoices: ~8 PDFs, made in code (reportlab), with 2 printed-and-photographed or image-rendered as "scanned".

---

## 7. UI (graded)

1. **Upload:** drag-and-drop zone, plus a "demo invoices" picker (one-click run of each prepared scenario, so the live demo is safe).
2. **Live run view:** 9 stages in a vertical stepper, each going ⏳ → ✅ / ⚠️ / ❌ with a one-line message. Expandable details per stage (extracted JSON with confidence bars, matched PO, variance table). A decision card at the bottom: big APPROVE / REVIEW / REJECT, summary, findings, next action. The original PDF sits side-by-side.
3. **Dashboard:** KPI row (processed, auto-approved %, in review, rejected, ₹ value processed); a table of runs (time, vendor, invoice no., amount, decision, top reason) with filters; a PO view showing billed vs. remaining balance.

---

## 8. Tech stack, and why each piece is there

| Piece | Tool | Why |
|---|---|---|
| Backend | Python + FastAPI | Comfortable language, fast to build, good PDF/AI libraries |
| PDF text | pdfplumber | Reliable text and layout extraction for digital PDFs |
| Scans → images | PyMuPDF | Renders pages to images for the LLM to read |
| Extraction | Claude API (vision + JSON output) | Handles any layout and scans without per-vendor templates |
| Fuzzy matching | rapidfuzz | Fast, deterministic name and description matching |
| Database + file storage | Supabase (Postgres) | Hosted, free tier, SQL, stores the PDFs too |
| Frontend | Next.js + Tailwind (or Streamlit if short on time) | Polished UI; the UI is graded |
| Live updates | Frontend polls `run_steps` every ~700 ms | Simplest thing that works reliably in a live demo |
| Hosting | Vercel (frontend) + Render/Railway (backend) | Free, live link for submission |

---

## 9. Build checkpoints (following the guide)

| Day | Checkpoint | "Done" means |
|---|---|---|
| 1 | This map + DB schema + seed data | Tables exist, seed POs/vendors loaded |
| 2 | Happy path backend | Happy invoice → JSON → APPROVE via an API call |
| 3 | Happy path UI + **deploy** | Upload → live stepper → decision, on a live URL ✅ *(something that runs exists from here on)* |
| 4 | EC1 + EC2 | Both behave exactly as specified above |
| 5 | EC3 + EC4 + dashboard | All 4 edge cases plus history view |
| 6 | Hardening | Error states, LLM retry/fallback, reset-demo-data button, test every scenario 3× |
| 7 | Demo | Rehearsed run order, 5-min Loom, submit |

**Demo run order:** Happy path → EC2 (approve + review contrast) → EC1 (A, B, C) → EC3 → EC4.
Include a **"Reset demo data"** button so the live interview starts from a clean, known state.

---

## 10. Out of scope (say this out loud in the interview: "what I'd build next")
- Email inbox intake (Gmail API / forwarding address)
- Three-way match with goods receipt notes (GRN)
- A human-review queue with approve/override, feeding learned tolerances back in
- Multi-currency, TDS deductions
- ERP integration (Tally / SAP) to post approved invoices
