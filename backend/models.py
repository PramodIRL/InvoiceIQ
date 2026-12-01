"""Pydantic models for what the AI extracts from an invoice.

The AI's raw JSON goes through ExtractedInvoice.model_validate(...). The
validators here tidy the values (numbers as floats, dates as YYYY-MM-DD,
empty strings as None) so the rest of the code can trust the types.
"""
import re
from datetime import datetime

from pydantic import BaseModel, Field, field_validator, model_validator

# Field names whose value is money (converted to float).
AMOUNT_FIELDS = ("subtotal", "tax_total", "total")


def to_number(raw):
    """Turn a number-like value into a float.

    12000 -> 12000.0, "12,000.00" -> 12000.0, "Rs. 12,000" -> 12000.0,
    None or "" -> None. Raises ValueError if it is not a number at all.
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    text = re.sub(r"(?i)rs\.?|inr|₹", "", text)   # currency markers (before removing dots!)
    text = text.replace(",", "").replace(" ", "")
    if text == "":
        return None
    return float(text)  # raises ValueError for things like "abc"


def empty_to_none(raw):
    """Strip strings and turn "" into None. Other values pass through."""
    if isinstance(raw, str):
        raw = raw.strip()
        return raw or None
    return raw


class Extracted(BaseModel):
    """One header field: the value read, how sure the AI is, and the text it read."""
    value: str | float | None = None
    confidence: float = Field(default=0.0, ge=0, le=1)
    evidence: str | None = None

    @field_validator("value", "evidence", mode="before")
    @classmethod
    def _blank_is_none(cls, v):
        return empty_to_none(v)

    @model_validator(mode="after")
    def _missing_means_zero_confidence(self):
        """A value that is not there cannot be read with any confidence."""
        if self.value is None:
            self.confidence = 0.0
        return self


class LineItem(BaseModel):
    """One row of the invoice's line table."""
    description: str | None = None
    qty: float | None = None
    unit_price: float | None = None
    amount: float | None = None

    @field_validator("description", mode="before")
    @classmethod
    def _blank_description(cls, v):
        return empty_to_none(v)

    @field_validator("qty", "unit_price", "amount", mode="before")
    @classmethod
    def _numbers(cls, v):
        return to_number(v)


class ExtractedInvoice(BaseModel):
    """Everything the AI reads from one invoice (CLAUDE.md section 7)."""
    vendor_name: Extracted = Field(default_factory=Extracted)
    vendor_gstin: Extracted = Field(default_factory=Extracted)
    invoice_number: Extracted = Field(default_factory=Extracted)
    invoice_date: Extracted = Field(default_factory=Extracted)   # value is YYYY-MM-DD
    po_number: Extracted = Field(default_factory=Extracted)
    subtotal: Extracted = Field(default_factory=Extracted)
    tax_total: Extracted = Field(default_factory=Extracted)
    total: Extracted = Field(default_factory=Extracted)
    line_items: list[LineItem] = Field(default_factory=list)
    tax_inclusive: bool = False
    currency: str | None = None

    @field_validator("currency", mode="before")
    @classmethod
    def _blank_currency(cls, v):
        if isinstance(v, dict):   # some models answer {"value": "INR", ...} like the header fields
            v = v.get("value")
        return empty_to_none(v)

    @field_validator("tax_inclusive", mode="before")
    @classmethod
    def _to_bool(cls, v):
        """true/false, also from {"value": ...}, "yes"/"no" or "true"/"false". Unclear → False
        (prices before tax is the normal case, and the math check verifies it anyway)."""
        if isinstance(v, dict):
            v = v.get("value")
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            return bool(v)
        return str(v or "").strip().lower() in ("true", "yes", "y", "1", "inclusive")

    @field_validator("line_items", mode="before")
    @classmethod
    def _null_means_no_lines(cls, v):
        return [] if v is None else v

    @field_validator("vendor_name", "vendor_gstin", "invoice_number", "po_number", mode="after")
    @classmethod
    def _text_values(cls, field):
        """Text fields keep their value as a string (e.g. a GSTIN is never a number)."""
        if isinstance(field.value, float):
            field.value = f"{field.value:g}"
        return field

    @field_validator(*AMOUNT_FIELDS, mode="after")
    @classmethod
    def _amount_values(cls, field):
        """Money fields become floats. Unreadable → None, confidence 0, with a note."""
        try:
            field.value = to_number(field.value)
        except ValueError:
            field.evidence = f"Could not read '{field.value}' as a number. {field.evidence or ''}".strip()
            field.value = None
            field.confidence = 0.0
        return field

    @field_validator("invoice_date", mode="after")
    @classmethod
    def _date_value(cls, field):
        """Date must be YYYY-MM-DD. Anything else → None, confidence 0, with a note."""
        if field.value is None:
            return field
        raw = str(field.value)
        try:
            datetime.strptime(raw, "%Y-%m-%d")
            field.value = raw
        except ValueError:
            field.evidence = f"Date '{raw}' is not YYYY-MM-DD. {field.evidence or ''}".strip()
            field.value = None
            field.confidence = 0.0
        return field
