"""InvoiceIQ backend API (FastAPI).

Start it with:  uvicorn backend.main:app --reload --port 8000
Interactive docs: http://localhost:8000/docs

POST /runs answers at once with 202 {"run_id": n}; the 9 pipeline steps then run
in the background, and the UI polls GET /runs/{id} to watch them.
"""
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response

from backend import config, db, repository, seed
from backend.pipeline import reader, runner
from backend.pipeline.matching import format_inr

log = logging.getLogger("invoiceiq")

MAX_UPLOAD_BYTES = 5 * 1024 * 1024   # 5 MB
OPEN_PATHS = {"/health", "/docs", "/openapi.json", "/docs/oauth2-redirect"}   # no token needed
DECISIONS = {"APPROVED", "NEEDS_REVIEW", "REJECTED", "BLOCKED"}


# ------------------------------------------------------------------ start-up

@asynccontextmanager
async def lifespan(app):
    """On start-up: create tables, seed if empty, and fix runs a restart interrupted."""
    conn = db.connect()
    try:
        db.init_db(conn)
        if seed.seed_if_empty(conn):
            log.warning("Database was empty: seeded vendors and POs.")
        stale = repository.fail_stale_runs(conn)
        if stale:
            log.warning("Marked %d interrupted run(s) as 'error'.", stale)
    finally:
        conn.close()
    yield


app = FastAPI(title="InvoiceIQ API", version="1.0", lifespan=lifespan, redoc_url=None)


# ------------------------------------------------------------------ token + errors

@app.middleware("http")
async def require_api_token(request: Request, call_next):
    """If API_TOKEN is set, every route except /health and /docs needs X-API-Token."""
    if config.API_TOKEN and request.url.path not in OPEN_PATHS:
        sent = request.headers.get("X-API-Token", "")
        # constant-time compare, on bytes: str compare_digest crashes on non-ASCII input
        if not secrets.compare_digest(sent.encode(), config.API_TOKEN.encode()):
            return JSONResponse({"detail": "Missing or wrong X-API-Token header."}, status_code=401)
    return await call_next(request)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    """Any crash → a short JSON error. The full traceback goes to the console only."""
    log.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Internal server error. See the backend console."}, status_code=500)


# ------------------------------------------------------------------ database per request

def get_conn():
    """A fresh connection for this request only; always closed afterwards."""
    conn = db.connect(check_same_thread=False)
    try:
        yield conn
    finally:
        conn.close()


def _run_or_404(conn, run_id):
    run = repository.get_run(conn, run_id)
    if run is None:
        raise HTTPException(404, f"Run {run_id} does not exist.")
    return run


# ------------------------------------------------------------------ runs

@app.get("/health")
def health():
    return {"ok": True}


@app.post("/runs", status_code=202)
def create_run(background_tasks: BackgroundTasks, file: UploadFile = File(...)):
    """Upload a PDF. Answers 202 at once; the pipeline runs in the background."""
    data = file.file.read(MAX_UPLOAD_BYTES + 1)   # read at most 1 byte past the limit
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 5 MB.")
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "That file is not a PDF.")
    return _start_run(background_tasks, file.filename or "upload.pdf", data)


@app.get("/runs")
def list_runs(decision: str | None = None, limit: int = 50, conn=Depends(get_conn)):
    """Recent runs, newest first. Optional ?decision=APPROVED (or NEEDS_REVIEW, ...)."""
    if decision and decision not in DECISIONS:
        raise HTTPException(400, f"decision must be one of {sorted(DECISIONS)}.")
    return repository.list_runs(conn, decision=decision, limit=max(1, min(limit, 200)))


@app.get("/runs/{run_id}")
def get_run(run_id: int, conn=Depends(get_conn)):
    """Run + steps + findings + invoice lines + PO line comparison."""
    full = repository.get_run_full(conn, run_id)
    if full is None:
        raise HTTPException(404, f"Run {run_id} does not exist.")
    return full


@app.get("/runs/{run_id}/file")
def get_run_file(run_id: int, conn=Depends(get_conn)):
    """The original PDF."""
    run = _run_or_404(conn, run_id)
    if not run["file_path"] or not _exists(run["file_path"]):
        raise HTTPException(404, f"The file for run {run_id} is no longer stored.")
    return FileResponse(run["file_path"], media_type="application/pdf", filename=run["file_name"])


@app.get("/runs/{run_id}/preview.png")
def get_run_preview(run_id: int, conn=Depends(get_conn)):
    """Page 1 of the original PDF as a PNG image."""
    run = _run_or_404(conn, run_id)
    if not run["file_path"] or not _exists(run["file_path"]):
        raise HTTPException(404, f"The file for run {run_id} is no longer stored.")
    try:
        png = reader.render_first_page_png(run["file_path"])
    except reader.UnreadableDocument as e:
        raise HTTPException(422, str(e))
    return Response(png, media_type="image/png")


# ------------------------------------------------------------------ dashboard

@app.get("/dashboard")
def dashboard(conn=Depends(get_conn)):
    """Counts per decision, processed total, approved value."""
    return repository.dashboard_summary(conn)


@app.get("/pos")
def purchase_orders(conn=Depends(get_conn)):
    """Every PO with balances calculated from approved / in-review invoices."""
    result = []
    for b in repository.po_balances(conn):
        label = f"{format_inr(b['approved'])} / {format_inr(b['total_amount'])}"
        if b["fully_billed"]:
            label += " · fully billed"
        else:
            label += f" · {format_inr(b['remaining'])} open"
        if b["pending_review"]:
            label += f" · {format_inr(b['pending_review'])} pending review"
        result.append({
            "po_number": b["po_number"], "vendor_id": b["vendor_id"], "vendor_name": b["vendor_name"],
            "status": b["status"], "total": b["total_amount"], "approved": b["approved"],
            "pending_review": b["pending_review"], "remaining": b["remaining"],
            "approved_invoices": b["approved_invoices"], "fully_billed": b["fully_billed"],
            "label": label,
        })
    return result


@app.get("/config")
def get_config():
    """Policy numbers for the sidebar. Never includes keys or tokens."""
    return {
        "tolerance_pct": config.TOLERANCE_PCT,
        "tolerance_abs": config.TOLERANCE_ABS,
        "auto_approve_limit": config.AUTO_APPROVE_LIMIT,
        "min_confidence": config.MIN_CONFIDENCE,
        "app_env": config.APP_ENV,
        "label": f"Tolerance {config.TOLERANCE_PCT:.0%} / {format_inr(config.TOLERANCE_ABS)} · "
                 f"Auto-approve limit {format_inr(config.AUTO_APPROVE_LIMIT)}",
    }


# ------------------------------------------------------------------ demo

def _demo_files():
    """The demo PDFs that really exist, by file name. The only names /demo/run accepts."""
    return {p.name: p for p in sorted(config.DEMO_INVOICES_DIR.glob("*.pdf"))}


@app.get("/demo/invoices")
def demo_invoices():
    return list(_demo_files())


@app.post("/demo/run/{name}", status_code=202)
def run_demo_invoice(name: str, background_tasks: BackgroundTasks):
    """Run one demo invoice, e.g. /demo/run/01_normal.pdf (".pdf" optional)."""
    files = _demo_files()
    file_name = name if name in files else f"{name}.pdf"
    if file_name not in files:   # exact match against the real list: no path tricks possible
        raise HTTPException(404, "No demo invoice with that name. See GET /demo/invoices.")
    return _start_run(background_tasks, file_name, files[file_name].read_bytes())


@app.post("/demo/reset")
def demo_reset(conn=Depends(get_conn)):
    """Wipe all runs, reseed vendors/POs, delete uploads. Demo mode only. Keeps the cache."""
    if config.APP_ENV != "demo":
        raise HTTPException(403, "Reset is only allowed when APP_ENV=demo.")
    if repository.count_processing_runs(conn):
        # Deleting a run that is still being processed would break it halfway.
        raise HTTPException(409, "An invoice is still being processed. Wait a few seconds, then reset.")
    seed.reset_and_seed(conn)
    deleted = 0
    for path in config.UPLOADS_DIR.glob("*"):
        if path.is_file() and path.name != ".gitkeep":
            path.unlink()
            deleted += 1
    return {"ok": True, "uploads_deleted": deleted}


# ------------------------------------------------------------------ helpers

def _start_run(background_tasks, file_name, data):
    """Create the run now; schedule the pipeline to run after the response is sent."""
    run_id = runner.create_run_from_bytes(file_name.replace("\\", "/").split("/")[-1], data)
    background_tasks.add_task(runner.run_pipeline, run_id)
    return {"run_id": run_id}


def _exists(path):
    return Path(path).is_file()
