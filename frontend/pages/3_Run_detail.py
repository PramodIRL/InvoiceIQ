"""Run detail: why a run got its decision, what was read, the PO comparison, and the audit trail.

Which run: st.session_state["run_id"] (set by the Dashboard or the Process page).
If there is none, the page offers a list of recent runs.
"""
from html import escape

import streamlit as st

import api_client
import components
from components import format_inr

SEVERITY_ORDER = {"block": 0, "reject": 1, "review": 2, "info": 3}
FIELDS = [   # (key, label, is_money)
    ("vendor_name", "Vendor name", False), ("vendor_gstin", "Vendor GSTIN", False),
    ("invoice_number", "Invoice number", False), ("invoice_date", "Invoice date", False),
    ("po_number", "PO number", False), ("subtotal", "Subtotal", True),
    ("tax_total", "Tax total", True), ("total", "Total", True),
]
MIN_CONFIDENCE = 0.80   # same threshold as the backend; shown amber below it


def choose_run():
    """The run to show: from session_state, or picked from recent runs."""
    run_id = st.session_state.get("run_id")
    if run_id:
        return run_id
    runs = api_client.list_runs()
    if not runs:
        st.info("No runs yet. Process an invoice first.")
        st.page_link("pages/1_Process_invoice.py", label="Go to Process invoice →")
        st.stop()
    labels = {r["run_id"]: f"#{r['run_id']} · {r['file_name']} · {r.get('decision') or r['status']}" for r in runs}
    picked = st.selectbox("Choose a run", list(labels), format_func=labels.get)
    st.session_state["run_id"] = picked
    return picked


def header(full):
    """Badge + title, headline, 'invoice no · vendor · total · PO', time; then the next-step box."""
    run = full["run"]
    if run["status"] == "error":
        badge, title = _plain_badge("ERROR"), "Processing failed"
    elif run["status"] == "processing":
        badge, title = _plain_badge("RUNNING"), "Still processing"
    else:
        badge = components.status_badge(run["decision"])
        title = components.HEADLINE_TITLES.get(components.headline_code(full), "")

    vendor = run.get("vendor_name_on_file") or run.get("vendor_name") or "—"
    if run.get("po_number"):
        how = "inferred, not printed" if run.get("po_source") == "inferred" else "stated on invoice"
        po = f"{run['po_number']} ({how})"
    else:
        po = "No PO"
    meta = " · ".join([escape(run.get("invoice_number") or "—"), escape(vendor),
                       f"<b>{format_inr(run.get('total'))}</b>", escape(po)])

    started = components.local_time(run["started_at"])
    seconds = components.run_seconds(run)
    source = {"text": "Text PDF", "scanned": "Scanned PDF"}.get(run.get("source_type"), "")
    when = [f"Run #{run['run_id']} · {started:%d %b %Y, %H:%M}".replace(" 0", " ", 1)]
    when.append(" · ".join(x for x in (escape(run["file_name"]), source,
                                       components.format_seconds(seconds) if seconds is not None else "") if x))

    headline = f'<div class="meta">{escape(run["headline"])}</div>' if run.get("headline") else ""
    next_step = (f'<div class="iq-next"><b>Next step:</b> {escape(run["next_step"])}</div>'
                 if run.get("next_step") else "")
    st.markdown(
        f'<div class="iq-head"><div class="top"><div>{badge}<span class="title">{escape(title)}</span>'
        f'{headline}<div class="meta">{meta}</div></div>'
        f'<div class="when">{"<br>".join(when)}</div></div>{next_step}</div>',
        unsafe_allow_html=True,
    )


def why_tab(full):
    """Findings, most severe first, then by step."""
    findings = sorted(full["findings"], key=lambda f: (SEVERITY_ORDER[f["severity"]], f["step_no"]))
    if not findings:
        st.caption("No findings were recorded for this run.")
        return
    rows = [
        f'<div class="iq-finding {f["severity"]}"><span class="iq-chip {f["severity"]}">'
        f'{f["severity"].upper()}</span><div><div class="code">{escape(f["code"])} · step {f["step_no"]}</div>'
        f'<div class="msg">{escape(f["message"])}</div></div></div>'
        for f in findings
    ]
    st.markdown("".join(rows), unsafe_allow_html=True)


def fields_tab(full):
    """Every field the AI read: value, a confidence bar, and the text it read it from."""
    extracted = full["run"].get("extracted")
    if not extracted:
        st.caption("No fields were extracted for this run (see the Audit trail tab).")
        return
    rows = []
    for key, label, is_money in FIELDS:
        field = extracted.get(key) or {}
        value, conf = field.get("value"), field.get("confidence") or 0
        shown = format_inr(value) if is_money and value is not None else escape(str(value)) if value else "—"
        colour = "#F59E0B" if value is not None and conf < MIN_CONFIDENCE else "#16A34A"
        bar = (f'<span class="iq-conf"><div style="width:{conf * 100:.0f}%;background:{colour}"></div></span>'
               f'{conf:.0%}' if value is not None else '<span class="iq-muted">not printed</span>')
        rows.append(f"<tr><td>{label}</td><td><b>{shown}</b></td><td>{bar}</td>"
                    f'<td class="iq-muted">{escape(field.get("evidence") or "—")}</td></tr>')
    st.markdown('<table class="iq-table"><tr><th>Field</th><th>Value</th><th>Confidence</th>'
                f'<th>Evidence (as printed)</th></tr>{"".join(rows)}</table>', unsafe_allow_html=True)

    st.markdown("**Line items**")
    lines = extracted.get("line_items") or []
    if lines:
        body = "".join(
            f'<tr><td>{escape(l.get("description") or "—")}</td><td>{_num(l.get("qty"))}</td>'
            f'<td>{format_inr(l.get("unit_price"))}</td><td>{format_inr(l.get("amount"))}</td></tr>'
            for l in lines
        )
        st.markdown('<table class="iq-table"><tr><th>Description</th><th>Qty</th><th>Unit price</th>'
                    f'<th>Amount</th></tr>{body}</table>', unsafe_allow_html=True)
    else:
        st.caption("No line items were read.")
    st.caption(f"Currency: {extracted.get('currency') or '—'} · "
               f"Prices include tax: {'yes' if extracted.get('tax_inclusive') else 'no'}")


def po_tab(full):
    """Each invoice line next to the PO line it matched, with the variance in ₹ and %."""
    run = full["run"]
    step9 = next((s for s in full["steps"] if s["step_no"] == 9), None)
    if not run.get("po_number") or step9 is None or step9["status"] in ("skipped", "pending"):
        reason = step9["message"] if step9 and step9.get("message") else "No PO was matched."
        st.caption(f"No PO comparison for this run. {reason}")
        return

    rows = []
    for row in full["po_comparison"]:
        invoice_side = (f'{escape(row["description"] or "—")}<br><span class="iq-muted">'
                        f'{_num(row["qty"])} × {format_inr(row["unit_price"])} = {format_inr(row["amount"])}</span>')
        if row["matched"]:
            po_side = (f'{escape(row["po_description"])}<br><span class="iq-muted">'
                       f'{_num(row["po_qty"])} × {format_inr(row["po_unit_price"])} = {format_inr(row["po_amount"])}</span>')
        else:
            po_side = '<b style="color:#B45309">Not on the PO</b>'
        amount = row.get("variance_amount")
        pct = row.get("variance_pct")
        variance = "—" if amount is None else ("+" if amount > 0 else "") + format_inr(amount)
        variance += f" ({pct:+.1f}%)" if pct is not None else ""
        flag = ' class="flag"' if not row["matched"] or (amount or 0) > 0 else ""
        rows.append(f"<tr{flag}><td>{invoice_side}</td><td>{po_side}</td><td>{variance}</td></tr>")
    st.markdown(f'<div class="iq-muted" style="margin-bottom:6px">Compared with {escape(run["po_number"])}</div>'
                '<table class="iq-table"><tr><th>Invoice line</th><th>PO line</th><th>Variance</th></tr>'
                f'{"".join(rows)}</table>', unsafe_allow_html=True)


def audit_tab(full):
    """Every step with its status, duration and message."""
    st.markdown(f'<div class="iq-card">{components.step_rows(full["steps"])}</div>', unsafe_allow_html=True)


def original_invoice(run_id):
    st.markdown('<div class="iq-section">ORIGINAL INVOICE</div>', unsafe_allow_html=True)
    try:
        st.image(api_client.get_preview(run_id), width="stretch")
    except (api_client.ServerUnavailable, api_client.ApiError) as e:
        st.caption(f"Preview not available: {e}")


def _plain_badge(text):
    """A grey badge for runs without a decision (error / still running)."""
    return f'<span class="iq-badge" style="background:#64748B;color:#fff">{text}</span>'


def _num(x):
    return "—" if x is None else f"{x:g}"


# ------------------------------------------------------------------ page

st.page_link("pages/2_Dashboard.py", label="← Back to dashboard")

try:
    run_id = choose_run()
    full = api_client.get_run(run_id)
except api_client.ServerUnavailable as e:
    st.warning(str(e))
    st.stop()
except api_client.ApiError as e:
    if e.status_code == 404:
        st.session_state.pop("run_id", None)
        st.info("That run no longer exists (the demo data may have been reset).")
        st.page_link("pages/2_Dashboard.py", label="Go to the dashboard →")
    else:
        st.error(str(e))
    st.stop()

header(full)
if full["run"]["status"] == "error":
    st.error(f"This run could not be processed: {full['run'].get('error') or 'unknown error'}. "
             "The Audit trail tab shows which step failed. No decision was made, so PO balances are unchanged.")
elif full["run"]["status"] == "processing":
    st.info("This run is still being processed.")
    if st.button("Refresh"):
        st.rerun()
st.write("")

left, right = st.columns([1.6, 1], gap="large")
with left:
    why, fields, po, audit = st.tabs(["Why", "Extracted fields", "PO match", "Audit trail"])
    with why:
        why_tab(full)
    with fields:
        fields_tab(full)
    with po:
        po_tab(full)
    with audit:
        audit_tab(full)
with right:
    original_invoice(run_id)
