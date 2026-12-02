"""Every HTTP call from the UI to the backend lives here.

The frontend never imports backend code: it only talks to the API over HTTP.
"""
import os
import time

import requests

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
API_TOKEN = os.getenv("API_TOKEN", "")

TIMEOUT = 10          # seconds, normal calls
UPLOAD_TIMEOUT = 60   # seconds, uploads
RETRY_WAITS = [2, 4, 6, 8, 10]   # ≈ 30 s in total while the server wakes up

WAKING_UP = "Waking up the server, this can take ~30 seconds… Try again in a moment."


class ServerUnavailable(Exception):
    """The backend did not answer (not started yet, or a free host is waking up)."""


class ApiError(Exception):
    """The backend answered with an error (e.g. 400 'That file is not a PDF.')."""

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def _headers():
    return {"X-API-Token": API_TOKEN} if API_TOKEN else {}


def _request(method, path, timeout=TIMEOUT, **kwargs):
    """Send one request, retrying while the server is unreachable. Returns the response.

    GET requests are retried on any connection error or timeout. POST requests are
    retried only when the connection could not be made at all: if a POST timed out
    after reaching the server, it may already have created a run, and a retry would
    create a second one.
    """
    url = f"{API_URL}{path}"
    for attempt in range(len(RETRY_WAITS) + 1):
        try:
            response = requests.request(method, url, headers=_headers(), timeout=timeout, **kwargs)
            break
        except (requests.ConnectionError, requests.Timeout) as e:
            # ConnectionError = could not connect (also covers connect timeouts).
            # A ReadTimeout is NOT a ConnectionError: the request reached the server.
            safe_to_retry = method == "GET" or isinstance(e, requests.ConnectionError)
            if not safe_to_retry or attempt == len(RETRY_WAITS):
                raise ServerUnavailable(WAKING_UP) from e
            time.sleep(RETRY_WAITS[attempt])

    if response.status_code >= 400:
        raise ApiError(_error_message(response), response.status_code)
    return response


def _error_message(response):
    """The backend's {"detail": ...} text, in plain words."""
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    if isinstance(detail, str):
        return detail
    return f"The server returned an error ({response.status_code})."


# --- Runs ---

def wake_up():
    """GET /health, retried while a sleeping free server starts. Raises ServerUnavailable."""
    _request("GET", "/health")


def is_awake():
    """True if the server answers /health within 3 seconds (one try, no retries)."""
    try:
        return requests.get(f"{API_URL}/health", headers=_headers(), timeout=3).ok
    except (requests.ConnectionError, requests.Timeout):
        return False


def start_run(file_name, data):
    """Upload a PDF. Returns the new run_id (the pipeline runs in the background).

    Wakes the server first: an upload is not retried after a timeout (it may already have
    created a run), so it must only be sent once the server is awake.
    """
    wake_up()
    files = {"file": (file_name, data, "application/pdf")}
    return _request("POST", "/runs", timeout=UPLOAD_TIMEOUT, files=files).json()["run_id"]


def run_demo(name):
    """Run one demo invoice by file name. Returns the new run_id."""
    wake_up()
    return _request("POST", f"/demo/run/{requests.utils.quote(name)}").json()["run_id"]


def get_run(run_id):
    """Run + steps + findings + invoice lines + PO comparison."""
    return _request("GET", f"/runs/{int(run_id)}").json()


def list_runs(decision=None):
    params = {"decision": decision} if decision else {}
    return _request("GET", "/runs", params=params).json()


def get_preview(run_id):
    """PNG bytes of page 1 of the original invoice."""
    return _request("GET", f"/runs/{int(run_id)}/preview.png").content


# --- Dashboard, POs, config ---

def get_dashboard():
    return _request("GET", "/dashboard").json()


def get_pos():
    return _request("GET", "/pos").json()


def get_config():
    return _request("GET", "/config").json()


# --- Demo ---

def list_demo_invoices():
    return _request("GET", "/demo/invoices").json()


def reset_demo():
    return _request("POST", "/demo/reset").json()
