"""The two Inngest functions, run with Inngest's mocked runner (no dev server, no network).

`inngest.experimental.mocked` is marked "NOT STABLE" by the SDK. These tests are kept in this
one file so they're easy to drop if a future SDK version changes or removes it.
"""

import json
import math

import inngest
import pytest
from inngest.experimental import mocked

from rag_application.backend import main
from rag_application.backend.data_loader import file_sha256, load_and_chunk_pdf
from rag_application.backend.vector_db import point_id, scope_filter, stale_points_filter


@pytest.fixture
def client():
    return mocked.Inngest(app_id="test", is_production=False, serializer=inngest.PydanticSerializer())


class FakeStorage:
    """Stands in for QdrantStorage: records calls in order, returns canned results."""

    calls: list = []  # ("delete", filter) / ("upsert", ids), in call order
    upserts: list = []
    search_result: dict = {}
    delete_result: int = 0
    documents: list = []

    def upsert(self, ids, vectors, payloads):
        FakeStorage.calls.append(("upsert", ids))
        FakeStorage.upserts.append((ids, vectors, payloads))

    def delete(self, query_filter):
        FakeStorage.calls.append(("delete", query_filter))
        return FakeStorage.delete_result

    def search(self, query_vector, top_k, query_filter=None, query_text=None, mode=None):
        FakeStorage.searches.append((query_vector, top_k, query_filter, query_text))
        return FakeStorage.search_result

    def list_documents(self):
        return FakeStorage.documents


@pytest.fixture
def storage(monkeypatch):
    FakeStorage.calls, FakeStorage.upserts, FakeStorage.searches = [], [], []
    FakeStorage.search_result, FakeStorage.delete_result, FakeStorage.documents = {}, 0, []
    monkeypatch.setattr(main, "QdrantStorage", FakeStorage)
    return FakeStorage


def ingest_event(path, **data):
    data.setdefault("source_name", "long.pdf")
    return inngest.Event(name="rag/ingest_pdf", data={"pdf_path": str(path), **data})


def deletes(storage):
    return [f for kind, f in storage.calls if kind == "delete"]


# --- Ingest -----------------------------------------------------------------------------------
def test_ingest_uses_content_hash_ids(client, storage, fake_openai, long_pdf, monkeypatch):
    monkeypatch.setattr(main, "EMBED_BATCH_SIZE", 2)
    chunks, pages = load_and_chunk_pdf(str(long_pdf))
    n = len(chunks)
    doc_id = file_sha256(str(long_pdf))

    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(long_pdf), client)

    assert res.status is mocked.Status.COMPLETED, res.error
    assert len(storage.upserts) == math.ceil(n / 2)
    ids = [i for batch_ids, _, _ in storage.upserts for i in batch_ids]
    payloads = [p for _, _, batch in storage.upserts for p in batch]
    assert ids == [point_id(doc_id, i) for i in range(n)]
    assert [p["page"] for p in payloads] == pages
    assert [p["text"] for p in payloads] == chunks
    assert [p["chunk_index"] for p in payloads] == list(range(n))
    assert {p["source"] for p in payloads} == {"long.pdf"}
    assert {p["doc_id"] for p in payloads} == {doc_id}


def test_ingest_output(client, storage, fake_openai, simple_pdf):
    storage.delete_result = 4
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(simple_pdf, source_name="simple.pdf"), client)
    assert res.status is mocked.Status.COMPLETED, res.error
    assert res.output == {
        "doc_id": file_sha256(str(simple_pdf)),
        "source_name": "simple.pdf",
        "ingested": len(load_and_chunk_pdf(str(simple_pdf))[0]),
        "deleted": 4,
    }


def test_ingest_deletes_before_upsert(client, storage, fake_openai, long_pdf, monkeypatch):
    """KI-1: the old points are removed before any new one is stored, exactly once."""
    monkeypatch.setattr(main, "EMBED_BATCH_SIZE", 2)
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(long_pdf), client)
    assert res.status is mocked.Status.COMPLETED, res.error
    kinds = [kind for kind, _ in storage.calls]
    assert kinds[0] == "delete"
    assert kinds.count("delete") == 1
    assert len(kinds) > 1


@pytest.mark.parametrize(
    "data, replace",
    [({}, True), ({"replace": True}, True), ({"replace": False}, False)],
    ids=["default", "true", "false"],
)
def test_ingest_replace_flag(client, storage, fake_openai, simple_pdf, data, replace):
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(simple_pdf, source_name="r.pdf", **data), client)
    assert res.status is mocked.Status.COMPLETED, res.error
    assert deletes(storage) == [stale_points_filter(file_sha256(str(simple_pdf)), "r.pdf", replace)]


@pytest.mark.parametrize(
    "data, expected",
    [
        ({"source_name": "new.pdf", "source_id": "old.pdf"}, "new.pdf"),
        ({"source_id": "old.pdf"}, "old.pdf"),  # 0.1.0 field name, still accepted
        ({}, "simple.pdf"),  # the file name, not the whole path
    ],
    ids=["source_name", "source_id-alias", "file-name"],
)
def test_ingest_source_name_fallbacks(client, storage, fake_openai, simple_pdf, data, expected):
    event = inngest.Event(name="rag/ingest_pdf", data={"pdf_path": str(simple_pdf), **data})
    res = mocked.trigger(main.rag_ingest_pdf, event, client)
    assert res.status is mocked.Status.COMPLETED, res.error
    assert res.output["source_name"] == expected
    assert storage.upserts[0][2][0]["source"] == expected


def test_ingest_concurrency_config():
    """Ingestions of the same name never overlap (ADR-0012)."""
    config = main.rag_ingest_pdf.get_config("http://test/api/inngest").main
    assert [(c.limit, c.key) for c in config.concurrency] == [(1, "event.data.source_name")]


def test_ingest_pdf_without_text(client, storage, fake_openai, empty_pdf):
    """No text: nothing is stored, but the old points are still removed (the current version is empty)."""
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(empty_pdf), client)
    assert res.status is mocked.Status.COMPLETED, res.error
    assert res.output["ingested"] == 0
    assert storage.upserts == []
    assert len(deletes(storage)) == 1
    assert fake_openai.embeddings.calls == []


def test_ingest_fails_if_file_changed(client, storage, fake_openai, simple_pdf):
    """The plan's hash no longer matches the file: NonRetriableError, nothing stored (ADR-0010)."""
    stale_plan = {
        "doc_id": "0" * 64,
        "source_name": "simple.pdf",
        "replace": True,
        "num_chunks": 3,
        "num_pages": 3,
        "batch_size": 100,
    }
    assert file_sha256(str(simple_pdf)) != stale_plan["doc_id"]
    res = mocked.trigger(
        main.rag_ingest_pdf,
        ingest_event(simple_pdf),
        client,
        step_stubs={"load-and-chunk": stale_plan, "delete-old": {"deleted": 0}},
    )
    assert res.status is mocked.Status.FAILED
    assert "changed during ingestion" in str(res.error)
    assert storage.upserts == []


# --- Query ------------------------------------------------------------------------------------
SEARCH = {
    "contexts": ["A tree is a connected graph without cycles.", "Paths join vertices."],
    "sources": ["a.pdf"],
    "citations": [
        {"source": "a.pdf", "page": 1, "text": "A tree is a connected graph without cycles."},
        {"source": "a.pdf", "page": 2, "text": "Paths join vertices."},
    ],
}


def llm_reply(content: str) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


def query_event(question="What is a tree?", **extra):
    return inngest.Event(name="rag/query_pdf_ai", data={"question": question, **extra})


def test_query_attaches_quotes(client, storage):
    reply = json.dumps(
        {"answer": " A connected acyclic graph. ", "evidence": [{"passage": 1, "quote": "A tree is a connected graph without cycles."}]}
    )
    res = mocked.trigger(
        main.rag_query_pdf_ai,
        query_event(),
        client,
        step_stubs={"embed-and-search": SEARCH, "llm-answer": llm_reply(reply)},
    )
    assert res.status is mocked.Status.COMPLETED, res.error
    out = res.output
    assert out["answer"] == "A connected acyclic graph."
    assert out["num_contexts"] == 2
    assert out["sources"] == ["a.pdf"]
    assert [c["quotes"] for c in out["citations"]] == [["A tree is a connected graph without cycles."], []]


def test_query_plain_text_reply(client, storage):
    res = mocked.trigger(
        main.rag_query_pdf_ai,
        query_event(),
        client,
        step_stubs={"embed-and-search": SEARCH, "llm-answer": llm_reply("Not JSON at all")},
    )
    assert res.status is mocked.Status.COMPLETED, res.error
    assert res.output["answer"] == "Not JSON at all"
    assert all(c["quotes"] == [] for c in res.output["citations"])


def test_query_search_step_uses_top_k(client, storage, fake_openai):
    """embed-and-search runs for real (fake OpenAI, fake Qdrant); only the LLM call is stubbed."""
    storage.search_result = SEARCH
    reply = json.dumps({"answer": "x", "evidence": []})
    res = mocked.trigger(
        main.rag_query_pdf_ai, query_event(top_k="3"), client, step_stubs={"llm-answer": llm_reply(reply)}
    )
    assert res.status is mocked.Status.COMPLETED, res.error
    assert storage.searches[0][1] == 3  # top_k is converted to int
    assert fake_openai.embeddings.calls[0]["input"] == ["What is a tree?"]
    assert storage.searches[0][3] == "What is a tree?"  # the question text, for the BM25 half of hybrid search


def test_query_default_top_k(client, storage, fake_openai):
    storage.search_result = SEARCH
    reply = json.dumps({"answer": "x", "evidence": []})
    mocked.trigger(main.rag_query_pdf_ai, query_event(), client, step_stubs={"llm-answer": llm_reply(reply)})
    assert storage.searches[0][1] == main.DEFAULT_TOP_K


@pytest.mark.parametrize(
    "scope",
    [{}, {"doc_ids": ["a" * 64]}, {"legacy_sources": ["old.pdf"]}, {"doc_ids": ["a" * 64], "legacy_sources": ["old.pdf"]}],
    ids=["none", "doc_ids", "legacy", "both"],
)
def test_query_search_is_scoped(client, storage, fake_openai, scope):
    storage.search_result = SEARCH
    reply = json.dumps({"answer": "x", "evidence": []})
    res = mocked.trigger(main.rag_query_pdf_ai, query_event(**scope), client, step_stubs={"llm-answer": llm_reply(reply)})
    assert res.status is mocked.Status.COMPLETED, res.error
    assert storage.searches[0][2] == scope_filter(scope.get("doc_ids"), scope.get("legacy_sources"))


# --- List documents ---------------------------------------------------------------------------
def test_list_documents(client, storage):
    storage.documents = [
        {"doc_id": "a" * 64, "source": "a.pdf", "chunks": 3},
        {"doc_id": None, "source": "old.pdf", "chunks": 30},
    ]
    res = mocked.trigger(main.rag_list_documents, inngest.Event(name="rag/list_documents"), client)
    assert res.status is mocked.Status.COMPLETED, res.error
    assert res.output == {"documents": storage.documents}
