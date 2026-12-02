"""AI extraction: turn the PDF's text or page images into an ExtractedInvoice.

AI reads, rules decide: this file ONLY reads fields. It never judges them.

Order of work in extract():  cache check → provider call → Pydantic validation
→ save to cache → return.  Failures are never cached.
"""
import base64
import json
import logging
import re
import time

import httpx
import httpx2  # installed with google-genai, which sends its requests through httpx2
from pydantic import ValidationError

from backend import config
from backend.models import Extracted, ExtractedInvoice

log = logging.getLogger("invoiceiq")

SYSTEM_PROMPT = """You read ONE vendor invoice and record its fields. You are a careful data-entry clerk.

Rules:
1. Copy values exactly as printed. Never compute, correct or guess a value. If the printed
   subtotal does not match the line items, still record the printed subtotal.
2. If a field is not printed on the invoice, set its value to null and its confidence to 0.
3. Amounts and quantities are plain numbers: no currency symbols, no thousands separators
   (for example 12000.00, not "Rs. 12,000.00").
4. invoice_date: write the value as YYYY-MM-DD. Put the date exactly as printed in evidence.
5. For every header field give a confidence from 0 to 1 (how sure you are that you read it
   correctly) and evidence (the exact text you read it from).
6. vendor_name and vendor_gstin are the SELLER who issued the invoice, not the "Bill To" buyer.
7. Include every charge row, such as freight, packing or delivery, as a line item.
   Tax rows (CGST, SGST, IGST) are NOT line items.
8. tax_total is the total tax printed. If the tax is printed as separate rows (for example
   CGST and SGST), add those rows together. This is the only addition you may do.
9. subtotal is the printed taxable value / subtotal before tax. total is the printed grand total.
10. tax_inclusive is true only if the invoice says its prices already include tax.
11. currency is the currency code, for example "INR".
12. Do not judge whether the invoice is valid, correct or a duplicate. Only record what is printed.
"""

USER_INSTRUCTION = "Extract the fields of this invoice."
CLAUDE_TOOL_NAME = "record_invoice"
REQUEST_TIMEOUT_SECONDS = 90
MAX_RETRY_WAIT_SECONDS = 30


class ExtractionFailed(Exception):
    """Extraction did not produce a valid result. The message is safe to show to users."""


class _Retryable(Exception):
    """Internal: a temporary error (rate limit, timeout, server error) worth one retry."""

    def __init__(self, message, wait_seconds=2):
        super().__init__(message)
        self.wait_seconds = wait_seconds


# ---------------------------------------------------------------- cache

def cache_path(file_hash):
    return config.EXTRACTION_CACHE_DIR / f"{file_hash}.json"


def load_from_cache(file_hash):
    """Return the cached ExtractedInvoice, or None (cache off, missing, or unreadable)."""
    path = cache_path(file_hash)
    if not config.USE_EXTRACTION_CACHE or not path.exists():
        return None
    try:
        return ExtractedInvoice.model_validate_json(path.read_text())
    except (ValidationError, ValueError):
        return None  # a broken cache file is treated as "not cached"


def is_cached(file_hash):
    return load_from_cache(file_hash) is not None


def save_to_cache(file_hash, invoice):
    config.EXTRACTION_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path(file_hash).write_text(json.dumps(invoice.model_dump(mode="json"), indent=2))


# ---------------------------------------------------------------- main entry point

def extract(doc, file_hash):
    """Extract an invoice from a document produced by reader.read_pdf().

    Returns an ExtractedInvoice. Raises ExtractionFailed with a plain message.
    """
    cached = load_from_cache(file_hash)
    if cached is not None:
        return cached

    raw = _call_with_one_retry(lambda: _call_provider(doc))

    try:
        invoice = ExtractedInvoice.model_validate(raw)
    except ValidationError as e:
        raise ExtractionFailed(f"The AI's answer did not match the expected format: {e.errors()[0]['msg']}") from e

    save_to_cache(file_hash, invoice)   # only valid results reach this line
    return invoice


def _call_provider(doc):
    if config.AI_PROVIDER == "gemini":
        return _extract_gemini(doc)
    if config.AI_PROVIDER == "claude":
        return _extract_claude(doc)
    if config.AI_PROVIDER == "groq":
        return _extract_groq(doc)
    raise ExtractionFailed(f"AI_PROVIDER must be 'gemini', 'claude' or 'groq', not '{config.AI_PROVIDER}'.")


def _call_with_one_retry(call):
    """Run call(); on a temporary error wait and try exactly once more."""
    try:
        return call()
    except _Retryable as first:
        time.sleep(first.wait_seconds)
        try:
            return call()
        except _Retryable as second:
            raise ExtractionFailed(str(second)) from second


# ---------------------------------------------------------------- Gemini

def _extract_gemini(doc):
    """Ask Gemini for JSON matching ExtractedInvoice. Returns the raw dict."""
    from google import genai
    from google.genai import errors, types

    if not config.GEMINI_API_KEY:
        raise ExtractionFailed("GEMINI_API_KEY is missing: add it to .env")

    client = genai.Client(
        api_key=config.GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_SECONDS * 1000),  # milliseconds
    )
    if doc["source_type"] == "scanned":
        parts = [types.Part.from_bytes(data=png, mime_type="image/png") for png in doc["images"]]
    else:
        parts = [types.Part.from_text(text=doc["text"])]
    parts.append(types.Part.from_text(text=USER_INSTRUCTION))

    gen_config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        response_mime_type="application/json",
        response_schema=ExtractedInvoice,
        temperature=0,
    )

    try:
        response = client.models.generate_content(
            model=config.GEMINI_MODEL, contents=parts, config=gen_config
        )
    except errors.APIError as e:
        _handle_gemini_error(e)
    except (httpx.TimeoutException, httpx2.TimeoutException) as e:
        raise _Retryable("The AI service timed out. Try again in a minute.") from e
    except (httpx.TransportError, httpx2.TransportError) as e:
        raise _Retryable("Could not reach the AI service. Check your internet connection.") from e

    if not response.text:
        raise ExtractionFailed("Gemini returned an empty answer.")
    try:
        return json.loads(response.text)
    except json.JSONDecodeError as e:
        raise ExtractionFailed("Gemini's answer was not valid JSON.") from e


def _handle_gemini_error(e):
    """Turn a Gemini API error into _Retryable or ExtractionFailed (never shows the key)."""
    code = getattr(e, "code", None)
    message = str(getattr(e, "message", "") or "")
    if code == 429:
        raise _Retryable("Free-tier rate limit reached, wait a minute and try again.",
                         _suggested_wait(str(getattr(e, "details", ""))))
    if code in (500, 502, 503, 504):
        raise _Retryable(f"The Gemini service had a temporary problem ({code}). Try again in a minute.")
    if code == 404:
        log.warning(
            "Gemini model error: %s\nList the models your key can use with:\n"
            '  python -c "from google import genai; from backend import config; '
            "c = genai.Client(api_key=config.GEMINI_API_KEY); [print(m.name) for m in c.models.list()]\"",
            message,
        )
        raise ExtractionFailed(f"Gemini model '{config.GEMINI_MODEL}' was not found. "
                               "Set GEMINI_MODEL in .env to a model from the list.")
    if code in (401, 403) or "API_KEY" in message.upper() or "API KEY" in message.upper():
        raise ExtractionFailed("GEMINI_API_KEY was rejected: check the key in .env.")
    raise ExtractionFailed(f"Gemini rejected the request ({code}): {message[:300]}")


def _suggested_wait(details_text):
    """Read 'retryDelay': '23s' from a Gemini 429 error, capped at 30 s (default 2 s)."""
    match = re.search(r"retryDelay\W+(\d+(?:\.\d+)?)s", details_text)
    return min(float(match.group(1)), MAX_RETRY_WAIT_SECONDS) if match else 2


# ---------------------------------------------------------------- Claude

def _claude_request(doc):
    """Build the Messages API arguments: a forced record_invoice tool + text or images."""
    if doc["source_type"] == "scanned":
        content = [
            {"type": "image",
             "source": {"type": "base64", "media_type": "image/png",
                        "data": base64.b64encode(png).decode("ascii")}}
            for png in doc["images"]
        ]
    else:
        content = [{"type": "text", "text": doc["text"]}]
    content.append({"type": "text", "text": USER_INSTRUCTION})

    return {
        "model": config.CLAUDE_MODEL,
        "max_tokens": 4096,
        "system": SYSTEM_PROMPT,
        "tools": [{
            "name": CLAUDE_TOOL_NAME,
            "description": "Record the fields read from the invoice.",
            "input_schema": ExtractedInvoice.model_json_schema(),
        }],
        "tool_choice": {"type": "tool", "name": CLAUDE_TOOL_NAME},
        "messages": [{"role": "user", "content": content}],
    }


def _extract_claude(doc):
    """Ask Claude to call record_invoice. Returns the tool input (raw dict)."""
    import anthropic

    if not config.ANTHROPIC_API_KEY:
        raise ExtractionFailed("ANTHROPIC_API_KEY is missing: add it to .env")

    # max_retries=0: the SDK must not retry on its own; we retry once ourselves.
    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, max_retries=0,
                                 timeout=REQUEST_TIMEOUT_SECONDS)
    try:
        message = client.messages.create(**_claude_request(doc))
    except anthropic.RateLimitError as e:
        retry_after = e.response.headers.get("retry-after", "2")
        wait = min(float(retry_after), MAX_RETRY_WAIT_SECONDS) if retry_after.replace(".", "").isdigit() else 2
        raise _Retryable("Rate limit reached, wait a minute and try again.", wait) from e
    except (anthropic.APITimeoutError, anthropic.RequestTimeoutError) as e:
        raise _Retryable("The AI service timed out. Try again in a minute.") from e
    except anthropic.APIConnectionError as e:
        raise _Retryable("Could not reach the AI service. Check your internet connection.") from e
    except anthropic.InternalServerError as e:   # 5xx, including 529 overloaded
        raise _Retryable(f"The Claude service had a temporary problem ({e.status_code}). Try again in a minute.") from e
    except anthropic.AuthenticationError as e:
        raise ExtractionFailed("ANTHROPIC_API_KEY was rejected: check the key in .env.") from e
    except anthropic.NotFoundError as e:
        raise ExtractionFailed(f"Claude model '{config.CLAUDE_MODEL}' was not found. Check CLAUDE_MODEL in .env.") from e
    except anthropic.APIStatusError as e:
        raise ExtractionFailed(f"Claude rejected the request ({e.status_code}).") from e

    for block in message.content:
        if block.type == "tool_use" and block.name == CLAUDE_TOOL_NAME:
            return block.input
    raise ExtractionFailed("Claude did not return the invoice fields.")


# ---------------------------------------------------------------- Groq

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"   # OpenAI-compatible API
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
GROQ_MAX_IMAGES = 5   # Groq's vision models take only a few images per request: check the docs for your model


def _groq_json_shape():
    """The exact JSON shape we want, written out from the Pydantic model (so it can't drift)."""
    header = {
        name: {"value": "... or null", "confidence": 0.0, "evidence": "text as printed, or null"}
        for name, field in ExtractedInvoice.model_fields.items()
        if field.annotation is Extracted
    }
    return json.dumps({
        **header,
        "line_items": [{"description": "...", "qty": 0, "unit_price": 0, "amount": 0}],
        "tax_inclusive": False,
        "currency": "INR",
    }, indent=1)


def _groq_request(doc):
    """Build the chat request: our rules + the JSON shape, then the invoice text or page images."""
    instruction = (f"{USER_INSTRUCTION} Answer with ONE JSON object in exactly this shape "
                   f"(every key present):\n{_groq_json_shape()}")
    if doc["source_type"] == "scanned":
        if len(doc["images"]) > GROQ_MAX_IMAGES:
            raise ExtractionFailed(
                f"This scanned PDF has {len(doc['images'])} pages, but Groq reads at most "
                f"{GROQ_MAX_IMAGES} page images at once. Split the PDF, or use AI_PROVIDER=gemini or claude.")
        content = [
            {"type": "image_url",
             "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode("ascii")}}
            for png in doc["images"]
        ]
    else:
        content = [{"type": "text", "text": doc["text"]}]
    content.append({"type": "text", "text": instruction})

    return {
        "model": config.GROQ_MODEL,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ],
    }


def _extract_groq(doc):
    """Ask a Groq model for the invoice as JSON. Returns the raw dict."""
    import requests

    if not config.GROQ_API_KEY:
        raise ExtractionFailed("GROQ_API_KEY is missing: add it to .env")

    headers = {"Authorization": f"Bearer {config.GROQ_API_KEY}"}
    try:
        response = requests.post(GROQ_URL, json=_groq_request(doc), headers=headers,
                                 timeout=REQUEST_TIMEOUT_SECONDS)
    except requests.Timeout as e:
        raise _Retryable("The AI service timed out. Try again in a minute.") from e
    except requests.ConnectionError as e:
        raise _Retryable("Could not reach the AI service. Check your internet connection.") from e

    if response.status_code != 200:
        _handle_groq_error(response)

    try:
        text = response.json()["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError) as e:
        raise ExtractionFailed("Groq returned an answer in an unexpected format.") from e
    text = re.sub(r"(?s)<think>.*?</think>", "", text).strip()   # reasoning models may "think" first
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise ExtractionFailed("Groq's answer was not valid JSON.") from e


def _handle_groq_error(response):
    """Turn a Groq HTTP error into _Retryable or ExtractionFailed (never shows the key)."""
    code = response.status_code
    try:
        message = str(response.json().get("error", {}).get("message", ""))
    except ValueError:
        message = response.text[:300]

    if code == 429:
        retry_after = response.headers.get("retry-after", "2")
        wait = min(float(retry_after), MAX_RETRY_WAIT_SECONDS) if retry_after.replace(".", "").isdigit() else 2
        raise _Retryable("Free-tier rate limit reached, wait a minute and try again.", wait)
    if code >= 500:
        raise _Retryable(f"The Groq service had a temporary problem ({code}). Try again in a minute.")
    if code in (401, 403):
        raise ExtractionFailed("GROQ_API_KEY was rejected: check the key in .env.")
    model_missing = "model" in message.lower() and ("not found" in message.lower() or "does not exist" in message.lower())
    if code == 404 or model_missing:
        log.warning(
            "Groq model error: %s\nList the models your key can use with:\n"
            '  python -c "import requests; from backend import config; '
            "print([m['id'] for m in requests.get('%s', headers={'Authorization': 'Bearer ' + config.GROQ_API_KEY}, timeout=30).json()['data']])\"",
            message, GROQ_MODELS_URL,
        )
        raise ExtractionFailed(f"Groq model '{config.GROQ_MODEL}' was not found. "
                               "Set GROQ_MODEL in .env to a model from the list.")
    raise ExtractionFailed(f"Groq rejected the request ({code}): {message[:300]}")
