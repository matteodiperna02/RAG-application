"""QdrantStorage against a real Qdrant, on a temporary collection with 4-dimensional vectors.

Skipped when Qdrant isn't reachable at QDRANT_TEST_URL (default http://localhost:6333).
"""

import uuid

import pytest
from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.models import Distance

from rag_application.backend.custom_types import RAGSearchResult
from rag_application.backend.vector_db import INDEXED_FIELDS, QdrantStorage, point_id, stale_points_filter
from conftest import TEST_COLLECTION_PREFIX

pytestmark = pytest.mark.integration

E1 = [1.0, 0.0, 0.0, 0.0]
E2 = [0.0, 1.0, 0.0, 0.0]
MIX = [0.9, 0.1, 0.0, 0.0]
E3 = [0.0, 0.0, 1.0, 0.0]


@pytest.fixture
def storage(qdrant_url):
    name = f"{TEST_COLLECTION_PREFIX}{uuid.uuid4().hex[:12]}"
    s = QdrantStorage(url=qdrant_url, collection=name, dim=4)
    try:
        yield s
    finally:
        s.client.delete_collection(name)
        s.client.close()


def payload(source, page, text):
    return {"source": source, "page": page, "text": text}


def fill(storage):
    storage.upsert(
        [point_id("a.pdf", 0), point_id("a.pdf", 1), point_id("b.pdf", 0)],
        [E1, E2, MIX],
        [payload("a.pdf", 1, "e1 text"), payload("a.pdf", 2, "e2 text"), payload("b.pdf", 5, "mix text")],
    )


def count(storage):
    return storage.client.count(storage.collection, exact=True).count


def test_creates_collection_with_dim_and_cosine(storage):
    params = storage.client.get_collection(storage.collection).config.params.vectors
    assert params.size == 4
    assert params.distance == Distance.COSINE


def test_existing_collection_is_reused(storage, qdrant_url):
    fill(storage)
    again = QdrantStorage(url=qdrant_url, collection=storage.collection, dim=4)
    assert count(again) == 3
    again.client.close()


def test_upsert_then_search_ranks_by_cosine(storage):
    fill(storage)
    found = storage.search(E1, top_k=2)
    assert found["contexts"] == ["e1 text", "mix text"]


@pytest.mark.parametrize("top_k", [1, 2, 3])
def test_search_respects_top_k(storage, top_k):
    fill(storage)
    assert len(storage.search(E1, top_k=top_k)["citations"]) == top_k


def test_search_returns_payload_fields(storage):
    fill(storage)
    found = storage.search(E2, top_k=3)
    assert found["citations"][0] == {"doc_id": None, "source": "a.pdf", "page": 2, "text": "e2 text"}
    assert found["contexts"] == [c["text"] for c in found["citations"]]


def test_search_sources_are_unique(storage):
    fill(storage)
    assert storage.search(E1, top_k=3)["sources"] == ["a.pdf", "b.pdf"]  # unique and sorted


def test_search_missing_page_is_none(storage):
    storage.upsert([point_id("old.pdf", 0)], [E1], [{"source": "old.pdf", "text": "before page numbers"}])
    assert storage.search(E1, top_k=1)["citations"][0]["page"] is None


def test_search_skips_points_without_text(storage):
    storage.upsert(
        [point_id("empty.pdf", 0), point_id("full.pdf", 0)],
        [E1, E2],
        [payload("empty.pdf", 1, ""), payload("full.pdf", 1, "has text")],
    )
    found = storage.search(E1, top_k=2)
    assert found["contexts"] == ["has text"]
    assert found["sources"] == ["full.pdf"]
    assert [c["source"] for c in found["citations"]] == ["full.pdf"]


def test_upsert_same_ids_is_idempotent(storage):
    """Re-ingesting a document overwrites its points (manual test T4)."""
    fill(storage)
    storage.upsert([point_id("a.pdf", 0)], [E1], [payload("a.pdf", 1, "e1 text, version 2")])
    assert count(storage) == 3
    assert storage.search(E1, top_k=1)["contexts"] == ["e1 text, version 2"]


def test_search_empty_collection(storage):
    assert storage.search(E1, top_k=5) == {"contexts": [], "sources": [], "citations": []}


def test_search_result_validates_as_model(storage):
    fill(storage)
    found = storage.search(E3, top_k=3)
    result = RAGSearchResult(**found)
    assert len(result.citations) == 3


def test_wrong_dimension_is_rejected(storage):
    with pytest.raises(UnexpectedResponse):
        storage.upsert([point_id("x.pdf", 0)], [[1.0, 0.0, 0.0]], [payload("x.pdf", 1, "3 dims")])


def test_upsert_batch_of_100(storage):
    """One ingestion batch (EMBED_BATCH_SIZE points) in a single upsert."""
    ids = [point_id("big.pdf", i) for i in range(100)]
    vectors = [[1.0, i / 100, 0.0, 0.0] for i in range(100)]
    storage.upsert(ids, vectors, [payload("big.pdf", 1 + i // 10, f"chunk {i}") for i in range(100)])
    assert count(storage) == 100


# --- Document identity (ADR-0012) ---------------------------------------------------------------
DOC_A = "a" * 64  # stand-ins for SHA-256 hex digests
DOC_B = "b" * 64


def doc_payload(doc_id, source, i):
    return {"doc_id": doc_id, "source": source, "chunk_index": i, "page": 1, "text": f"{source} {doc_id[:1]} {i}"}


def fill_docs(storage):
    """report.pdf twice (two different files, DOC_A with 3 chunks and DOC_B with 2), other.pdf once,
    and one 0.1.0-style point of report.pdf without doc_id."""
    ids, payloads = [], []
    for doc_id, source, n in ((DOC_A, "report.pdf", 3), (DOC_B, "report.pdf", 2), ("c" * 64, "other.pdf", 2)):
        for i in range(n):
            ids.append(point_id(doc_id, i))
            payloads.append(doc_payload(doc_id, source, i))
    ids.append(point_id("report.pdf", 0))
    payloads.append({"source": "report.pdf", "page": 1, "text": "legacy"})
    storage.upsert(ids, [E1] * len(ids), payloads)


def test_payload_indexes_exist(storage, qdrant_url):
    schema = storage.client.get_collection(storage.collection).payload_schema
    assert set(INDEXED_FIELDS) <= set(schema)
    again = QdrantStorage(url=qdrant_url, collection=storage.collection, dim=4)  # indexes exist: no error
    again.client.close()


def test_count_with_and_without_filter(storage):
    fill_docs(storage)
    assert storage.count() == 8
    assert storage.count(stale_points_filter(DOC_A, "report.pdf", replace=False)) == 3


def test_delete_returns_number_removed(storage):
    fill_docs(storage)
    assert storage.delete(stale_points_filter(DOC_A, "report.pdf", replace=False)) == 3
    assert storage.count() == 5
    assert storage.delete(stale_points_filter(DOC_A, "report.pdf", replace=False)) == 0  # idempotent


def test_without_replace_same_name_documents_are_kept(storage):
    fill_docs(storage)
    storage.delete(stale_points_filter(DOC_A, "report.pdf", replace=False))
    remaining = {p.payload.get("doc_id") for p in storage.client.scroll(storage.collection, limit=100)[0]}
    assert remaining == {DOC_B, "c" * 64, None}


def test_replace_removes_same_name_and_legacy_points(storage):
    fill_docs(storage)
    assert storage.delete(stale_points_filter(DOC_A, "report.pdf", replace=True)) == 6  # 3 + 2 + 1 legacy
    remaining = {p.payload["source"] for p in storage.client.scroll(storage.collection, limit=100)[0]}
    assert remaining == {"other.pdf"}


def test_replace_also_removes_same_document_under_another_name(storage):
    """Same bytes uploaded earlier as old-name.pdf: still the same document (D-2)."""
    storage.upsert([point_id(DOC_A, 0)], [E1], [doc_payload(DOC_A, "old-name.pdf", 0)])
    assert storage.delete(stale_points_filter(DOC_A, "new-name.pdf", replace=True)) == 1


def test_search_returns_doc_id(storage):
    storage.upsert([point_id(DOC_A, 0)], [E1], [doc_payload(DOC_A, "report.pdf", 0)])
    assert storage.search(E1, top_k=1)["citations"][0]["doc_id"] == DOC_A
