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
from rag_application.backend.vector_db import point_id


@pytest.fixture
def client():
    return mocked.Inngest(app_id="test", is_production=False, serializer=inngest.PydanticSerializer())


class FakeStorage:
    """Stands in for QdrantStorage: records upserts, returns canned search results."""

    upserts: list = []
    search_result: dict = {}

    def upsert(self, ids, vectors, payloads):
        FakeStorage.upserts.append((ids, vectors, payloads))

    def search(self, query_vector, top_k):
        FakeStorage.searches.append((query_vector, top_k))
        return FakeStorage.search_result


@pytest.fixture
def storage(monkeypatch):
    FakeStorage.upserts, FakeStorage.searches, FakeStorage.search_result = [], [], {}
    monkeypatch.setattr(main, "QdrantStorage", FakeStorage)
    return FakeStorage


def ingest_event(path, source_id="long.pdf"):
    return inngest.Event(name="rag/ingest_pdf", data={"pdf_path": str(path), "source_id": source_id})


# --- Ingest -----------------------------------------------------------------------------------
def test_ingest_batches_and_ids(client, storage, fake_openai, long_pdf, monkeypatch):
    monkeypatch.setattr(main, "EMBED_BATCH_SIZE", 2)
    chunks, pages = load_and_chunk_pdf(str(long_pdf))
    n = len(chunks)

    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(long_pdf), client)

    assert res.status is mocked.Status.COMPLETED, res.error
    assert res.output == {"ingested": n}
    assert len(storage.upserts) == math.ceil(n / 2)
    ids = [i for batch_ids, _, _ in storage.upserts for i in batch_ids]
    payloads = [p for _, _, batch in storage.upserts for p in batch]
    assert ids == [point_id("long.pdf", i) for i in range(n)]
    assert [p["page"] for p in payloads] == pages
    assert [p["text"] for p in payloads] == chunks
    assert {p["source"] for p in payloads} == {"long.pdf"}


def test_ingest_source_id_defaults_to_path(client, storage, fake_openai, simple_pdf):
    event = inngest.Event(name="rag/ingest_pdf", data={"pdf_path": str(simple_pdf)})
    res = mocked.trigger(main.rag_ingest_pdf, event, client)
    assert res.status is mocked.Status.COMPLETED, res.error
    assert storage.upserts[0][2][0]["source"] == str(simple_pdf)


def test_ingest_pdf_without_text(client, storage, fake_openai, empty_pdf):
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(empty_pdf), client)
    assert res.status is mocked.Status.COMPLETED, res.error
    assert res.output == {"ingested": 0}
    assert storage.upserts == []
    assert fake_openai.embeddings.calls == []


def test_ingest_fails_if_file_changed(client, storage, fake_openai, simple_pdf):
    """The plan's hash no longer matches the file: NonRetriableError, nothing stored (ADR-0010)."""
    stale_plan = {
        "source_id": "simple.pdf",
        "file_hash": "0" * 64,
        "num_chunks": 3,
        "num_pages": 3,
        "batch_size": 100,
    }
    assert file_sha256(str(simple_pdf)) != stale_plan["file_hash"]
    res = mocked.trigger(
        main.rag_ingest_pdf, ingest_event(simple_pdf), client, step_stubs={"load-and-chunk": stale_plan}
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


def test_query_default_top_k(client, storage, fake_openai):
    storage.search_result = SEARCH
    reply = json.dumps({"answer": "x", "evidence": []})
    mocked.trigger(main.rag_query_pdf_ai, query_event(), client, step_stubs={"llm-answer": llm_reply(reply)})
    assert storage.searches[0][1] == main.DEFAULT_TOP_K
