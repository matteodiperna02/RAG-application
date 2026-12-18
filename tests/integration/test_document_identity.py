"""KI-1, KI-4 and KI-12 end to end: the real ingest function on a real, temporary Qdrant collection
(ADR-0012, ADR-0017).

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
from rag_application.backend import chunk_store, data_loader, main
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
def client(monkeypatch):
    """The mocked runner gives every run the ID "test": each ingestion gets its own ID instead, as in Inngest."""
    runs: dict[int, str] = {}  # the runner replays the function for each step with the same event object
    monkeypatch.setattr(main, "ingest_id_of", lambda ctx: runs.setdefault(id(ctx.event), f"run-{len(runs) + 1}"))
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
    assert second == {
        "doc_id": file_sha256(str(v2)), "source_name": "report.pdf", "ingested": 3, "deleted": 10, "superseded": False
    }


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


def test_reingest_same_file_replaces_its_points(collection, client, fake_openai, tmp_path):
    """The same file again: new points of the new run, the old ones removed, no duplicates."""
    path = pdf(tmp_path, "v1", pages=4)
    first = ingest(client, path)
    assert {p.id for p in points(collection)} == {point_id(first["doc_id"], i, "run-1") for i in range(4)}
    second = ingest(client, path)

    stored = points(collection)
    assert len(stored) == 4
    assert {p.payload["active"] for p in stored} == {True}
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

    chunk_store.delete_chunks(small["doc_id"])  # stored with the same CHUNK_SIZE setting: made again here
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


# --- Store then switch (ADR-0017) --------------------------------------------------------------
def store_inactive(store, doc_id, source, n, ingest_id, ingested_at):
    store.upsert(
        [point_id(doc_id, i, ingest_id) for i in range(n)],
        [[1.0, float(i), 0.0, 0.0] for i in range(n)],
        [main.chunk_payload(doc_id, source, i, 1, f"{ingest_id} chunk {i}", ingest_id, ingested_at) for i in range(n)],
    )


def test_ingestion_in_progress_is_invisible_and_old_version_stays(collection, client, fake_openai, tmp_path):
    """KI-12: while a new version is being stored, searches see only the old one, whole."""
    old = ingest(client, pdf(tmp_path, "v1", pages=3))
    store_inactive(collection, "f" * 64, "report.pdf", 5, "run-new", 9e9)

    found = collection.search([1.0, 0.0, 0.0, 0.0], top_k=20)
    assert {c["doc_id"] for c in found["citations"]} == {old["doc_id"]}
    assert len(found["citations"]) == 3
    assert collection.list_documents() == [{"doc_id": old["doc_id"], "source": "report.pdf", "chunks": 3}]


def test_failed_ingestion_leaves_old_version_and_is_discarded(collection, client, fake_openai, tmp_path, monkeypatch):
    """A batch fails after others stored their points: the old version is untouched, the failure handler
    removes the new points."""
    old = ingest(client, pdf(tmp_path, "v1", pages=3))
    monkeypatch.setattr(main, "EMBED_BATCH_SIZE", 2)
    calls = []
    real = data_loader.embed_texts

    def flaky(texts):
        calls.append(texts)
        if len(calls) > 1:
            raise RuntimeError("OpenAI is down")
        return real(texts)

    monkeypatch.setattr(main, "embed_texts", flaky)
    event = inngest.Event(name="rag/ingest_pdf", data={"pdf_path": str(pdf(tmp_path, "v2", pages=5)), "source_name": "report.pdf"})
    res = mocked.trigger(main.rag_ingest_pdf, event, client)
    assert res.status is mocked.Status.FAILED

    # The old version, whole, and the one batch that succeeded before the failure: 2 or 1 chunks,
    # depending on which batch the runner executed first (parallel steps run in no fixed order)
    stored = points(collection)
    new_points = [p for p in stored if p.payload["doc_id"] != old["doc_id"]]
    assert len(stored) - len(new_points) == 3
    assert len(new_points) in (1, 2)
    assert {p.payload["active"] for p in new_points} == {False}
    assert {c["doc_id"] for c in collection.search([1.0, 0.0, 0.0, 0.0], top_k=20)["citations"]} == {old["doc_id"]}
    assert collection.discard_ingest("run-2") == len(new_points)
    assert {p.payload["doc_id"] for p in points(collection)} == {old["doc_id"]}


def test_newest_ingestion_wins_whatever_order_they_finish(collection):
    doc = "a" * 64
    store_inactive(collection, doc, "r.pdf", 2, "older", 100.0)
    store_inactive(collection, doc, "r.pdf", 3, "newer", 200.0)

    assert collection.activate(doc, "r.pdf", True, "newer", 200.0) == {"deleted": 0, "superseded": False}
    # The older run finishes last: it's superseded and its points go away
    assert collection.activate(doc, "r.pdf", True, "older", 100.0) == {"deleted": 0, "superseded": True}
    stored = points(collection)
    assert {p.payload["ingest_id"] for p in stored} == {"newer"}
    assert {p.payload["active"] for p in stored} == {True}


def test_activation_keeps_other_ingestions_in_progress(collection):
    """Replacing a name removes the active versions only, not another run still storing its points."""
    store_inactive(collection, "a" * 64, "r.pdf", 2, "first", 100.0)
    store_inactive(collection, "b" * 64, "r.pdf", 3, "second", 200.0)
    assert collection.activate("a" * 64, "r.pdf", True, "first", 100.0)["deleted"] == 0
    assert collection.activate("b" * 64, "r.pdf", True, "second", 200.0)["deleted"] == 2
    assert {p.payload["ingest_id"] for p in points(collection)} == {"second"}


def test_discard_stale_ingests(collection):
    store_inactive(collection, "a" * 64, "a.pdf", 2, "old-run", 100.0)
    store_inactive(collection, "b" * 64, "b.pdf", 3, "recent-run", 10_000.0)
    store_inactive(collection, "c" * 64, "c.pdf", 1, "done-run", 50.0)
    collection.activate("c" * 64, "c.pdf", False, "done-run", 50.0)

    assert collection.discard_stale_ingests(started_before=1_000.0) == 2
    assert {p.payload["ingest_id"] for p in points(collection)} == {"recent-run", "done-run"}
