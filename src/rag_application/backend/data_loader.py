import hashlib
from functools import lru_cache
from pathlib import Path

from openai import OpenAI
from llama_index.readers.file import PDFReader
from llama_index.core.node_parser import SentenceSplitter
from rag_application.config import CHUNK_OVERLAP, CHUNK_SIZE, EMBED_BATCH_SIZE, EMBED_MODEL

# split entire pdf in chunks (sizes are in tokens)
splitter = SentenceSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)


def file_sha256(path: str) -> str:
    """Hash of the file's bytes: identifies one exact version of a PDF."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_and_chunk_pdf(path: str) -> tuple[list[str], list[int]]:
    """Split a PDF into chunks. Returns the chunks and the 1-based page number of each one."""
    docs = PDFReader().load_data(file=Path(path))  # one Document per page
    chunks, pages = [], []
    for page_number, d in enumerate(docs, start=1):
        if not getattr(d, "text", None):
            continue
        for chunk in splitter.split_text(d.text):
            chunks.append(chunk)
            pages.append(page_number)
    return chunks, pages


@lru_cache(maxsize=4)
def load_and_chunk_pdf_cached(path: str, file_hash: str) -> tuple[tuple[str, ...], tuple[int, ...]]:
    """`load_and_chunk_pdf`, parsed once per file version.

    Every batch step of an ingestion needs the chunks; the cache avoids parsing a large PDF again
    for each batch. `file_hash` is part of the key, so a changed file is never served from cache.
    """
    chunks, pages = load_and_chunk_pdf(path)
    return tuple(chunks), tuple(pages)


@lru_cache(maxsize=1)
def openai_client() -> OpenAI:
    """Created on first use, so importing this module doesn't need OPENAI_API_KEY."""
    return OpenAI()


def embed_texts(texts: list[str], batch_size: int = EMBED_BATCH_SIZE) -> list[list[float]]:
    """Embed texts with OpenAI, at most `batch_size` per request, keeping the input order."""
    vectors = []
    for start in range(0, len(texts), batch_size):
        response = openai_client().embeddings.create(model=EMBED_MODEL, input=texts[start : start + batch_size])
        vectors.extend(item.embedding for item in response.data)
    return vectors
