"""Guard: the test suite can never reach a real AI provider."""
import pytest

from backend.pipeline import extractor


def test_uncached_extraction_hits_the_blocker_not_the_ai():
    doc = {"source_type": "text", "text": "some invoice text", "images": []}
    with pytest.raises(RuntimeError, match="AI call attempted in tests"):
        extractor.extract(doc, file_hash="not-in-the-cache")
