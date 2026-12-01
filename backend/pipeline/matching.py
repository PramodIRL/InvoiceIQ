"""Pure helper functions: no database, no AI. Easy to unit-test."""
import re

from rapidfuzz import fuzz, utils

from backend.config import LINE_MATCH, TOLERANCE_ABS, TOLERANCE_PCT, VENDOR_NAME_MATCH

# Company-type words that say nothing about WHO the vendor is.
COMPANY_WORDS = {"pvt", "private", "ltd", "limited", "llp", "inc", "co"}


def normalise_invoice_no(raw):
    """"SOS/24-25/0412" and "SOS-24-25-412" → "SOS2425412" (same invoice)."""
    if not raw:
        return None
    parts = re.split(r"[^A-Za-z0-9]+", raw.upper())
    return "".join(p.lstrip("0") or "0" for p in parts if p)


def within_tolerance(amount, allowed):
    """True if amount is at most `allowed`, or over it by ≤ 2% AND ≤ ₹5,000."""
    over = amount - allowed
    if over <= 0:
        return True
    return over <= TOLERANCE_ABS and over <= allowed * TOLERANCE_PCT


def similarity(a, b):
    """0–100 text similarity, ignoring case, punctuation and word order."""
    if not a or not b:
        return 0.0
    return fuzz.token_sort_ratio(a, b, processor=utils.default_process)


def clean_vendor_name(name):
    """"Sharma Office Supplies Pvt. Ltd." → "sharma office supplies"."""
    if not name:
        return ""
    words = re.sub(r"[^a-z0-9 ]+", " ", name.lower()).split()
    return " ".join(w for w in words if w not in COMPANY_WORDS)


def best_vendor_match(name, vendors):
    """Best vendor by cleaned name. Returns (vendor or None, score).

    vendor is None when the best score is below VENDOR_NAME_MATCH (90).
    """
    best, best_score = None, 0.0
    for vendor in vendors:
        score = similarity(clean_vendor_name(name), clean_vendor_name(vendor["name"]))
        if score > best_score:
            best, best_score = vendor, score
    return (best if best_score >= VENDOR_NAME_MATCH else None), best_score


def best_line_match(description, po_lines):
    """Best PO line for one invoice line. Returns (po_line or None, score).

    po_line is None when the best score is below LINE_MATCH (80).
    """
    best, best_score = None, 0.0
    for po_line in po_lines:
        score = similarity(description, po_line["description"])
        if score > best_score:
            best, best_score = po_line, score
    return (best if best_score >= LINE_MATCH else None), best_score


def score_po_candidate(subtotal, invoice_descriptions, remaining, po_descriptions):
    """How well an invoice fits a PO, 0–1 (CLAUDE.md section 8).

    score = 0.5 × amount_score + 0.5 × line_score
    amount_score = 1 − |subtotal − remaining| / max(subtotal, remaining)
    line_score   = average over invoice lines of the best similarity/100 to a PO line
    """
    if subtotal and remaining and max(subtotal, remaining) > 0:
        amount_score = max(0.0, 1 - abs(subtotal - remaining) / max(subtotal, remaining))
    else:
        amount_score = 0.0

    if invoice_descriptions and po_descriptions:
        best_each = [max(similarity(d, p) for p in po_descriptions) / 100 for d in invoice_descriptions]
        line_score = sum(best_each) / len(best_each)
    else:
        line_score = 0.0

    return 0.5 * amount_score + 0.5 * line_score


def format_inr(amount):
    """Indian grouping: 291991 → "₹2,91,991", 2290.5 → "₹2,290.50", -450 → "-₹450"."""
    if amount is None:
        return "–"
    sign = "-" if amount < 0 else ""
    amount = round(abs(amount), 2)
    whole = int(amount)
    paise = round((amount - whole) * 100)

    digits = str(whole)
    if len(digits) > 3:
        head, last3 = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups) + "," + last3

    return f"{sign}₹{digits}" + (f".{paise:02d}" if paise else "")


def format_pct(part, whole):
    """Percentage with one decimal: (450, 25000) → "1.8%"."""
    if not whole:
        return "–"
    return f"{part / whole * 100:.1f}%"
