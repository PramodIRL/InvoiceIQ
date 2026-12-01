"""Dashboard: totals, recent runs (filterable), and PO balances."""
from html import escape

import streamlit as st

import api_client
import components
from components import format_inr

FILTERS = {   # label → decision passed to list_runs (None = all)
    "All": None, "Approved": "APPROVED", "Needs review": "NEEDS_REVIEW",
    "Rejected": "REJECTED", "Blocked": "BLOCKED",
}
COUNT_KEYS = {"All": "processed", "Approved": "approved", "Needs review": "needs_review",
              "Rejected": "rejected", "Blocked": "blocked"}
TILE_COLOURS = {"Processed": "#475569", "Approved": "#15803D", "Needs review": "#B45309",
                "Rejected": "#B91C1C", "Blocked": "#334155", "Approved value": "#475569"}


def tiles(summary):
    """Six number tiles."""
    values = [
        ("Processed", summary["processed"]), ("Approved", summary["approved"]),
        ("Needs review", summary["needs_review"]), ("Rejected", summary["rejected"]),
        ("Blocked", summary["blocked"]), ("Approved value", format_inr(summary["approved_value"])),
    ]
    for col, (label, value) in zip(st.columns(6), values):
        col.markdown(f'<div class="iq-tile"><div class="lbl" style="color:{TILE_COLOURS[label]}">{label}</div>'
                     f'<div class="num">{value}</div></div>', unsafe_allow_html=True)


def open_run(run_id):
    """Button callback: remember the run and go to Run detail."""
    st.session_state["run_id"] = run_id
    st.switch_page("pages/3_Run_detail.py")


def runs_table(runs):
    """One row per run. The file name is a button that opens Run detail."""
    widths = [0.6, 1.7, 1.6, 1.2, 0.9, 1.0, 2.6]
    headers = ["Time", "File", "Vendor", "Invoice no.", "Total", "Status", "Reason"]
    for col, h in zip(st.columns(widths), headers):
        col.markdown(f'<div class="iq-th">{h}</div>', unsafe_allow_html=True)

    for run in runs:
        cols = st.columns(widths, vertical_alignment="center")
        started = components.local_time(run["started_at"])
        cols[0].markdown(f'<div class="iq-cell iq-muted">{started:%H:%M}</div>', unsafe_allow_html=True)
        if cols[1].button(run["file_name"], key=f"open_{run['run_id']}", type="tertiary"):
            open_run(run["run_id"])
        cells = [
            escape(run.get("vendor_display") or "—"),
            escape(run.get("invoice_number") or "—"),
            format_inr(run.get("total")),
            components.status_badge(run["decision"]) if run.get("decision")
            else f'<span class="iq-muted">{escape(run["status"])}</span>',
            escape(run.get("headline") or "—"),
        ]
        for col, html in zip(cols[2:], cells):
            col.markdown(f'<div class="iq-cell">{html}</div>', unsafe_allow_html=True)


def po_note(po):
    """'Fully billed (2 invoices)', '+₹450 in tolerance', '₹20,000 open', '₹61,800 pending review'."""
    parts = []
    if po["fully_billed"]:
        extras = []
        if po["approved_invoices"] > 1:
            extras.append(f"{po['approved_invoices']} invoices")
        over = po["approved"] - po["total"]
        if over > 0:
            extras.append(f"+{format_inr(over)} in tolerance")
        parts.append("Fully billed" + (f" ({', '.join(extras)})" if extras else ""))
    elif po["approved"] > 0 or not po["pending_review"]:
        parts.append(f"{format_inr(po['remaining'])} open")
    if po["pending_review"]:
        # Pending review is shown separately, never subtracted from the balance.
        parts.append(f'<span class="iq-pending">{format_inr(po["pending_review"])} pending review</span>')
    return " · ".join(parts)


def po_panel(pos):
    """A progress bar per PO: green when fully billed, indigo while partly billed."""
    rows = []
    for po in pos:
        share = min(po["approved"] / po["total"], 1) if po["total"] else 0
        colour = "#16A34A" if po["fully_billed"] else components.ACCENT
        rows.append(
            f'<div class="iq-po"><div class="name"><b>{escape(po["po_number"])}</b>'
            f'<small>{escape(po["vendor_name"])}</small></div>'
            f'<div class="bar"><div style="width:{share * 100:.1f}%;background:{colour}"></div></div>'
            f'<div class="amt">{format_inr(po["approved"])} / {format_inr(po["total"])}</div>'
            f'<div class="note">{po_note(po)}</div></div>'
        )
    st.markdown("".join(rows), unsafe_allow_html=True)


# ------------------------------------------------------------------ page

head, action = st.columns([4, 1], vertical_alignment="bottom")
head.title("Dashboard")
head.caption("Every invoice processed, its decision and why.")
action.page_link("pages/1_Process_invoice.py", label="+ Process invoice")

try:
    summary = api_client.get_dashboard()
    pos = api_client.get_pos()
except api_client.ServerUnavailable as e:
    st.warning(str(e))
    st.stop()
except api_client.ApiError as e:
    st.error(str(e))
    st.stop()

tiles(summary)
st.write("")

with st.container(border=True):
    title, pills = st.columns([1, 3], vertical_alignment="center")
    title.markdown("**Recent runs**")
    choice = pills.segmented_control(
        "Filter", list(FILTERS), default="All", required=True, label_visibility="collapsed",
        format_func=lambda label: f"{label} {summary[COUNT_KEYS[label]]}",
    )
    try:
        runs = api_client.list_runs(FILTERS[choice])
    except (api_client.ServerUnavailable, api_client.ApiError) as e:
        st.warning(str(e))
        runs = []
    if runs:
        runs_table(runs)
    else:
        st.caption("No runs yet. Process an invoice to see it here." if choice == "All"
                   else f"No runs with status “{choice}”.")

with st.container(border=True):
    st.markdown("**PO balances**")
    st.caption("Only approved invoices use up a PO. Pending review amounts are shown separately.")
    po_panel(pos)
