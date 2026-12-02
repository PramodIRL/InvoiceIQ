"""InvoiceIQ frontend (Streamlit). Run with:  streamlit run frontend/app.py

This file sets up the page, the CSS and the sidebar, then runs the page the user
picked. The backend must be running (see api_client.API_URL).
"""
import streamlit as st

import api_client
import components

WAKING_MESSAGE = ("Waking up the server… The free host sleeps when nobody has used it for a while, "
                  "so the first visit can take up to a minute.")


def wait_for_server():
    """On the first visit, show a message while a sleeping backend starts (instead of a blank page)."""
    if st.session_state.get("server_awake"):
        return
    if not api_client.is_awake():
        with st.spinner(WAKING_MESSAGE):
            try:
                api_client.wake_up()
            except api_client.ServerUnavailable:
                st.warning("The server is still starting. Please wait a moment, then refresh the page.")
                st.stop()
    st.session_state["server_awake"] = True

st.set_page_config(layout="wide", page_title="InvoiceIQ")

pages = [
    st.Page("pages/1_Process_invoice.py", title="Process invoice", default=True),
    st.Page("pages/2_Dashboard.py", title="Dashboard"),
    st.Page("pages/3_Run_detail.py", title="Run detail"),
]
# position="hidden": we draw our own links in components.sidebar(), under the logo.
current = st.navigation(pages, position="hidden")

components.inject_css()
wait_for_server()
components.sidebar()
current.run()
