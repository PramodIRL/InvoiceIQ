# InvoiceIQ: fastest build plan (one run, 100% free)

7 prompts, straight through, about **3.5–4 hours**. For each one: paste the 📋 prompt into Claude Code → wait →
run the ✅ checkpoint **yourself** → if it passes, commit → next prompt.
If a checkpoint fails, use the **Fix prompt** at the bottom. Never skip a checkpoint: that's what keeps it working.

Commit after every passing checkpoint: `git add -A && git commit -m "step N"`

---

## STEP 0: Free accounts + project folder (10 min, you do this)

**Everything here costs ₹0. No card needed for the core build.**

1. **Free AI key (pick one, Gemini recommended):**
   - **Gemini (free tier):** go to **aistudio.google.com** → sign in with Google → **Get API key** → Create.
     Test it right away (checkpoint 2 does this).
   - **Claude (one-time free credit):** console.anthropic.com → sign up → verify phone for the free credit →
     API Keys → Create.
   - You can get both. The app can use either (`AI_PROVIDER` in `.env`).
2. Check `python3 --version` (3.11+) and `git --version`. Start Claude Code with `claude`.
3. Create the folder:

```bash
mkdir invoiceiq && cd invoiceiq && mkdir docs
# put in invoiceiq/:       CLAUDE.md  BUILD_PLAN.md
# put in invoiceiq/docs/:  PS1_PROCESS_MAP.md
#                          "Invoice Processing – UI Mockups.pdf"
#                          InvoiceIQ_Beginner_Implementation_Guide.pdf
cat > .env <<'EOF'
AI_PROVIDER=gemini
GEMINI_API_KEY=PASTE_GEMINI_KEY_HERE
ANTHROPIC_API_KEY=
APP_ENV=demo
USE_EXTRACTION_CACHE=1
STEP_DELAY_SECONDS=0.3
EOF
open -e .env      # paste your key yourself, save. (Using Claude instead? set AI_PROVIDER=claude + ANTHROPIC_API_KEY)
claude
```

**Never paste your key into the Claude Code chat**; it only goes in `.env`.

**How to keep it free:** every invoice is read by the AI **once**, then saved in `data/extraction_cache/`.
Tests, demos and resets reuse that saved copy at no cost. Don't delete that folder.

---

## Prompt 1: Setup + database + demo PDFs  ⏱ 35 min

📋
```
Read CLAUDE.md fully and skim docs/PS1_PROCESS_MAP.md. Then do ALL of this, nothing more:
1. Folder structure from CLAUDE.md section 2 (__init__.py files, data/ subfolders with .gitkeep).
2. requirements.txt (section 1), .gitignore (.env, .venv/, *.db, data/uploads/*, .streamlit/secrets.toml, __pycache__/, .pytest_cache/), .env.example with names only.
3. Create .venv, install requirements, tell me the activate command.
4. backend/config.py (section 3, load .env), schema.sql, db.py, the 3 CSVs (section 5), seed.py (`python -m backend.seed`), and repository.py with vendor_by_gstin, all_vendors, get_po, po_lines, po_balances.
5. scripts/generate_invoices.py creating all 13 demo PDFs from section 6 with reportlab: realistic Indian GST tax invoice layout (vendor + GSTIN at top, TAX INVOICE, number, date as DD-Mon-YYYY, "PO Ref:" only if the table has one, bill-to Demo Buyer Pvt Ltd, line table, taxable value, CGST 9% + SGST 9%, grand total). Fields marked (none) completely absent. 10_bad_math prints subtotal 47,000. 02 and 08 converted to image-only scans with PyMuPDF. Run it and print each file's character count from pdfplumber.
6. git init + first commit (.env must not be committed).
End with the exact commands for me to verify.
```

✅ **Checkpoint 1**
```bash
source .venv/bin/activate
python -m backend.seed
python -c "from backend import db, repository as r; [print(x) for x in r.po_balances(db.connect())]"
open data/demo_invoices/04_freight_extra.pdf
git status
```
- 6 POs, approved 0, remaining = total (12000, 200000, 25000, 60000, 30000, 18500)
- 13 PDFs; **02 and 08 show ~0 characters**, the others hundreds; 04 shows the freight line
- `.env` is **not** listed by git status

---

## Prompt 2: Read PDFs + free AI extraction  ⏱ 30 min

📋
```
Per CLAUDE.md section 7: build backend/models.py (Extracted, LineItem, ExtractedInvoice), backend/pipeline/reader.py, and backend/pipeline/extractor.py with BOTH providers (gemini default, claude optional) chosen by AI_PROVIDER, the system-prompt rules as a named constant, Pydantic validation, one retry, a clear rate-limit message, and the cache in data/extraction_cache/<hash>.json.
Then scripts/try_extract.py FILE (prints JSON + whether it came from cache) and scripts/extract_all.py (extracts every demo PDF once, waiting 5 seconds between calls to stay inside free-tier limits, skipping files already cached).
Run try_extract on 01_normal.pdf and 08_scanned.pdf, then run extract_all.py.
```

✅ **Checkpoint 2**
```bash
python scripts/try_extract.py data/demo_invoices/01_normal.pdf     # SOS/24-25/0412, total 14160, PO-1001
python scripts/try_extract.py data/demo_invoices/08_scanned.pdf    # source_type scanned, SOS/24-25/0419, 11800
python scripts/extract_all.py
ls data/extraction_cache | wc -l                                    # 13
```
Spot check: 03 → invoice_number **null**; 10 → subtotal **47000**.
⚠ If you see a 429 / quota error on a brand-new Gemini key: wait a minute and rerun `extract_all.py` (it skips
cached files). Still blocked? Switch to Claude: set `AI_PROVIDER=claude` and `ANTHROPIC_API_KEY` in `.env`.

---

## Prompt 3: Pipeline + all business rules  ⏱ 45 min

📋
```
Per CLAUDE.md section 8 (follow the step table exactly: codes, severities, message formats, "needs" skip rules):
1. pipeline/context.py (RunContext, Finding), pipeline/matching.py (normalise_invoice_no, within_tolerance, clean_vendor_name, best_line_match, score_po_candidate, all pure functions).
2. pipeline/steps.py (9 steps), pipeline/decision.py (decide → decision, headline_code, headline, summary, next_step).
3. pipeline/runner.py: STEPS list, run_pipeline(run_id) (commit each run_step, optional STEP_DELAY_SECONDS between steps, final save in ONE transaction, errors → status 'error'), create_run_from_bytes(), process_file(path).
4. repository.py: create_run, record_step, save_result, mark_error, fail_stale_runs, find_duplicates, open_pos_for_vendor, po_remaining, billed_qty_per_po_line, get_run_full, list_runs, dashboard_summary.
5. scripts/run_demo.py: reset DB, run all demo files in the demo order (section 6) with STEP_DELAY_SECONDS=0, print file | decision | headline, then dashboard numbers and PO balances.
Run scripts/run_demo.py and fix anything that differs from the expected results in section 6 before you finish.
```

✅ **Checkpoint 3**: `python scripts/run_demo.py`

| File | Must say |
|---|---|
| 01 · 08 · 04b | APPROVED (04b: within tolerance +₹450, 1.8%) |
| 04 | NEEDS_REVIEW, freight ₹1,800 (3.0%) |
| 05a · 05b · 05c | APPROVED · APPROVED · REJECTED (PO-1002 already fully billed) |
| 02 | REJECTED, duplicate of the 01 run |
| 06 | BLOCKED, vendor not in approved list |
| 07 · 10 · 03 | NEEDS_REVIEW (likely PO-1006 · ₹2,000 gap · missing number + date) |

Totals **12 · 5 · 4 · 2 · 1 · ₹2,91,991**. PO-1004 pending 61,800 · PO-1006 pending 18,500.
✅ This is the most important checkpoint. If it passes, your logic is done.

---

## Prompt 4: FastAPI backend  ⏱ 20 min

📋
```
Build backend/main.py with every endpoint in CLAUDE.md section 9 except the STRETCH review endpoint. POST /runs and POST /demo/run/{name} return 202 immediately and run the pipeline with BackgroundTasks. Optional X-API-Token check. Startup: init_db, seed if empty, fail_stale_runs. Then start uvicorn and test with curl: demo reset, upload 01_normal.pdf, poll GET /runs/{id} until done, GET /dashboard, GET /pos. Show me the commands and outputs.
```

✅ **Checkpoint 4**
```bash
uvicorn backend.main:app --reload            # terminal 1 (keep running)
curl -X POST http://localhost:8000/demo/reset                                   # terminal 2
curl -F "file=@data/demo_invoices/01_normal.pdf" http://localhost:8000/runs     # {"run_id":1} instantly
curl http://localhost:8000/runs/1                                               # "decision":"APPROVED"
```
Open **http://localhost:8000/docs**; all endpoints are listed and clickable.

---

## Prompt 5: Streamlit: Process invoice (live steps)  ⏱ 40 min

📋
```
Build the Streamlit frontend per CLAUDE.md section 10, screen 1 + shared parts, matching page 1 of docs/Invoice Processing – UI Mockups.pdf:
- frontend/api_client.py (all HTTP calls; API_URL + X-API-Token from env; friendly "waking up the server" retry)
- frontend/components.py (sidebar, status_badge, stepper, decision_card, invoice_preview, small CSS)
- frontend/app.py with st.navigation and three pages (Dashboard + Run detail as placeholders for now)
- pages/1_Process_invoice.py: uploader + demo selectbox + Run; run_id in session_state; poll every 0.5 s inside st.empty(); result stays visible after other clicks
- Sidebar Reset demo data with confirmation.
frontend must not import from backend. Tell me the two run commands.
```

✅ **Checkpoint 5**
```bash
uvicorn backend.main:app --reload       # terminal 1
streamlit run frontend/app.py           # terminal 2 → browser opens
```
Reset → run **01_normal**: steps tick one by one → green APPROVED card. Run **04_freight_extra**: amber
card, freight line highlighted. Click another widget; the result doesn't disappear.

---

## Prompt 6: Dashboard + Run detail  ⏱ 35 min

📋
```
Build pages/2_Dashboard.py and pages/3_Run_detail.py per CLAUDE.md section 10, matching pages 2 and 3 of the mockups PDF.
Dashboard: 6 tiles, filter pills, recent runs table with clickable file names (session_state + st.switch_page to Run detail), PO balances with bars and labels.
Run detail: header + next-step box; tabs Why / Extracted fields / PO match / Audit trail; original invoice image on the right (GET /runs/{id}/preview.png); if no run selected, a selectbox of recent runs. No reviewer buttons.
```

✅ **Checkpoint 6**: Reset → run all 12 demo files in the demo order (01, 08, 04b, 04, 05a, 05b, 05c, 02, 06,
07, 10, 03) → Dashboard shows **12 · 5 · 4 · 2 · 1 · ₹2,91,991** and the six PO bars. Click
`04_freight_extra.pdf` → Run detail explains the freight problem in every tab.

---

## Prompt 7: Tests + README + final check  ⏱ 25 min

📋
```
1. Tests per CLAUDE.md section 11: conftest.py (temp DB), test_matching.py (normalise_invoice_no; within_tolerance 25450/25000 True, 61800/60000 False, 506000/500000 False), test_decision.py (precedence), test_steps.py (math gap, missing fields, low confidence with hand-built ExtractedInvoice), test_scenarios.py (split balances, disguised duplicate, full demo order = expected dashboard), test_api.py (TestClient upload → poll → done). Offline only, using the cache. Run pytest and fix failures.
2. Remove debug prints; ₹ with Indian grouping everywhere.
3. README.md: what it does, how to run (2 terminals), demo order, the 4 edge cases + expected outcomes, assumptions (POs pre-tax; tolerance 2% AND ₹5,000; auto-approve ₹2,00,000 on total; inferred PO → review; INR + 18% GST; demo GSTINs made up; free-tier AI with cache), limitations + next steps.
4. Ensure data/extraction_cache/*.json and data/demo_invoices/*.pdf ARE committed; .env, *.db, uploads are NOT. Commit.
```

✅ **Checkpoint 7**: turn **Wi-Fi off** → `pytest -q` → all green. Turn Wi-Fi on → reset → run the full demo once
in the UI. **Done: your app works end to end.**

---

## Next (when you're ready): free deployment + video

📋 Prompt 8, deploy:
```
Prepare free deployment: Render free web service for the backend (start.sh: seed then uvicorn on 0.0.0.0:$PORT) and Streamlit Community Cloud for frontend/app.py (API_URL and API_TOKEN from env/secrets). Give me a click-by-click checklist for GitHub, Render and Streamlit, and exactly which secrets go where. No secret values in files.
```
Free accounts: GitHub, Render (free plan), Streamlit Community Cloud. Make `API_TOKEN` yourself:
`python -c "import secrets; print(secrets.token_hex(24))"`.
Render gets `AI_PROVIDER`, `GEMINI_API_KEY` (or `ANTHROPIC_API_KEY`), `API_TOKEN`, `APP_ENV=demo`.
Streamlit gets `API_URL`, `API_TOKEN`. Test the final link in an incognito window.
Video: Mac screen recorder (Cmd+Shift+5) or Loom free. Both are free.

---

## Fix prompt (when any checkpoint fails)

```
Checkpoint <N> failed. I ran:
<command>
Expected:
<what the checkpoint says>
Got:
<paste full error/output>
Find the root cause, explain it in 2 sentences, fix it, tell me how to re-check.
```

## Tips for speed

- Type `/clear` in Claude Code between prompts. It re-reads CLAUDE.md, so nothing is lost and it stays fast.
- When it asks for permission to edit files or run commands in this project, allow it.
- Don't ask for extras mid-way. Finish all 7 checkpoints first.
- Running late? Cut in this order: Audit trail tab → invoice image on Run detail → 09_blocked_vendor.
  **Never cut:** happy path, freight, split 05a/b/c, duplicate 02, live steps, dashboard.
