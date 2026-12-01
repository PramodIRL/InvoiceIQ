"""InvoiceIQ frontend (Streamlit). Run with:  streamlit run frontend/app.py

This file sets up the page, the CSS and the sidebar, then runs the page the user
picked. The backend must be running (see api_client.API_URL).
"""
import streamlit as st

import components

st.set_page_config(layout="wide", page_title="InvoiceIQ")

pages = [
    st.Page("pages/1_Process_invoice.py", title="Process invoice", default=True),
    st.Page("pages/2_Dashboard.py", title="Dashboard"),
    st.Page("pages/3_Run_detail.py", title="Run detail"),
]
# position="hidden": we draw our own links in components.sidebar(), under the logo.
current = st.navigation(pages, position="hidden")

components.inject_css()
components.sidebar()
current.run()
