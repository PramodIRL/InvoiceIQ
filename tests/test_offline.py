"""Guard: the test suite can never reach a real AI provider."""
import pytest

from backend import config
from backend.pipeline import extractor


@pytest.mark.parametrize("provider", ["gemini", "claude", "groq"])
def test_uncached_extraction_hits_the_blocker_not_the_ai(monkeypatch, provider):
    monkeypatch.setattr(config, "AI_PROVIDER", provider)
    doc = {"source_type": "text", "text": "some invoice text", "images": []}
    with pytest.raises(RuntimeError, match="AI call attempted in tests"):
        extractor.extract(doc, file_hash="not-in-the-cache")


class FakeResponse:
    """Just enough of a requests.Response to test Groq's error handling offline."""

    def __init__(self, status_code, message="", headers=None):
        self.status_code = status_code
        self.headers = headers or {}
        self.text = message
        self._message = message

    def json(self):
        return {"error": {"message": self._message}}


def test_groq_rate_limit_is_retried_with_the_suggested_wait():
    with pytest.raises(extractor._Retryable) as caught:
        extractor._handle_groq_error(FakeResponse(429, "rate limit", {"retry-after": "7"}))
    assert caught.value.wait_seconds == 7


def test_groq_bad_key_is_a_plain_message_without_the_key():
    with pytest.raises(extractor.ExtractionFailed, match="GROQ_API_KEY was rejected"):
        extractor._handle_groq_error(FakeResponse(401, "Invalid API Key"))


def test_groq_unknown_model_names_the_setting_to_change():
    with pytest.raises(extractor.ExtractionFailed, match="GROQ_MODEL"):
        extractor._handle_groq_error(FakeResponse(404, "The model `x` does not exist"))


def test_groq_refuses_scans_with_too_many_pages_clearly():
    doc = {"source_type": "scanned", "text": "", "images": [b"png"] * (extractor.GROQ_MAX_IMAGES + 1)}
    with pytest.raises(extractor.ExtractionFailed, match="Split the PDF"):
        extractor._groq_request(doc)
