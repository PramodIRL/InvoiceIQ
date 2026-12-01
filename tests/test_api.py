"""The HTTP API, through FastAPI's TestClient (start-up/lifespan included)."""
import time

import pytest
from fastapi.testclient import TestClient

from backend import config
from backend.main import app
from tests.conftest import demo_pdf


@pytest.fixture
def client(conn):
    with TestClient(app) as test_client:   # "with" runs the lifespan (init_db, seed, stale runs)
        yield test_client


def test_upload_returns_202_and_the_run_finishes(client):
    pdf = demo_pdf("01_normal").read_bytes()
    response = client.post("/runs", files={"file": ("01_normal.pdf", pdf, "application/pdf")})
    assert response.status_code == 202
    run_id = response.json()["run_id"]

    # TestClient runs background tasks before returning, but poll briefly anyway.
    deadline = time.monotonic() + 5
    while True:
        run = client.get(f"/runs/{run_id}").json()["run"]
        if run["status"] != "processing" or time.monotonic() > deadline:
            break
        time.sleep(0.1)
    assert run["status"] == "done"
    assert run["decision"] == "APPROVED"


def test_non_pdf_is_rejected(client):
    response = client.post("/runs", files={"file": ("notes.txt", b"just some text", "text/plain")})
    assert response.status_code == 400
    assert response.json()["detail"] == "That file is not a PDF."


def test_missing_run_is_404(client):
    response = client.get("/runs/999")
    assert response.status_code == 404
    assert "999" in response.json()["detail"]


def test_demo_run_rejects_names_that_are_not_demo_files(client):
    assert client.post("/demo/run/CLAUDE.md").status_code == 404


def test_api_token_is_required_when_set(client, monkeypatch):
    monkeypatch.setattr(config, "API_TOKEN", "test-token")
    assert client.get("/dashboard").status_code == 401
    assert client.get("/dashboard", headers={"X-API-Token": "wrong"}).status_code == 401
    assert client.get("/dashboard", headers={"X-API-Token": "test-token"}).status_code == 200
    assert client.get("/health").status_code == 200   # health stays open
