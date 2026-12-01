"""RunContext: everything the 9 pipeline steps share while one invoice is processed."""
from dataclasses import dataclass, field
from datetime import date


@dataclass
class Finding:
    """One fact a step discovered. Severity decides the outcome (see decision.py)."""
    step_no: int
    code: str          # e.g. "PO_CLOSED"
    severity: str      # "info" | "review" | "reject" | "block"
    message: str       # plain English with real numbers
    details: dict = field(default_factory=dict)


@dataclass
class RunContext:
    """Filled in step by step. Later steps read what earlier steps found."""
    run_id: int
    file_path: str
    file_hash: str
    source_type: str | None = None     # "text" | "scanned", set by step 2
    text: str = ""
    images: list = field(default_factory=list)
    invoice: object = None             # ExtractedInvoice, set by step 3
    vendor: dict | None = None         # vendors row, set by step 6
    po: dict | None = None             # purchase_orders row, set by step 8
    po_source: str | None = None       # "stated" | "inferred"
    po_remaining: float | None = None  # PO total minus approved invoices
    line_matches: list = field(default_factory=list)   # set by step 9
    findings: list = field(default_factory=list)
    today: date = field(default_factory=date.today)    # fixed in tests

    def add(self, step_no, code, severity, message, **details):
        """Record a finding."""
        self.findings.append(Finding(step_no, code, severity, message, details))

    def missing(self, *needs):
        """Return the needs that are NOT met (empty list = step can run)."""
        available = {
            "document": self.source_type is not None,
            "invoice": self.invoice is not None,
            "vendor": self.vendor is not None,
            "po": self.po is not None,
            "po_open": self.po is not None and (self.po_remaining or 0) > 0,
        }
        return [need for need in needs if not available[need]]

    def has(self, *needs):
        """True if every need is met, e.g. ctx.has("invoice", "vendor")."""
        return not self.missing(*needs)

    def findings_for(self, step_no):
        return [f for f in self.findings if f.step_no == step_no]
