"""Process invoice: upload a PDF (or pick a demo), watch the 9 checks live, see the decision.

How it stays visible: the run_id lives in st.session_state, and the result is drawn
from it on EVERY rerun (outside the Run button's if-block). So clicking anything
else on the page redraws the same result instead of losing it.
"""
import time

import streamlit as st

import api_client
import components

POLL_SECONDS = 0.5
MAX_WAIT_SECONDS = 120


def start_run(uploaded, demo_name):
    """Start a run from the uploaded file, or else the chosen demo. Returns run_id or None."""
    try:
        if uploaded is not None:
            return api_client.start_run(uploaded.name, uploaded.getvalue())
        return api_client.run_demo(demo_name)
    except api_client.ServerUnavailable as e:
        st.warning(str(e))
    except api_client.ApiError as e:
        st.error(f"Could not start the run: {e}")
    return None


def show_run(run_id):
    """Draw the live stepper, polling every 0.5 s until the run is done; then the result."""
    left, right = st.columns([1.45, 1], gap="large")
    stepper_box = left.empty()
    with right:
        waiting = st.empty()
        waiting.caption("The decision appears here when all checks have finished.")

    deadline = time.monotonic() + MAX_WAIT_SECONDS
    while True:
        try:
            full = api_client.get_run(run_id)
        except api_client.ServerUnavailable as e:
            st.warning(str(e))
            return
        except api_client.ApiError as e:
            if e.status_code == 404:   # e.g. the demo data was reset
                st.session_state.pop("run_id", None)
                st.info("That run no longer exists. Start a new one above.")
            else:
                st.error(str(e))
            return

        stepper_box.markdown(components.stepper(full), unsafe_allow_html=True)
        if full["run"]["status"] != "processing":
            break
        if time.monotonic() > deadline:
            waiting.warning("This run is taking longer than 2 minutes. "
                            "Refresh the page later to see the result.")
            return
        time.sleep(POLL_SECONDS)

    waiting.empty()
    run = full["run"]
    with right:
        if run["status"] == "error":
            st.error(f"Processing failed: {run.get('error') or 'unknown error'}. "
                     "Check the backend console, then try again.")
            return
        st.markdown(components.decision_card(full), unsafe_allow_html=True)
        if st.button("Open run details →", key=f"details_{run_id}"):
            st.session_state["run_id"] = run_id   # Run detail reads the same key
            st.switch_page("pages/3_Run_detail.py")
        st.markdown(components.invoice_preview(full), unsafe_allow_html=True)


# ------------------------------------------------------------------ page

st.title("Process invoice")
st.caption("Upload a vendor invoice. Each check runs live, then the system gives a decision with reasons.")

top_left, top_right = st.columns([1.45, 1], gap="large")
with top_left:
    uploaded = st.file_uploader("Drop an invoice PDF here", type=["pdf"],
                                help="Text or scanned PDF · one invoice per file")
with top_right:
    try:
        demo_names = api_client.list_demo_invoices()
    except api_client.ServerUnavailable as e:
        st.warning(str(e))
        demo_names = []
    except api_client.ApiError as e:
        st.error(str(e))
        demo_names = []
    demo_name = st.selectbox("Or run a demo invoice", demo_names, disabled=uploaded is not None)
    if uploaded is not None:
        st.caption(f"Run will use the uploaded file: {uploaded.name}")
    run_clicked = st.button("Run", type="primary", disabled=uploaded is None and not demo_names)

if run_clicked:
    new_id = start_run(uploaded, demo_name)
    if new_id:
        st.session_state.run_id = new_id

# Drawn on every rerun from session_state, so the result survives other clicks.
if st.session_state.get("run_id"):
    show_run(st.session_state.run_id)
