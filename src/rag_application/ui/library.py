"""The library: every stored document, and which of them a question is about (ADR-0013).

No Streamlit code here (tests/unit/test_library.py). A document is a dict from the
`rag/list_documents` output: {"doc_id", "source", "chunks"}, with doc_id None for 0.1.0 documents.
"""

from pathlib import Path

from rag_application.ui.sources import SHORT_ID

LEGACY_PREFIX = "name:"


def doc_key(doc: dict) -> str:
    """Stable key of a document: its doc_id, or "name:<source>" for documents from 0.1.0."""
    return doc["doc_id"] or f"{LEGACY_PREFIX}{doc['source']}"


def doc_label(doc: dict, docs: list[dict]) -> str:
    """The file name, plus a short doc_id when another document has the same name, or "0.1.0" for old ones."""
    name = Path(doc["source"]).name
    if not doc["doc_id"]:
        return f"{name} · 0.1.0"
    if sum(Path(d["source"]).name == name for d in docs) > 1:
        return f"{name} · {doc['doc_id'][:SHORT_ID]}"
    return name


def scope(docs: list[dict], selected: set[str]) -> dict:
    """Event fields that limit a question to the selected documents.

    {} when every document is selected: no filter, so documents ingested elsewhere since the
    library was loaded are searched too.
    """
    chosen = [d for d in docs if doc_key(d) in selected]
    if len(chosen) == len(docs):
        return {}
    return {
        "doc_ids": [d["doc_id"] for d in chosen if d["doc_id"]],
        "legacy_sources": [d["source"] for d in chosen if not d["doc_id"]],
    }
