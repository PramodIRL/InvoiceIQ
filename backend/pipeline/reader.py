"""Read a PDF: get its text, or page images if it is a scan."""
import hashlib

import pdfplumber
import pymupdf  # PyMuPDF

from backend import config

SCAN_DPI = 200


class UnreadableDocument(Exception):
    """The file is not a PDF, or it is damaged and cannot be opened."""


def hash_file(path):
    """SHA-256 of the file's bytes (same file → same hash)."""
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def read_pdf(path):
    """Read a PDF and decide whether it is a text PDF or a scan.

    Returns a dict:
      source_type  "text" or "scanned"
      pages        number of pages
      chars        non-whitespace characters pdfplumber found
      text         the text (text PDFs; "" for scans)
      images       list of PNG bytes, one per page (scans; [] for text PDFs)
    """
    with open(path, "rb") as f:
        if f.read(4) != b"%PDF":
            raise UnreadableDocument("This file is not a PDF.")

    try:
        with pdfplumber.open(path) as pdf:
            page_texts = [page.extract_text() or "" for page in pdf.pages]
    except Exception as e:
        raise UnreadableDocument(f"The PDF could not be opened ({type(e).__name__}).") from e

    pages = len(page_texts)
    if pages == 0:
        raise UnreadableDocument("The PDF has no pages.")

    text = "\n\n".join(page_texts)
    chars = sum(1 for c in text if not c.isspace())

    if chars >= config.MIN_CHARS_PER_PAGE * pages:
        return {"source_type": "text", "pages": pages, "chars": chars, "text": text, "images": []}

    # Too little text: treat it as a scan and send page pictures to the AI instead.
    return {"source_type": "scanned", "pages": pages, "chars": chars, "text": "",
            "images": render_pages_png(path)}


def render_pages_png(path, dpi=SCAN_DPI):
    """Render every page to PNG bytes with PyMuPDF."""
    try:
        with pymupdf.open(path) as doc:
            return [page.get_pixmap(dpi=dpi).tobytes("png") for page in doc]
    except Exception as e:
        raise UnreadableDocument(f"The PDF pages could not be rendered ({type(e).__name__}).") from e


def render_first_page_png(path, dpi=110):
    """Page 1 as PNG bytes, for the invoice preview in the UI."""
    try:
        with pymupdf.open(path) as doc:
            return doc[0].get_pixmap(dpi=dpi).tobytes("png")
    except Exception as e:
        raise UnreadableDocument(f"The PDF could not be rendered ({type(e).__name__}).") from e
