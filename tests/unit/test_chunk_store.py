"""backend/chunk_store.py: the parsed chunks of each document, read by every batch step (ADR-0017)."""

import json

import pytest

from rag_application.backend import chunk_store

DOC = "ab" * 32


def test_round_trip(chunks_dir):
    path = chunk_store.save_chunks(DOC, ["one", "two è"], [1, 3])
    assert path == chunks_dir / f"{DOC}.json"
    assert chunk_store.load_chunks(DOC) == (["one", "two è"], [1, 3])


def test_missing_is_none():
    assert chunk_store.load_chunks(DOC) is None


def test_other_chunking_settings_are_ignored(monkeypatch):
    """A file made with another CHUNK_SIZE isn't reused: the next ingestion parses the PDF again."""
    chunk_store.save_chunks(DOC, ["one"], [1])
    monkeypatch.setattr(chunk_store, "CHUNK_SIZE", chunk_store.CHUNK_SIZE + 1)
    assert chunk_store.load_chunks(DOC) is None


@pytest.mark.parametrize(
    "content",
    ["not json", json.dumps({"doc_id": "other"}), json.dumps({"chunks": ["a"], "pages": [1, 2]})],
    ids=["corrupt", "other-doc", "length-mismatch"],
)
def test_unusable_files_are_none(chunks_dir, content):
    chunks_dir.mkdir(parents=True)
    (chunks_dir / f"{DOC}.json").write_text(content)
    assert chunk_store.load_chunks(DOC) is None


def test_write_is_atomic_and_leaves_no_temp_files(chunks_dir):
    chunk_store.save_chunks(DOC, ["a"], [1])
    chunk_store.save_chunks(DOC, ["b"], [2])  # replaces the file
    assert [p.name for p in chunks_dir.iterdir()] == [f"{DOC}.json"]
    assert chunk_store.load_chunks(DOC) == (["b"], [2])


def test_delete():
    chunk_store.save_chunks(DOC, ["a"], [1])
    assert chunk_store.delete_chunks(DOC) is True
    assert chunk_store.delete_chunks(DOC) is False
    assert chunk_store.load_chunks(DOC) is None


@pytest.mark.parametrize("doc_id", ["", "../etc/passwd", "AB" * 32, "x.json"])
def test_doc_id_is_never_a_path(doc_id):
    with pytest.raises(ValueError):
        chunk_store.chunks_path(doc_id)
