"""Parsed chunks of each document, written once by `load-and-chunk` and read by every batch step (ADR-0017).

One JSON file per document, `CHUNKS_DIR/<doc_id>.json`. It stands in for object storage
(optimization-analysis.md § 4.2): the batch steps don't depend on an in-process cache, so they can run
in parallel, on another worker or after a restart, without parsing the PDF or hashing it again.

The file records the chunking settings it was made with. A file made with other settings is ignored
and replaced, so changing CHUNK_SIZE or CHUNK_OVERLAP takes effect on the next ingestion.
"""

import json
import os
import tempfile
from pathlib import Path

from rag_application.config import CHUNK_OVERLAP, CHUNK_SIZE, CHUNKS_DIR

FORMAT_VERSION = 1


def chunker_settings() -> dict:
    """What, besides the PDF's bytes, decides the chunks: a stored file is reused only if it matches."""
    return {"format": FORMAT_VERSION, "chunk_size": CHUNK_SIZE, "chunk_overlap": CHUNK_OVERLAP}


def chunks_path(doc_id: str, directory: Path | None = None) -> Path:
    if not doc_id or any(c not in "0123456789abcdef" for c in doc_id):
        raise ValueError(f"doc_id must be a lowercase hex digest, not {doc_id!r}")  # never a path
    return (directory or CHUNKS_DIR) / f"{doc_id}.json"


def save_chunks(doc_id: str, chunks: list[str], pages: list[int], directory: Path | None = None) -> Path:
    """Write the chunks atomically (temporary file, then rename): a reader never sees half a file."""
    path = chunks_path(doc_id, directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"doc_id": doc_id, "settings": chunker_settings(), "chunks": list(chunks), "pages": list(pages)}
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{doc_id}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


def load_chunks(doc_id: str, directory: Path | None = None) -> tuple[list[str], list[int]] | None:
    """(chunks, pages) stored for `doc_id` with the current settings, or None (missing, stale or unreadable)."""
    path = chunks_path(doc_id, directory)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if data.get("doc_id") != doc_id or data.get("settings") != chunker_settings():
        return None
    chunks, pages = data.get("chunks"), data.get("pages")
    if not isinstance(chunks, list) or not isinstance(pages, list) or len(chunks) != len(pages):
        return None
    return chunks, pages


def delete_chunks(doc_id: str, directory: Path | None = None) -> bool:
    path = chunks_path(doc_id, directory)
    existed = path.exists()
    path.unlink(missing_ok=True)
    return existed
