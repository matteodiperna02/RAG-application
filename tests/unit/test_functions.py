"""The Inngest functions, run with Inngest's mocked runner (no dev server, no network).

`inngest.experimental.mocked` is marked "NOT STABLE" by the SDK. These tests are kept in this
one file so they're easy to drop if a future SDK version changes or removes it.
"""

import asyncio
import json
import math
from types import SimpleNamespace

import inngest
import pytest
from inngest.experimental import mocked

from rag_application.backend import chunk_store, main
from rag_application.backend.data_loader import file_sha256, load_and_chunk_pdf
from rag_application.backend.vector_db import point_id, scope_filter

RUN_ID = "test"  # the run ID set by the mocked runner: the ingest_id of every ingestion in these tests


@pytest.fixture
def client():
    return mocked.Inngest(app_id="test", is_production=False, serializer=inngest.PydanticSerializer())


class FakeStorage:
    """Stands in for QdrantStorage: records calls in order, returns canned results."""

    instances: int = 0
    calls: list = []  # ("upsert", ids) / ("activate", args) / ..., in call order
    upserts: list = []
    search_result: dict = {}
    activate_result: dict = {}
    documents: list = []

    def __init__(self):
        FakeStorage.instances += 1

    def upsert(self, ids, vectors, payloads):
        FakeStorage.calls.append(("upsert", ids))
        FakeStorage.upserts.append((ids, vectors, payloads))

    def activate(self, doc_id, source, replace, ingest_id, ingested_at):
        FakeStorage.calls.append(("activate", (doc_id, source, replace, ingest_id)))
        return FakeStorage.activate_result

    def discard_ingest(self, ingest_id):
        FakeStorage.calls.append(("discard_ingest", ingest_id))
        return 2

    def discard_stale_ingests(self, started_before):
        FakeStorage.calls.append(("discard_stale_ingests", started_before))
        return 5

    def search(self, query_vector, top_k, query_filter=None, query_text=None, mode=None):
        FakeStorage.searches.append((query_vector, top_k, query_filter, query_text))
        return FakeStorage.search_result

    def list_documents(self):
        return FakeStorage.documents


@pytest.fixture
def storage(monkeypatch):
    FakeStorage.instances, FakeStorage.calls, FakeStorage.upserts, FakeStorage.searches = 0, [], [], []
    FakeStorage.search_result, FakeStorage.documents = {}, []
    FakeStorage.activate_result = {"deleted": 0, "superseded": False}
    monkeypatch.setattr(main, "QdrantStorage", FakeStorage)
    return FakeStorage


def ingest_event(path, **data):
    data.setdefault("source_name", "long.pdf")
    return inngest.Event(name="rag/ingest_pdf", data={"pdf_path": str(path), **data})


def activations(storage):
    return [args for kind, args in storage.calls if kind == "activate"]


# --- Ingest -----------------------------------------------------------------------------------
def test_ingest_stores_inactive_points_tagged_with_the_run(client, storage, fake_openai, long_pdf, monkeypatch):
    monkeypatch.setattr(main, "EMBED_BATCH_SIZE", 2)
    chunks, pages = load_and_chunk_pdf(str(long_pdf))
    n = len(chunks)
    doc_id = file_sha256(str(long_pdf))

    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(long_pdf), client)

    assert res.status is mocked.Status.COMPLETED, res.error
    assert len(storage.upserts) == math.ceil(n / 2)
    ids = [i for batch_ids, _, _ in storage.upserts for i in batch_ids]
    payloads = [p for _, _, batch in storage.upserts for p in batch]
    assert ids == [point_id(doc_id, i, RUN_ID) for i in range(n)]
    assert [p["page"] for p in payloads] == pages
    assert [p["text"] for p in payloads] == chunks
    assert [p["chunk_index"] for p in payloads] == list(range(n))
    assert {p["source"] for p in payloads} == {"long.pdf"}
    assert {p["doc_id"] for p in payloads} == {doc_id}
    assert {p["ingest_id"] for p in payloads} == {RUN_ID}
    assert {p["active"] for p in payloads} == {False}
    assert len({p["ingested_at"] for p in payloads}) == 1  # the time of load-and-chunk, the same for every batch


def test_ingest_output(client, storage, fake_openai, simple_pdf):
    storage.activate_result = {"deleted": 4, "superseded": False}
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(simple_pdf, source_name="simple.pdf"), client)
    assert res.status is mocked.Status.COMPLETED, res.error
    assert res.output == {
        "doc_id": file_sha256(str(simple_pdf)),
        "source_name": "simple.pdf",
        "ingested": len(load_and_chunk_pdf(str(simple_pdf))[0]),
        "deleted": 4,
        "superseded": False,
    }


def test_ingest_superseded_output(client, storage, fake_openai, simple_pdf):
    storage.activate_result = {"deleted": 0, "superseded": True}
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(simple_pdf), client)
    assert res.status is mocked.Status.COMPLETED, res.error
    assert res.output["superseded"] is True
    assert res.output["ingested"] == 0


def test_ingest_activates_after_every_batch_exactly_once(client, storage, fake_openai, long_pdf, monkeypatch):
    """KI-12: nothing is deleted before the new points are stored; the switch is the last step."""
    monkeypatch.setattr(main, "EMBED_BATCH_SIZE", 2)
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(long_pdf), client)
    assert res.status is mocked.Status.COMPLETED, res.error
    kinds = [kind for kind, _ in storage.calls]
    assert kinds[-1] == "activate"
    assert kinds.count("activate") == 1
    assert set(kinds[:-1]) == {"upsert"}


@pytest.mark.parametrize(
    "data, replace",
    [({}, True), ({"replace": True}, True), ({"replace": False}, False)],
    ids=["default", "true", "false"],
)
def test_ingest_replace_flag(client, storage, fake_openai, simple_pdf, data, replace):
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(simple_pdf, source_name="r.pdf", **data), client)
    assert res.status is mocked.Status.COMPLETED, res.error
    assert activations(storage) == [(file_sha256(str(simple_pdf)), "r.pdf", replace, RUN_ID)]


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


def test_ingest_flow_control_config():
    """Batch steps are bounded across all ingestions, and new ingestions are throttled (ADR-0017, KI-8)."""
    config = main.rag_ingest_pdf.get_config("http://test/api/inngest").main
    assert [(c.limit, c.key) for c in config.concurrency] == [(main.INGEST_PARALLEL_STEPS, None)]
    assert config.throttle.limit == main.INGEST_THROTTLE_PER_MINUTE


def test_query_concurrency_config():
    config = main.rag_query_pdf_ai.get_config("http://test/api/inngest").main
    assert [(c.limit, c.key) for c in config.concurrency] == [(main.QUERY_CONCURRENCY, None)]


def test_ingest_pdf_without_text(client, storage, fake_openai, empty_pdf):
    """No text: nothing is stored, but activation still removes the old points (the current version is empty)."""
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(empty_pdf), client)
    assert res.status is mocked.Status.COMPLETED, res.error
    assert res.output["ingested"] == 0
    assert storage.upserts == []
    assert len(activations(storage)) == 1
    assert fake_openai.embeddings.calls == []


def test_ingest_writes_chunks_once_and_reuses_them(client, storage, fake_openai, simple_pdf, monkeypatch):
    """load-and-chunk parses the PDF and stores the chunks; batches and later ingestions read them (§ 4.2)."""
    parses = []
    original = main.load_and_chunk_pdf
    monkeypatch.setattr(main, "load_and_chunk_pdf", lambda path: parses.append(path) or original(path))
    monkeypatch.setattr(main, "EMBED_BATCH_SIZE", 1)

    for _ in range(2):
        res = mocked.trigger(main.rag_ingest_pdf, ingest_event(simple_pdf), client)
        assert res.status is mocked.Status.COMPLETED, res.error
    assert len(parses) == 1
    assert chunk_store.load_chunks(file_sha256(str(simple_pdf))) == original(str(simple_pdf))


def test_ingest_batches_read_the_stored_chunks_not_the_pdf(client, storage, fake_openai, simple_pdf):
    """A batch takes its chunks from the chunk store: the PDF can change or disappear after load-and-chunk."""
    doc_id = "0" * 64
    chunk_store.save_chunks(doc_id, ["stored one", "stored two"], [1, 2])
    plan = {"doc_id": doc_id, "source_name": "s.pdf", "replace": True, "num_chunks": 2, "num_pages": 2,
            "batch_size": 100, "ingest_id": RUN_ID, "ingested_at": 1.0}
    simple_pdf.unlink()
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(simple_pdf), client, step_stubs={"load-and-chunk": plan})
    assert res.status is mocked.Status.COMPLETED, res.error
    assert [p["text"] for p in storage.upserts[0][2]] == ["stored one", "stored two"]


def test_ingest_fails_if_chunks_gone_and_file_changed(client, storage, fake_openai, simple_pdf):
    """No stored chunks and the PDF no longer matches the plan: NonRetriableError, nothing stored."""
    stale_plan = {"doc_id": "0" * 64, "source_name": "simple.pdf", "replace": True, "num_chunks": 3,
                  "num_pages": 3, "batch_size": 100, "ingest_id": RUN_ID, "ingested_at": 1.0}
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(simple_pdf), client, step_stubs={"load-and-chunk": stale_plan})
    assert res.status is mocked.Status.FAILED
    assert "ingest it again" in str(res.error)
    assert storage.upserts == []
    assert activations(storage) == []


def test_ingest_remakes_missing_chunks_from_the_same_pdf(client, storage, fake_openai, simple_pdf):
    doc_id = file_sha256(str(simple_pdf))
    chunks, _ = load_and_chunk_pdf(str(simple_pdf))
    plan = {"doc_id": doc_id, "source_name": "simple.pdf", "replace": True, "num_chunks": len(chunks),
            "num_pages": 3, "batch_size": 100, "ingest_id": RUN_ID, "ingested_at": 1.0}
    res = mocked.trigger(main.rag_ingest_pdf, ingest_event(simple_pdf), client, step_stubs={"load-and-chunk": plan})
    assert res.status is mocked.Status.COMPLETED, res.error
    assert [p["text"] for p in storage.upserts[0][2]] == chunks
    assert chunk_store.load_chunks(doc_id) is not None


def test_ingest_failure_handler_discards_the_run(storage):
    """on_failure gets the `inngest/function.failed` event, whose data names the failed run."""
    assert main.rag_ingest_pdf.on_failure_fn_id is not None
    ctx = SimpleNamespace(event=inngest.Event(name="inngest/function.failed", data={"run_id": "01FAILED", "error": {}}))
    assert asyncio.run(main.discard_failed_ingest(ctx)) == {"discarded": 2}
    assert storage.calls == [("discard_ingest", "01FAILED")]
    storage.calls.clear()
    ctx = SimpleNamespace(event=inngest.Event(name="inngest/function.failed", data={}))
    assert asyncio.run(main.discard_failed_ingest(ctx)) == {"discarded": 0}
    assert storage.calls == []


def test_cleanup_discards_stale_ingests(client, storage, monkeypatch):
    monkeypatch.setattr(main.time, "time", lambda: 100_000.0)
    res = mocked.trigger(main.rag_cleanup_ingestions, inngest.Event(name="inngest/scheduled.timer"), client)
    assert res.status is mocked.Status.COMPLETED, res.error
    assert res.output == {"discarded": 5}
    assert storage.calls == [("discard_stale_ingests", 100_000.0 - main.STALE_INGEST_HOURS * 3600)]


def test_storage_is_created_once_per_process(client, storage, fake_openai, simple_pdf):
    """§ 5.1: one QdrantStorage (one HTTP client) for every step and every run."""
    for _ in range(2):
        mocked.trigger(main.rag_ingest_pdf, ingest_event(simple_pdf), client)
    mocked.trigger(main.rag_list_documents, inngest.Event(name="rag/list_documents"), client)
    assert storage.instances == 1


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


# --- Query with reranking (ADR-0020) -----------------------------------------------------------
@pytest.fixture
def reranking(monkeypatch):
    """Reranking on, with a fake model that prefers passages mentioning "path"."""
    monkeypatch.setattr(main.rerank, "enabled", lambda model=None: True)
    monkeypatch.setattr(main.rerank, "scores", lambda q, texts, model=None: [0.9 if "Path" in t else 0.2 for t in texts])


def test_query_reranks_candidates_into_top_k(client, storage, fake_openai, reranking, monkeypatch):
    monkeypatch.setattr(main, "RERANK_CANDIDATES", 20)
    storage.search_result = SEARCH
    reply = json.dumps({"answer": "x", "evidence": [{"passage": 1, "quote": "Paths join vertices."}]})
    res = mocked.trigger(
        main.rag_query_pdf_ai, query_event(top_k="1"), client, step_stubs={"llm-answer": llm_reply(reply)}
    )
    assert res.status is mocked.Status.COMPLETED, res.error
    assert storage.searches[0][1] == 20  # search returns the candidates, not top_k
    out = res.output
    assert out["num_contexts"] == 1
    assert [c["text"] for c in out["citations"]] == ["Paths join vertices."]  # the reranker's choice, not search's first
    assert out["citations"][0]["rerank_score"] == 0.9
    assert out["citations"][0]["quotes"] == ["Paths join vertices."]  # passage numbers follow the reranked order


def test_query_rerank_step_is_skipped_when_off(client, storage, fake_openai):
    storage.search_result = SEARCH
    reply = json.dumps({"answer": "x", "evidence": []})
    res = mocked.trigger(main.rag_query_pdf_ai, query_event(), client, step_stubs={"llm-answer": llm_reply(reply)})
    assert res.status is mocked.Status.COMPLETED, res.error
    assert storage.searches[0][1] == main.DEFAULT_TOP_K
    assert all(c["rerank_score"] is None for c in res.output["citations"])
