"""Extract one PDF and print the result.

Usage:  python -m scripts.try_extract data/demo_invoices/01_normal.pdf
"""
import json
import sys

from backend import config
from backend.pipeline import extractor, reader


def main():
    if len(sys.argv) != 2:
        print("Usage: python -m scripts.try_extract <file.pdf>")
        sys.exit(2)
    path = sys.argv[1]

    file_hash = reader.hash_file(path)
    doc = reader.read_pdf(path)
    from_cache = extractor.is_cached(file_hash)

    print(f"file:        {path}")
    print(f"hash:        {file_hash[:16]}…")
    print(f"source_type: {doc['source_type']}  ({doc['pages']} page(s), {doc['chars']} characters)")
    print(f"source:      {'from cache (no API call)' if from_cache else f'API call to {config.AI_PROVIDER}'}")

    try:
        invoice = extractor.extract(doc, file_hash)
    except extractor.ExtractionFailed as e:
        print(f"EXTRACTION FAILED: {e}")
        sys.exit(1)

    print(json.dumps(invoice.model_dump(mode="json"), indent=2))


if __name__ == "__main__":
    main()
