"""Extract every demo invoice once, so later runs use the free cache.

Usage:  python -m scripts.extract_all
Skips files already cached, waits 5 s between real API calls, and keeps going
if one file fails.
"""
import time

from backend import config
from backend.pipeline import extractor, reader

WAIT_BETWEEN_CALLS_SECONDS = 5


def main():
    files = sorted(config.DEMO_INVOICES_DIR.glob("*.pdf"))
    cached, extracted, failed = [], [], []
    made_a_call = False

    for path in files:
        file_hash = reader.hash_file(path)
        if extractor.is_cached(file_hash):
            print(f"{path.name:<28} cached")
            cached.append(path.name)
            continue

        if made_a_call:
            time.sleep(WAIT_BETWEEN_CALLS_SECONDS)   # stay inside free-tier limits
        made_a_call = True

        try:
            doc = reader.read_pdf(path)
            extractor.extract(doc, file_hash)
            print(f"{path.name:<28} extracted ({doc['source_type']})")
            extracted.append(path.name)
        except (reader.UnreadableDocument, extractor.ExtractionFailed) as e:
            print(f"{path.name:<28} FAILED: {e}")
            failed.append(path.name)

    print(f"\nSummary: {len(cached)} cached, {len(extracted)} extracted, {len(failed)} failed "
          f"(of {len(files)} files)")
    if failed:
        print("Failed:", ", ".join(failed), "→ run this script again; it skips the ones already done.")


if __name__ == "__main__":
    main()
