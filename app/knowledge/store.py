"""Everything that talks to Pinecone lives here.

Uses the Pinecone Python SDK 10.x document API (index.documents.upsert / search),
the same calls as Pinecone's own quickstart. Pinecone turns the text into
embeddings itself (integrated embedding, model llama-text-embed-v2).
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from . import config

_client = None
_index = None


@dataclass
class Hit:
    id: str
    score: float
    doc_id: str
    doc_title: str
    section: str
    section_title: str
    text: str

    @property
    def citation(self) -> str:
        return f"{self.doc_title} §{self.section} ({self.section_title})"


def client():
    global _client
    if _client is None:
        if not config.PINECONE_API_KEY or "paste" in config.PINECONE_API_KEY:
            raise RuntimeError(
                "PINECONE_API_KEY is missing. Copy .env.example to .env and paste your key."
            )
        from pinecone import Pinecone

        _client = Pinecone(api_key=config.PINECONE_API_KEY)
    return _client


def ensure_index() -> bool:
    """Create the index if it does not exist yet. Returns True if it was created."""
    from pinecone import SchemaBuilder

    pc = client()
    created = False
    if not pc.indexes.exists(name=config.INDEX_NAME):
        # Same setup as the console's default: one text field that Pinecone
        # embeds for meaning search and also indexes for keyword search.
        schema = (
            SchemaBuilder()
            .add_string_field(config.TEXT_FIELD, full_text_search={"language": "en"}, embed={})
            .build()
        )
        pc.indexes.create(name=config.INDEX_NAME, schema=schema)
        created = True
    while not pc.indexes.describe(name=config.INDEX_NAME).status.ready:
        time.sleep(2)
    return created


def index():
    global _index
    if _index is None:
        pc = client()
        if config.INDEX_HOST:
            _index = pc.index(host=config.INDEX_HOST)
        else:
            _index = pc.index(name=config.INDEX_NAME)
    return _index


def clear_namespace() -> None:
    """Delete every chunk in our namespace (used by scripts/ingest.py --reset)."""
    try:
        index().documents.delete(namespace=config.NAMESPACE, delete_all=True)
    except Exception as exc:  # an empty or new namespace is fine
        print(f"  (nothing to clear: {exc.__class__.__name__})")


def upsert(records: list[dict], batch_size: int = 20) -> int:
    total = 0
    for start in range(0, len(records), batch_size):
        batch = records[start : start + batch_size]
        result = index().documents.upsert(namespace=config.NAMESPACE, documents=batch)
        total += getattr(result, "upserted_count", len(batch)) or len(batch)
    return total


def search(question: str, top_k: int | None = None) -> list[Hit]:
    response = index().documents.search(
        namespace=config.NAMESPACE,
        top_k=top_k or config.TOP_K,
        score_by=[{"type": "embed", "fields": [config.TEXT_FIELD], "query": question}],
        include_fields=[config.TEXT_FIELD, "doc_id", "doc_title", "section", "section_title"],
    )
    hits = []
    for doc in response.matches:
        hits.append(
            Hit(
                id=doc.id,
                score=float(doc.score or 0.0),
                doc_id=doc.get("doc_id", ""),
                doc_title=doc.get("doc_title", ""),
                section=doc.get("section", ""),
                section_title=doc.get("section_title", ""),
                text=doc.get(config.TEXT_FIELD, ""),
            )
        )
    return hits
