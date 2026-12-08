"""Paid end-to-end check: real OpenAI embeddings + real Qdrant. Costs a fraction of a cent.

Skipped unless RUN_OPENAI_TESTS=1 and OPENAI_API_KEY holds a real key (in the environment or .env):

    RUN_OPENAI_TESTS=1 uv run pytest -m openai

Useful before changing EMBED_MODEL (docs/development.md § 6.3).
"""

import uuid

import pytest

from conftest import TEST_COLLECTION_PREFIX
from rag_application.backend import data_loader
from rag_application.backend.vector_db import QdrantStorage, point_id
from rag_application.config import EMBED_DIM

pytestmark = [pytest.mark.openai, pytest.mark.integration]


def test_ingest_and_retrieve_with_real_embeddings(real_openai_key, qdrant_url, simple_pdf):
    name = f"{TEST_COLLECTION_PREFIX}e2e_{uuid.uuid4().hex[:8]}"
    storage = QdrantStorage(url=qdrant_url, collection=name, dim=EMBED_DIM)
    try:
        chunks, pages = data_loader.load_and_chunk_pdf(str(simple_pdf))
        vectors = data_loader.embed_texts(chunks)
        assert all(len(v) == EMBED_DIM for v in vectors)
        storage.upsert(
            [point_id("simple.pdf", i) for i in range(len(chunks))],
            vectors,
            [{"source": "simple.pdf", "page": p, "text": c} for c, p in zip(chunks, pages)],
        )
        found = storage.search(data_loader.embed_texts(["What is a tree?"])[0], top_k=3)
        assert found["citations"][0]["page"] == 1
    finally:
        storage.client.delete_collection(name)
        storage.client.close()
