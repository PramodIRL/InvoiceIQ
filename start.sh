#!/usr/bin/env bash
# Start the InvoiceIQ backend (used by Render; also works locally).
#
# Why reseed on every start? Free hosting (Render free plan) has no persistent disk:
# every restart, deploy or wake-up from sleep starts from a fresh copy of the repo,
# so the SQLite file is gone anyway. Reseeding gives a clean, known demo state
# (4 vendors, 6 POs, no runs). The extraction cache is in the repo, so no AI calls
# are needed for the demo invoices.
#
# Locally this WIPES data/invoiceiq.db: for local work use
#   uvicorn backend.main:app --reload --port 8000   instead.
set -e

python -m backend.seed
exec uvicorn backend.main:app --host 0.0.0.0 --port "${PORT:-8000}"
