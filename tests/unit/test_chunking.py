"""PDF loading and chunking (backend/data_loader.py). Runs offline: tokenizer files ship with llama-index."""

import re

from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.utils import get_tokenizer

from conftest import PAGE_1
from rag_application.backend import data_loader
from rag_application.config import CHUNK_OVERLAP, CHUNK_SIZE


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def test_chunks_and_pages_have_same_length(simple_pdf):
    chunks, pages = data_loader.load_and_chunk_pdf(str(simple_pdf))
    assert len(chunks) == len(pages) > 0


def test_page_numbers_are_one_based_and_ordered(simple_pdf):
    _, pages = data_loader.load_and_chunk_pdf(str(simple_pdf))
    assert pages == sorted(pages)
    assert set(pages) == {1, 2, 3}


def test_blank_page_is_skipped_but_numbering_kept(pdf_with_blank_page):
    _, pages = data_loader.load_and_chunk_pdf(str(pdf_with_blank_page))
    assert set(pages) == {1, 3}


def test_text_is_preserved(simple_pdf):
    chunks, pages = data_loader.load_and_chunk_pdf(str(simple_pdf))
    page_1 = " ".join(squash(c) for c, p in zip(chunks, pages) if p == 1)
    for sentence in re.split(r"(?<=\.) ", PAGE_1):
        assert sentence in page_1


def test_long_page_splits_into_overlapping_chunks(long_pdf, monkeypatch):
    monkeypatch.setattr(data_loader, "splitter", SentenceSplitter(chunk_size=64, chunk_overlap=16))
    chunks, pages = data_loader.load_and_chunk_pdf(str(long_pdf))
    assert len(chunks) > 1
    assert set(pages) == {1}
    tokenizer = get_tokenizer()
    assert all(len(tokenizer(c)) <= 64 for c in chunks)
    for previous, current in zip(chunks, chunks[1:]):
        # consecutive chunks share text: the start of a chunk appears at the end of the previous one
        assert squash(current)[:20] in squash(previous)


def test_default_splitter_uses_config():
    assert data_loader.splitter.chunk_size == CHUNK_SIZE
    assert data_loader.splitter.chunk_overlap == CHUNK_OVERLAP


def test_chunking_is_deterministic(simple_pdf):
    """Batches re-parse the PDF after a backend restart (ADR-0010): the result must not change."""
    assert data_loader.load_and_chunk_pdf(str(simple_pdf)) == data_loader.load_and_chunk_pdf(str(simple_pdf))


def test_empty_pdf_gives_no_chunks(empty_pdf):
    assert data_loader.load_and_chunk_pdf(str(empty_pdf)) == ([], [])


def test_file_sha256_known_value(tmp_path):
    f = tmp_path / "abc.bin"
    f.write_bytes(b"abc")
    assert data_loader.file_sha256(str(f)) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_file_sha256_changes_with_content(tmp_path):
    f = tmp_path / "f.bin"
    f.write_bytes(b"one")
    first = data_loader.file_sha256(str(f))
    f.write_bytes(b"two")
    assert data_loader.file_sha256(str(f)) != first


def test_file_sha256_large_file(tmp_path):
    """Files are hashed in 1 MiB blocks; a file spanning several blocks hashes like hashlib does."""
    import hashlib

    data = bytes(range(256)) * 10_000  # ~2.5 MB
    f = tmp_path / "big.bin"
    f.write_bytes(data)
    assert data_loader.file_sha256(str(f)) == hashlib.sha256(data).hexdigest()


def test_cached_parses_once_per_hash(simple_pdf, monkeypatch):
    calls = []
    original = data_loader.load_and_chunk_pdf

    def spy(path):
        calls.append(path)
        return original(path)

    monkeypatch.setattr(data_loader, "load_and_chunk_pdf", spy)
    path = str(simple_pdf)
    first = data_loader.load_and_chunk_pdf_cached(path, "hash-1")
    second = data_loader.load_and_chunk_pdf_cached(path, "hash-1")
    assert first == second
    assert len(calls) == 1
    data_loader.load_and_chunk_pdf_cached(path, "hash-2")
    assert len(calls) == 2


def test_cached_returns_tuples(simple_pdf):
    chunks, pages = data_loader.load_and_chunk_pdf_cached(str(simple_pdf), "h")
    assert isinstance(chunks, tuple)
    assert isinstance(pages, tuple)
