"""Shared test setup. Tests run offline: a temporary database, the extraction cache, and NO AI calls."""
import pytest

from backend import config, db, seed
from backend.pipeline import extractor, reader


def _no_ai(*args, **kwargs):
    raise RuntimeError("AI call attempted in tests")


@pytest.fixture(autouse=True)
def offline(monkeypatch, tmp_path):
    """For EVERY test: AI calls fail loudly, uploads go to a temp folder, no step delay."""
    monkeypatch.setattr(extractor, "_extract_gemini", _no_ai)
    monkeypatch.setattr(extractor, "_extract_claude", _no_ai)
    monkeypatch.setattr(extractor, "_extract_groq", _no_ai)
    monkeypatch.setattr(config, "USE_EXTRACTION_CACHE", True)
    monkeypatch.setattr(config, "UPLOADS_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "API_TOKEN", None)   # tests that need a token set it themselves
    monkeypatch.setenv("STEP_DELAY_SECONDS", "0")


@pytest.fixture
def conn(monkeypatch, tmp_path):
    """A fresh, seeded database in a temp file (the real data/invoiceiq.db is never touched)."""
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    connection = db.connect()
    db.init_db(connection)
    seed.reset_and_seed(connection)
    yield connection
    connection.close()


def demo_pdf(name):
    """Path of a demo invoice. Skips the test if its extraction is not cached yet."""
    path = config.DEMO_INVOICES_DIR / f"{name}.pdf"
    if not path.exists() or not extractor.is_cached(reader.hash_file(path)):
        pytest.skip(f"{name}.pdf is not in the extraction cache: run python -m scripts.extract_all first")
    return path
