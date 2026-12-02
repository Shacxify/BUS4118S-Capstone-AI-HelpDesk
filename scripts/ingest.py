"""Load the knowledge base into Pinecone.

    python scripts/ingest.py           create the index if needed, then load every doc in kb/
    python scripts/ingest.py --reset   delete what's in the namespace first, then load

Safe to run again: each section has a fixed ID, so re-running updates it in place.
"""

import argparse
import sys
import time

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # repo root

from app.knowledge import config, store
from app.knowledge.chunking import load_kb

SMOKE_QUESTION = "My laptop says it's connected to WiFi but no websites load"
SMOKE_EXPECTED = "wifi_network_guide-4.2"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="clear the namespace before loading")
    args = parser.parse_args()

    chunks = load_kb(config.KB_DIR)
    if not chunks:
        print(f"No .md files found in {config.KB_DIR}")
        return 1
    print(f"Found {len(chunks)} sections in {config.KB_DIR.name}/:")
    for doc in sorted({c.doc_id for c in chunks}):
        print(f"  {doc}: {sum(c.doc_id == doc for c in chunks)} sections")

    print(f"\nChecking index '{config.INDEX_NAME}'...")
    created = store.ensure_index()
    print("  created it" if created else "  already exists")

    if args.reset:
        print(f"Clearing namespace '{config.NAMESPACE}'...")
        store.clear_namespace()

    print(f"Uploading to namespace '{config.NAMESPACE}' (Pinecone embeds the text)...")
    count = store.upsert([c.to_record(config.TEXT_FIELD) for c in chunks])
    print(f"  uploaded {count} sections")

    print("Waiting 10 seconds for Pinecone to finish indexing...")
    time.sleep(10)

    print(f'\nTest search: "{SMOKE_QUESTION}"')
    hits = store.search(SMOKE_QUESTION)
    for rank, h in enumerate(hits, start=1):
        print(f"  {rank}. {h.score:.3f}  {h.citation}")
    if hits and hits[0].id == SMOKE_EXPECTED:
        print("\nPASS: the top result is WiFi §4.2. Step 4 is done.")
        return 0
    print("\nCHECK: WiFi §4.2 was not the top result. Wait a minute and run: python scripts/ask.py --show-search")
    return 2


if __name__ == "__main__":
    sys.exit(main())
