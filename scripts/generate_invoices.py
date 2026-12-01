"""Generate the 13 demo invoice PDFs (CLAUDE.md section 6).

Run from the project root:  python scripts/generate_invoices.py

Each invoice is drawn with reportlab as an Indian GST tax invoice.
"Scanned" invoices (02 and 08) are then turned into image-only PDFs with
PyMuPDF, so pdfplumber finds (almost) no text in them.
"""
from datetime import date
from io import BytesIO
from pathlib import Path

import pymupdf as fitz  # PyMuPDF (the old "import fitz" name is deprecated)
import pdfplumber
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "demo_invoices"

BUYER = ["Demo Buyer Pvt Ltd", "Plot 12, MIDC Andheri East", "Mumbai, Maharashtra 400093"]

VENDORS = {
    "sharma": {
        "name": "Sharma Office Supplies",
        "gstin": "27AABCS1234F1Z5",
        "address": "14 Lamington Road, Grant Road, Mumbai, Maharashtra 400007",
    },
    "technova": {
        "name": "TechNova Solutions",
        "gstin": "29AAFCT7781Q1Z2",
        "address": "3rd Floor, 88 Outer Ring Road, Bellandur, Bengaluru, Karnataka 560103",
    },
    "greenleaf": {
        "name": "Greenleaf Logistics",
        "gstin": "29AAGCG4521K1Z3",
        "address": "Survey No. 41, Hoskote Industrial Area, Bengaluru, Karnataka 562114",
    },
    "brightstar": {
        "name": "Bright Star Traders",
        "gstin": "07AAHFB3321L1Z9",
        "address": "B-27 Naraina Industrial Area Phase II, New Delhi, Delhi 110028",
    },
    "quickprint": {
        "name": "QuickPrint Services",
        "gstin": "27AAKFQ0099M1Z8",
        "address": "Shop 5, Shivaji Nagar, Pune, Maharashtra 411005",
    },
}

CHAIR = "Office chair ergonomic mesh"

# One dict per invoice, copied from the table in CLAUDE.md section 6.
# invoice_no / invoice_date / po = None means "completely absent from the PDF".
# subtotal / gst / total are the PRINTED values (10_bad_math prints a wrong subtotal on purpose).
INVOICES = [
    {"file": "01_normal", "vendor": "sharma", "invoice_no": "SOS/24-25/0412",
     "invoice_date": date(2026, 11, 20), "po": "PO-1001",
     "lines": [("A4 Notebook 200pg", 200, 60)], "subtotal": 12000, "gst": 2160, "total": 14160},
    {"file": "02_duplicate_resend", "vendor": "sharma", "invoice_no": "SOS-24-25-412",
     "invoice_date": date(2026, 11, 20), "po": "PO-1001", "scanned": True,
     "lines": [("A4 Notebook 200pg", 200, 60)], "subtotal": 12000, "gst": 2160, "total": 14160},
    {"file": "03_missing_fields", "vendor": "sharma", "invoice_no": None,
     "invoice_date": None, "po": None,
     "lines": [("Sticky notes pack", 100, 80)], "subtotal": 8000, "gst": 1440, "total": 9440},
    {"file": "04_freight_extra", "vendor": "greenleaf", "invoice_no": "GL/889",
     "invoice_date": date(2026, 11, 24), "po": "PO-1004",
     "lines": [("Warehouse storage - Nov", 1, 40000), ("Last-mile delivery", 200, 100),
               ("Freight charges", 1, 1800)],
     "subtotal": 61800, "gst": 11124, "total": 72924},
    {"file": "04b_rounding", "vendor": "greenleaf", "invoice_no": "GL/874",
     "invoice_date": date(2026, 11, 10), "po": "PO-1003",
     "lines": [("Pallet storage - Oct", 1, 25450)], "subtotal": 25450, "gst": 4581, "total": 30031},
    {"file": "05a_split", "vendor": "technova", "invoice_no": "TN/1158",
     "invoice_date": date(2026, 11, 15), "po": "PO-1002",
     "lines": [(CHAIR, 30, 4000)], "subtotal": 120000, "gst": 21600, "total": 141600},
    {"file": "05b_split", "vendor": "technova", "invoice_no": "TN/1172",
     "invoice_date": date(2026, 11, 22), "po": "PO-1002",
     "lines": [(CHAIR, 20, 4000)], "subtotal": 80000, "gst": 14400, "total": 94400},
    {"file": "05c_split", "vendor": "technova", "invoice_no": "TN/1189",
     "invoice_date": date(2026, 11, 26), "po": "PO-1002",
     "lines": [(CHAIR, 10, 4000)], "subtotal": 40000, "gst": 7200, "total": 47200},
    {"file": "06_unknown_vendor", "vendor": "brightstar", "invoice_no": "BST/077",
     "invoice_date": date(2026, 11, 25), "po": None,
     "lines": [("Packaging cartons", 400, 70)], "subtotal": 28000, "gst": 5040, "total": 33040},
    {"file": "07_no_po", "vendor": "sharma", "invoice_no": "SOS/24-25/0430",
     "invoice_date": date(2026, 11, 27), "po": None,
     "lines": [("Desk organiser set", 50, 370)], "subtotal": 18500, "gst": 3330, "total": 21830},
    {"file": "08_scanned", "vendor": "sharma", "invoice_no": "SOS/24-25/0419",
     "invoice_date": date(2026, 11, 21), "po": "PO-1005", "scanned": True,
     "lines": [("Whiteboard markers (box)", 100, 100)], "subtotal": 10000, "gst": 1800, "total": 11800},
    {"file": "09_blocked_vendor", "vendor": "quickprint", "invoice_no": "QP/552",
     "invoice_date": date(2026, 11, 23), "po": None,
     "lines": [("Flyers printing", 1000, 5)], "subtotal": 5000, "gst": 900, "total": 5900},
    {"file": "10_bad_math", "vendor": "technova", "invoice_no": "TN/1204",
     "invoice_date": date(2026, 11, 28), "po": None,
     "lines": [("Laptop stand", 30, 1000), ("Wireless keyboard", 15, 1000)],
     "subtotal": 47000, "gst": 8460, "total": 55460},  # lines add up to 45,000 on purpose
]


def inr(amount):
    """Format a number the Indian way with 2 decimals: 141600 -> '1,41,600.00'."""
    whole, decimals = f"{amount:.2f}".split(".")
    if len(whole) > 3:
        head, last3 = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups) + "," + last3
    return f"{whole}.{decimals}"


def build_pdf_bytes(inv):
    """Draw one invoice with reportlab and return the PDF as bytes."""
    vendor = VENDORS[inv["vendor"]]
    styles = getSampleStyleSheet()
    small = ParagraphStyle("small", parent=styles["Normal"], fontSize=9, leading=12)
    vendor_style = ParagraphStyle("vendor", parent=styles["Title"], fontSize=18, alignment=0, spaceAfter=2)
    title_style = ParagraphStyle("title", parent=styles["Heading2"], alignment=1, spaceBefore=8)

    story = [
        Paragraph(vendor["name"], vendor_style),
        Paragraph(vendor["address"], small),
        Paragraph(f"<b>GSTIN:</b> {vendor['gstin']}", small),
        Paragraph("TAX INVOICE", title_style),
    ]

    # Invoice details: only print the fields this invoice actually has.
    details = []
    if inv["invoice_no"]:
        details.append(f"<b>Invoice No:</b> {inv['invoice_no']}")
    if inv["invoice_date"]:
        details.append(f"<b>Invoice Date:</b> {inv['invoice_date'].strftime('%d-%b-%Y')}")
    if inv["po"]:
        details.append(f"<b>PO Ref:</b> {inv['po']}")
    bill_to = "<b>Bill To:</b><br/>" + "<br/>".join(BUYER)

    header = Table(
        [[Paragraph(bill_to, small), Paragraph("<br/>".join(details), small)]],
        colWidths=[95 * mm, 85 * mm],
    )
    header.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, colors.black),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.black),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story += [header, Spacer(1, 6 * mm)]

    # Line items table.
    rows = [["S.No", "Description", "Qty", "Rate (Rs.)", "Amount (Rs.)"]]
    for i, (desc, qty, rate) in enumerate(inv["lines"], start=1):
        rows.append([str(i), desc, str(qty), inr(rate), inr(qty * rate)])
    lines_table = Table(rows, colWidths=[14 * mm, 76 * mm, 22 * mm, 32 * mm, 36 * mm])
    lines_table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E5E7EB")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
    ]))
    story += [lines_table, Spacer(1, 4 * mm)]

    # Totals: GST 18% split equally into CGST 9% + SGST 9%.
    half_gst = inv["gst"] / 2
    totals = Table(
        [
            ["Taxable Value", inr(inv["subtotal"])],
            ["CGST @ 9%", inr(half_gst)],
            ["SGST @ 9%", inr(half_gst)],
            ["Grand Total (Rs.)", inr(inv["total"])],
        ],
        colWidths=[50 * mm, 36 * mm],
        hAlign="RIGHT",
    )
    totals.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#E5E7EB")),
    ]))
    story += [
        totals,
        Spacer(1, 12 * mm),
        Paragraph(f"For <b>{vendor['name']}</b>", small),
        Spacer(1, 10 * mm),
        Paragraph("Authorised Signatory", small),
    ]

    buffer = BytesIO()
    # invariant=1: no creation time or random ID inside the PDF, so the same invoice
    # always gives the same bytes → the same hash → the extraction cache keeps working.
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                      topMargin=15 * mm, bottomMargin=15 * mm, invariant=1).build(story)
    return buffer.getvalue()


def to_scanned(pdf_bytes):
    """Turn a PDF into an image-only PDF (grayscale, ~110 dpi), like a scan."""
    original = fitz.open(stream=pdf_bytes, filetype="pdf")
    scanned = fitz.open()
    for page in original:
        pix = page.get_pixmap(dpi=110, colorspace=fitz.csGRAY)
        new_page = scanned.new_page(width=page.rect.width, height=page.rect.height)
        new_page.insert_image(new_page.rect, pixmap=pix)
    scanned.set_metadata({})                 # no creation date stamped in
    data = scanned.tobytes(no_new_id=True)   # no random file ID → same bytes every time
    original.close()
    scanned.close()
    return data


def count_chars(path):
    """Non-whitespace characters pdfplumber can read, and page count."""
    with pdfplumber.open(path) as pdf:
        text = "".join(page.extract_text() or "" for page in pdf.pages)
        return sum(1 for c in text if not c.isspace()), len(pdf.pages)


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print(f"{'File':<28} {'Type':<8} {'Pages':>5} {'Chars':>6}")
    for inv in INVOICES:
        pdf_bytes = build_pdf_bytes(inv)
        if inv.get("scanned"):
            pdf_bytes = to_scanned(pdf_bytes)
        path = OUT_DIR / f"{inv['file']}.pdf"
        path.write_bytes(pdf_bytes)
        chars, pages = count_chars(path)
        kind = "scanned" if inv.get("scanned") else "text"
        print(f"{path.name:<28} {kind:<8} {pages:>5} {chars:>6}")
    print(f"\n{len(INVOICES)} PDFs written to {OUT_DIR}")
    print("Output is byte-identical on every run, so the extraction cache stays valid.")


if __name__ == "__main__":
    main()
