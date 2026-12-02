"""Reusable UI pieces: CSS, sidebar, status badge, live stepper, decision card, invoice preview.

Everything shown here comes from the API's JSON. Text from invoices is escaped
with html.escape() before it goes into HTML, so an invoice can never inject markup.
"""
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from html import escape

import streamlit as st

import api_client

ACCENT = "#4F46E5"
STATUS = {   # decision → (label, text colour, background, border)
    "APPROVED": ("APPROVED", "#15803D", "#F0FDF4", "#86EFAC"),
    "NEEDS_REVIEW": ("NEEDS REVIEW", "#B45309", "#FFFBEB", "#FCD34D"),
    "REJECTED": ("REJECTED", "#B91C1C", "#FEF2F2", "#FCA5A5"),
    "BLOCKED": ("BLOCKED", "#F8FAFC", "#334155", "#334155"),
}

# Short card titles, keyed by the headline finding's code.
HEADLINE_TITLES = {
    "MATCHES_PO": "Matches the PO", "WITHIN_TOLERANCE": "Within tolerance",
    "PARTIAL_BILLING": "Partial billing", "PO_NOW_FULLY_BILLED": "PO now fully billed",
    "UNMATCHED_LINE": "Unexpected line item", "EXCEEDS_PO_BALANCE": "Over the PO balance",
    "PRICE_VARIANCE": "Price differs from PO", "QTY_EXCEEDS_PO": "Quantity over PO",
    "OVER_AUTO_APPROVE_LIMIT": "Above auto-approve limit", "PO_INFERRED": "PO inferred, please confirm",
    "PO_NOT_DETERMINABLE": "PO unclear", "PO_NOT_FOUND": "PO not found",
    "PO_VENDOR_MISMATCH": "PO belongs to another vendor", "PO_CLOSED": "PO already billed",
    "DUPLICATE_INVOICE": "Duplicate invoice", "POSSIBLE_DUPLICATE": "Possible duplicate",
    "UNKNOWN_VENDOR": "Vendor not approved", "VENDOR_BLOCKED": "Vendor blocked",
    "VENDOR_GSTIN_MISMATCH": "GSTIN mismatch", "MISSING_REQUIRED_FIELD": "Missing fields",
    "LOW_CONFIDENCE_FIELD": "Low reading confidence", "INVALID_DATE": "Date problem",
    "LINE_TOTAL_MISMATCH": "Totals don't add up", "TAX_MATH_MISMATCH": "Tax doesn't add up",
    "UNREADABLE_DOCUMENT": "Unreadable PDF", "EXTRACTION_FAILED": "Could not read the invoice",
}

STEP_ICONS = {   # step status → (symbol, css class)
    "passed": ("✓", "ok"), "warning": ("!", "warn"), "failed": ("✗", "fail"),
    "skipped": ("–", "skip"), "pending": ("", "pending"), "running": ("", "running"),
}

CSS = f"""
<style>
[data-testid="stSidebar"] {{ background: #0F172A; }}
[data-testid="stSidebar"] * {{ color: #CBD5E1; }}
[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"] {{ border-radius: 8px; }}
[data-testid="stSidebar"] a[data-testid="stPageLink-NavLink"]:hover {{ background: #1E293B; }}
[data-testid="stSidebar"] button {{ background: transparent; border: 1px solid #334155; }}
[data-testid="stSidebar"] [data-testid="stAlertContainer"] * {{ color:#0F172A !important; }}
[data-testid="stSidebar"] button[kind="primary"] {{ background:{ACCENT}; border-color:{ACCENT}; }}
[data-testid="stSidebar"] button[kind="primary"] * {{ color:#fff !important; }}
.iq-brand {{ display:flex; gap:10px; align-items:center; margin-bottom: 18px; }}
.iq-logo {{ background:{ACCENT}; color:#fff !important; font-weight:700; border-radius:8px;
           width:34px; height:34px; display:flex; align-items:center; justify-content:center; }}
.iq-brand b {{ color:#fff !important; font-size:16px; }}
.iq-brand small {{ color:#94A3B8 !important; display:block; }}
.iq-foot {{ font-size:12.5px; color:#94A3B8 !important; line-height:1.6; }}

.stButton button[kind="primary"] {{ background:{ACCENT}; border-color:{ACCENT}; }}

.iq-badge {{ display:inline-block; font-size:12px; font-weight:700; letter-spacing:.03em;
            padding:3px 9px; border-radius:6px; }}
.iq-pill {{ font-size:12px; background:#EEF2FF; color:{ACCENT}; padding:3px 9px; border-radius:6px; }}

.iq-card {{ border:1px solid #E5E7EB; border-radius:12px; background:#fff; }}
.iq-run-head {{ display:flex; justify-content:space-between; align-items:flex-start;
               padding:14px 18px; border-bottom:1px solid #F1F5F9; }}
.iq-run-head b {{ font-size:15px; }}
.iq-muted {{ color:#64748B; font-size:12.5px; }}
.iq-step {{ display:flex; gap:12px; padding:10px 18px; align-items:flex-start; }}
.iq-step .txt {{ flex:1; }}
.iq-step .name {{ font-weight:600; font-size:14px; }}
.iq-step .msg {{ color:#475569; font-size:13px; }}
.iq-step .dur {{ color:#94A3B8; font-size:12px; }}
.iq-icon {{ width:22px; height:22px; border-radius:50%; flex:none; display:flex;
           align-items:center; justify-content:center; font-size:12px; font-weight:700; margin-top:1px; }}
.iq-icon.ok {{ background:#DCFCE7; color:#15803D; }}
.iq-icon.warn {{ background:#FEF3C7; color:#B45309; }}
.iq-icon.fail {{ background:#FEE2E2; color:#B91C1C; }}
.iq-icon.skip {{ background:#F1F5F9; color:#94A3B8; }}
.iq-icon.pending {{ border:2px solid #E2E8F0; }}
.iq-icon.running {{ border:2px solid #E2E8F0; border-top-color:{ACCENT}; animation: iqspin .8s linear infinite; }}
.iq-step.skipped .name, .iq-step.pending .name {{ color:#94A3B8; }}
@keyframes iqspin {{ to {{ transform: rotate(360deg); }} }}

.iq-decision {{ border-radius:12px; padding:16px 18px; border:1px solid; }}
.iq-decision .title {{ font-size:17px; font-weight:700; padding-left:8px; vertical-align:middle; }}
.iq-decision .headline {{ margin:10px 0; font-size:14px; }}
.iq-decision .also {{ font-size:13px; opacity:.85; border-top:1px solid rgba(0,0,0,.08); padding-top:8px; }}
.iq-decision .next {{ background:#fff; border-radius:8px; padding:10px 12px; margin-top:10px;
                     font-size:13.5px; color:#0F172A; }}

.iq-inv {{ border:1px solid #E5E7EB; border-radius:10px; padding:14px 16px; background:#FAFAFA; font-size:13px; }}
.iq-inv-head {{ display:flex; justify-content:space-between; border-bottom:1px solid #E5E7EB;
               padding-bottom:10px; margin-bottom:6px; }}
.iq-inv-line {{ display:flex; justify-content:space-between; padding:6px 4px; border-bottom:1px solid #F1F5F9; }}
.iq-inv-line.unmatched {{ background:#FEF3C7; border-radius:4px; }}
.iq-inv-tot {{ text-align:right; padding-top:8px; color:#475569; }}
.iq-inv-tot b {{ color:#0F172A; font-size:15px; }}
.iq-section {{ font-size:12px; font-weight:600; letter-spacing:.06em; color:#64748B; margin:4px 0 8px; }}

/* Dashboard */
.iq-badge {{ white-space:nowrap; }}
.stButton button[kind="tertiary"] {{ color:{ACCENT}; padding:0; min-height:0; text-align:left; }}
.iq-tile {{ border:1px solid #E5E7EB; border-radius:10px; background:#fff; padding:10px 14px; }}
.iq-tile .lbl {{ font-size:12.5px; font-weight:600; }}
.iq-tile .num {{ font-size:26px; font-weight:700; color:#0F172A; line-height:1.3; }}
.iq-cell {{ font-size:13.5px; padding-top:6px; }}
.iq-th {{ font-size:12px; color:#64748B; font-weight:600; }}
.iq-po {{ display:flex; align-items:center; gap:16px; padding:6px 0; }}
.iq-po .name {{ width:160px; font-size:13.5px; }}
.iq-po .name small {{ display:block; color:#64748B; font-size:11.5px; }}
.iq-po .bar {{ flex:1; height:8px; background:#E2E8F0; border-radius:99px; overflow:hidden; }}
.iq-po .bar div {{ height:100%; border-radius:99px; }}
.iq-po .amt {{ width:170px; text-align:right; font-size:13px; }}
.iq-po .note {{ width:220px; font-size:12.5px; color:#475569; }}
.iq-pending {{ color:#B45309 !important; font-weight:600; }}

/* Run detail */
.iq-head {{ border:1px solid #E5E7EB; border-radius:12px; background:#fff; padding:16px 18px; }}
.iq-head .top {{ display:flex; justify-content:space-between; gap:16px; }}
.iq-head .title {{ font-size:21px; font-weight:700; padding-left:8px; vertical-align:middle; }}
.iq-head .meta {{ color:#475569; font-size:14px; margin-top:4px; }}
.iq-head .when {{ text-align:right; color:#64748B; font-size:12.5px; white-space:nowrap; }}
.iq-next {{ background:#FFFBEB; border:1px solid #FCD34D; border-radius:8px; padding:10px 14px;
           margin-top:12px; font-size:13.5px; color:#78350F; }}
.iq-finding {{ display:flex; gap:12px; border-radius:8px; padding:10px 12px; margin-bottom:8px;
              border:1px solid #E5E7EB; background:#F8FAFC; }}
.iq-finding .code {{ font-family:ui-monospace,monospace; font-size:11.5px; color:#64748B; }}
.iq-finding .msg {{ font-size:14px; color:#0F172A; }}
.iq-finding.review {{ background:#FFFBEB; border-color:#FCD34D; }}
.iq-finding.reject {{ background:#FEF2F2; border-color:#FCA5A5; }}
.iq-finding.block {{ background:#F1F5F9; border-color:#94A3B8; }}
.iq-chip {{ font-size:11px; font-weight:700; padding:2px 7px; border-radius:5px; height:fit-content;
           background:#E2E8F0; color:#334155; }}
.iq-chip.review {{ background:#FDE68A; color:#92400E; }}
.iq-chip.reject {{ background:#FECACA; color:#991B1B; }}
.iq-chip.block {{ background:#334155; color:#F8FAFC; }}
.iq-table {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
.iq-table th {{ text-align:left; font-size:12px; color:#64748B; font-weight:600; padding:6px 8px;
               border-bottom:1px solid #E5E7EB; }}
.iq-table td {{ padding:8px; border-bottom:1px solid #F1F5F9; vertical-align:top; }}
.iq-table tr.flag td {{ background:#FEF3C7; }}
.iq-conf {{ width:110px; height:7px; background:#E2E8F0; border-radius:99px; overflow:hidden; display:inline-block;
           vertical-align:middle; margin-right:6px; }}
.iq-conf div {{ height:100%; }}
</style>
"""


def format_inr(amount):
    """Indian grouping: 291991 → "₹2,91,991". (A copy: the frontend must not import the backend.)"""
    if amount is None:
        return "—"
    sign = "-" if amount < 0 else ""
    amount = round(abs(amount), 2)
    whole = int(amount)
    paise = round((amount - whole) * 100)
    digits = str(whole)
    if len(digits) > 3:
        head, last3 = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups) + "," + last3
    return f"{sign}₹{digits}" + (f".{paise:02d}" if paise else "")


def inject_css():
    st.markdown(CSS, unsafe_allow_html=True)


# ------------------------------------------------------------------ sidebar

@st.cache_data(ttl=300, show_spinner=False)
def _config_label():
    try:
        return api_client.get_config()["label"]
    except (api_client.ServerUnavailable, api_client.ApiError):
        return None


def sidebar():
    """Brand, navigation, policy numbers and the Reset demo data button."""
    with st.sidebar:
        st.markdown('<div class="iq-brand"><div class="iq-logo">AP</div>'
                    '<div><b>InvoiceIQ</b><small>PDF to decision</small></div></div>',
                    unsafe_allow_html=True)
        st.page_link("pages/1_Process_invoice.py", label="Process invoice")
        st.page_link("pages/2_Dashboard.py", label="Dashboard")
        st.page_link("pages/3_Run_detail.py", label="Run detail")
        st.divider()

        label = _config_label()
        if label:
            tolerance, limit = label.split(" · ")
            st.markdown(f'<div class="iq-foot">{escape(tolerance)}<br>{escape(limit)}</div>',
                        unsafe_allow_html=True)
        _reset_button()


def _reset_button():
    """Reset needs two clicks: 'Reset demo data', then 'Yes, reset'."""
    if st.session_state.get("reset_done"):
        st.success("Demo data reset.")
        st.session_state.reset_done = False

    if not st.session_state.get("confirm_reset"):
        if st.button("Reset demo data", width="stretch"):
            st.session_state.confirm_reset = True
            st.rerun()
        return

    st.warning("This deletes every run. Vendors and POs go back to the start.")
    yes, cancel = st.columns(2)
    if yes.button("Yes, reset", type="primary", width="stretch"):
        try:
            api_client.reset_demo()
        except (api_client.ServerUnavailable, api_client.ApiError) as e:
            st.session_state.confirm_reset = False
            st.error(str(e))
            return
        st.session_state.confirm_reset = False
        st.session_state.reset_done = True
        st.session_state.pop("run_id", None)   # the old run no longer exists
        st.rerun()
    if cancel.button("Cancel", width="stretch"):
        st.session_state.confirm_reset = False
        st.rerun()


# ------------------------------------------------------------------ small pieces

def status_badge(decision):
    """Coloured badge HTML for a decision."""
    label, fg, bg, _ = STATUS.get(decision, (decision or "–", "#334155", "#F1F5F9", "#E2E8F0"))
    if decision in ("APPROVED", "NEEDS_REVIEW", "REJECTED"):
        bg = fg
        fg = "#fff"
    return f'<span class="iq-badge" style="background:{bg};color:{fg}">{escape(label)}</span>'


def _display_timezone():
    """Times are shown in this zone (default India), not the server's: cloud servers run on UTC."""
    try:
        return ZoneInfo(os.getenv("DISPLAY_TIMEZONE", "Asia/Kolkata"))
    except ZoneInfoNotFoundError:   # no timezone database on the machine: fall back to IST
        return timezone(timedelta(hours=5, minutes=30))


DISPLAY_TZ = _display_timezone()


def local_time(utc_text):
    """'2026-12-01 14:44:12' (UTC from SQLite) → a datetime in DISPLAY_TZ."""
    if not utc_text:
        return None
    return datetime.fromisoformat(utc_text).replace(tzinfo=timezone.utc).astimezone(DISPLAY_TZ)


def nice_date(iso):
    """'2026-11-24' → '24 Nov 2026'."""
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%d %b %Y").lstrip("0")
    except (TypeError, ValueError):
        return None


def headline_code(full):
    """The code of the finding that became the headline (matched by its message)."""
    headline = full["run"].get("headline")
    for finding in full["findings"]:
        if finding["message"] == headline:
            return finding["code"]
    return None


# ------------------------------------------------------------------ stepper

def format_seconds(seconds):
    """3.42 → "3s", 0.2 → "<1s"."""
    return "<1s" if seconds < 1 else f"{seconds:.0f}s"


def run_seconds(run):
    """How long the run took, in seconds (None while it is still running)."""
    started, finished = local_time(run.get("started_at")), local_time(run.get("finished_at"))
    return (finished - started).total_seconds() if started and finished else None


def step_rows(steps):
    """HTML rows for the 9 steps: icon, name, message, duration. Used by the stepper and audit trail."""
    rows = []
    for step in steps:
        symbol, css = STEP_ICONS.get(step["status"], ("", "pending"))
        if step["status"] == "running":
            message = "Running…"
        elif step["status"] == "pending":
            message = "Waiting"
        else:
            message = step["message"] or ""
        duration = f'{step["duration_ms"] / 1000:.2f}s' if step.get("duration_ms") is not None else ""
        rows.append(
            f'<div class="iq-step {step["status"]}"><div class="iq-icon {css}">{symbol}</div>'
            f'<div class="txt"><div class="name">{step["step_no"]} · {escape(step["name"])}</div>'
            f'<div class="msg">{escape(message)}</div></div><div class="dur">{duration}</div></div>'
        )
    return "".join(rows)


def stepper(full):
    """The live list of 9 steps, as one HTML card."""
    run = full["run"]
    started = local_time(run["started_at"])
    seconds = run_seconds(run)
    timing = f"Run #{run['run_id']} · started {started:%H:%M:%S}" if started else f"Run #{run['run_id']}"
    if seconds is not None:
        timing += f" · finished in {format_seconds(seconds)}"
    elif run["status"] == "processing":
        timing += " · running…"

    pill = ""
    if run.get("source_type"):
        pill = f'<span class="iq-pill">{"Scanned PDF" if run["source_type"] == "scanned" else "Text PDF"}</span>'

    return (f'<div class="iq-card"><div class="iq-run-head"><div><b>Live run · {escape(run["file_name"])}</b>'
            f'<div class="iq-muted">{timing}</div></div>{pill}</div>{step_rows(full["steps"])}</div>')


# ------------------------------------------------------------------ decision card

def decision_card(full):
    """Badge + title, headline, 'Also checked', next step. Returns HTML."""
    run = full["run"]
    decision = run["decision"]
    _, fg, bg, border = STATUS[decision]
    if decision == "BLOCKED":   # dark card: light text
        fg, bg, border = "#0F172A", "#F1F5F9", "#94A3B8"
    title = HEADLINE_TITLES.get(headline_code(full), "")
    also = f'<div class="also">{escape(run["summary"])}</div>' if run.get("summary") else ""
    return (
        f'<div class="iq-decision" style="background:{bg};border-color:{border};color:{fg}">'
        f'{status_badge(decision)}<span class="title">{escape(title)}</span>'
        f'<div class="headline">{escape(run["headline"] or "")}</div>{also}'
        f'<div class="next"><b>Next step:</b> {escape(run["next_step"] or "")}</div></div>'
    )


# ------------------------------------------------------------------ invoice preview

def invoice_preview(full):
    """The invoice as the AI read it. Lines not on the PO are highlighted amber."""
    run = full["run"]
    extracted = run.get("extracted") or {}
    gstin = (extracted.get("vendor_gstin") or {}).get("value")

    # Only highlight when PO reconciliation (step 9) actually compared the lines.
    step9 = next((s for s in full["steps"] if s["step_no"] == 9), None)
    compared = step9 is not None and step9["status"] in ("passed", "warning", "failed")

    right = ['<b>TAX INVOICE</b>']
    number_date = " · ".join(x for x in (run.get("invoice_number"), nice_date(run.get("invoice_date"))) if x)
    right.append(escape(number_date) if number_date else '<span class="iq-muted">no number / date</span>')
    if run.get("po_number"):
        source = " (inferred)" if run.get("po_source") == "inferred" else ""
        right.append(f"PO: {escape(run['po_number'])}{source}")

    lines = []
    for line in full["invoice_lines"]:
        qty = line.get("qty")
        qty_text = f" × {qty:g}" if qty not in (None, 1) else ""
        unmatched = compared and line.get("matched_po_line_id") is None
        lines.append(
            f'<div class="iq-inv-line{" unmatched" if unmatched else ""}">'
            f'<span>{escape(line.get("description") or "–")}{qty_text}</span>'
            f'<span>{format_inr(line.get("amount"))}</span></div>'
        )

    subtotal, tax = run.get("subtotal"), run.get("tax_total")
    gst = f"GST {tax / subtotal:.0%} " if subtotal and tax else "Tax "
    totals = (f'Subtotal {format_inr(subtotal)} · {gst}{format_inr(tax)}'
              f'<br><b>Total {format_inr(run.get("total"))}</b>')

    return (
        '<div class="iq-section">INVOICE PREVIEW</div><div class="iq-inv"><div class="iq-inv-head">'
        f'<div><b>{escape(run.get("vendor_name") or "Unknown vendor")}</b><br>'
        f'<span class="iq-muted">GSTIN {escape(gstin or "–")}</span></div>'
        f'<div style="text-align:right">{"<br>".join(right)}</div></div>'
        f'{"".join(lines)}<div class="iq-inv-tot">{totals}</div></div>'
    )
