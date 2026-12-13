"""KI-1 and KI-4 end to end: the real ingest function on a real, temporary Qdrant collection (ADR-0012).

The function runs with Inngest's mocked runner (as in tests/unit/test_functions.py) and the fake
OpenAI client of conftest.py, which returns 4-dimensional vectors. Skipped when Qdrant is down.
"""

import uuid

import inngest
import pytest
from inngest.experimental import mocked
from llama_index.core.node_parser import SentenceSplitter
from qdrant_client.models import FieldCondition, Filter, MatchValue

from conftest import PAGE_1, PAGE_2, PAGE_3, TEST_COLLECTION_PREFIX
from pdf_factory import make_pdf
from rag_application.backend import data_loader, main
from rag_application.backend.data_loader import file_sha256
from rag_application.backend.vector_db import QdrantStorage, point_id

pytestmark = pytest.mark.integration

TEXTS = [PAGE_1, PAGE_2, PAGE_3]


@pytest.fixture
def collection(qdrant_url, monkeypatch):
    """A temporary collection; every QdrantStorage() made by the ingest function uses it."""
    name = f"{TEST_COLLECTION_PREFIX}{uuid.uuid4().hex[:12]}"
    store = QdrantStorage(url=qdrant_url, collection=name, dim=4)
    monkeypatch.setattr(main, "QdrantStorage", lambda: QdrantStorage(url=qdrant_url, collection=name, dim=4))
    try:
        yield store
    finally:
        store.client.delete_collection(name)
        store.client.close()


@pytest.fixture
def client():
    return mocked.Inngest(app_id="test", is_production=False, serializer=inngest.PydanticSerializer())


def pdf(tmp_path, folder: str, pages: int, name: str = "report.pdf"):
    """A PDF with one chunk per page (each page is far below CHUNK_SIZE)."""
    (tmp_path / folder).mkdir(exist_ok=True)
    return make_pdf(tmp_path / folder / name, [f"{folder} page {i + 1}. {TEXTS[i % 3]}" for i in range(pages)])


def ingest(client, path, name="report.pdf", **data) -> dict:
    event = inngest.Event(name="rag/ingest_pdf", data={"pdf_path": str(path), "source_name": name, **data})
    res = mocked.trigger(main.rag_ingest_pdf, event, client)
    assert res.status is mocked.Status.COMPLETED, res.error
    return res.output


def points(store, source=None) -> list:
    query_filter = Filter(must=[FieldCondition(key="source", match=MatchValue(value=source))]) if source else None
    return store.client.scroll(store.collection, scroll_filter=query_filter, limit=1000)[0]


def test_ki1_shorter_version_leaves_no_stale_chunks(collection, client, fake_openai, tmp_path):
    first = ingest(client, pdf(tmp_path, "v1", pages=10))
    assert first["ingested"] == 10

    v2 = pdf(tmp_path, "v2", pages=3)
    second = ingest(client, v2, replace=True)

    stored = points(collection, "report.pdf")
    assert len(stored) == 3
    assert {p.payload["doc_id"] for p in stored} == {file_sha256(str(v2))}
    assert second == {"doc_id": file_sha256(str(v2)), "source_name": "report.pdf", "ingested": 3, "deleted": 10}


def test_ki4_same_name_files_coexist(collection, client, fake_openai, tmp_path):
    a, b = pdf(tmp_path, "teamA", pages=10), pdf(tmp_path, "teamB", pages=3)
    ingest(client, a)
    out = ingest(client, b, replace=False)

    assert out["deleted"] == 0
    stored = points(collection, "report.pdf")
    assert len(stored) == 13
    assert {p.payload["doc_id"] for p in stored} == {file_sha256(str(a)), file_sha256(str(b))}
    # Both documents can be retrieved: the fake vectors rank by text length, so ask for everything
    found = collection.search([1.0, 0.0, 0.0, 0.0], top_k=13)
    assert {c["doc_id"] for c in found["citations"]} == {file_sha256(str(a)), file_sha256(str(b))}


def test_reingest_same_file_is_idempotent(collection, client, fake_openai, tmp_path):
    path = pdf(tmp_path, "v1", pages=4)
    first = ingest(client, path)
    ids_before = {p.id for p in points(collection)}
    second = ingest(client, path)

    assert {p.id for p in points(collection)} == ids_before
    assert ids_before == {point_id(first["doc_id"], i) for i in range(4)}
    assert second["deleted"] == second["ingested"] == 4


def test_same_content_new_name_updates_name(collection, client, fake_openai, tmp_path):
    path = pdf(tmp_path, "v1", pages=2)
    ingest(client, path, name="a.pdf")
    ingest(client, path, name="b.pdf", replace=False)  # same bytes: found by doc_id even without replace

    stored = points(collection)
    assert len(stored) == 2
    assert {p.payload["source"] for p in stored} == {"b.pdf"}


def test_chunk_size_change_leaves_no_stale_chunks(collection, client, fake_openai, tmp_path, monkeypatch):
    """Same file, fewer chunks after a CHUNK_SIZE change: the extra old chunks are removed (AC-4)."""
    path = make_pdf(tmp_path / "long.pdf", [" ".join([PAGE_1, PAGE_2, PAGE_3] * 3)])

    monkeypatch.setattr(data_loader, "splitter", SentenceSplitter(chunk_size=60, chunk_overlap=0))
    small = ingest(client, path, name="long.pdf")
    assert small["ingested"] > 1

    data_loader.load_and_chunk_pdf_cached.cache_clear()
    monkeypatch.setattr(data_loader, "splitter", SentenceSplitter(chunk_size=1000, chunk_overlap=0))
    large = ingest(client, path, name="long.pdf")

    assert large["ingested"] == 1
    assert large["deleted"] == small["ingested"]
    assert len(points(collection)) == 1


def test_replace_removes_legacy_points(collection, client, fake_openai, tmp_path):
    """Points stored by 0.1.0 (IDs from the file name, no doc_id) go away when the name is replaced (AC-7)."""
    collection.upsert(
        [point_id("report.pdf", i) for i in range(5)],
        [[1.0, 0.0, 0.0, 0.0]] * 5,
        [{"source": "report.pdf", "page": 1, "text": f"legacy {i}"} for i in range(5)],
    )
    out = ingest(client, pdf(tmp_path, "v1", pages=2), replace=True)

    assert out["deleted"] == 5
    stored = points(collection, "report.pdf")
    assert len(stored) == 2
    assert all(p.payload.get("doc_id") for p in stored)
