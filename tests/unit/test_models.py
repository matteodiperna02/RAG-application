"""Pydantic models passed between Inngest steps: they must round-trip through JSON."""

import pytest

from rag_application.backend.custom_types import (
    RAGActivateResult,
    RAGCitation,
    RAGCleanupResult,
    RAGDocument,
    RAGDocumentList,
    RAGIngestPlan,
    RAGIngestResult,
    RAGQueryResult,
    RAGSearchResult,
    RAGUpsertResult,
)

SHA = "ab" * 32
CITATION = RAGCitation(doc_id=SHA, source="a.pdf", page=2, text="A tree.", quotes=["A tree."])

MODELS = [
    RAGIngestPlan(doc_id=SHA, source_name="a.pdf", replace=True, num_chunks=250, num_pages=40, batch_size=100),
    RAGIngestPlan(
        doc_id=SHA, source_name="a.pdf", replace=False, num_chunks=1, num_pages=1, batch_size=100,
        ingest_id="01JRUN", ingested_at=1765000000.5,
    ),
    RAGActivateResult(deleted=7),
    RAGActivateResult(deleted=0, superseded=True),
    RAGCleanupResult(discarded=3),
    RAGDocumentList(documents=[RAGDocument(doc_id=SHA, source="a.pdf", chunks=3), RAGDocument(doc_id=None, source="old.pdf", chunks=30)]),
    RAGUpsertResult(ingested=100),
    RAGIngestResult(doc_id=SHA, source_name="a.pdf", ingested=250, deleted=7),
    RAGIngestResult(doc_id=SHA, source_name="a.pdf", ingested=0, deleted=0, superseded=True),
    RAGSearchResult(contexts=["A tree."], sources=["a.pdf"], citations=[CITATION]),
    RAGQueryResult(answer="A tree.", sources=["a.pdf"], num_contexts=1, citations=[CITATION]),
]


@pytest.mark.parametrize("model", MODELS, ids=lambda m: type(m).__name__)
def test_models_round_trip_json(model):
    assert type(model).model_validate_json(model.model_dump_json()) == model


def test_citation_defaults():
    c = RAGCitation(source="a.pdf", text="x")  # a point stored by 0.1.0: no doc_id
    assert c.doc_id is None
    assert c.page is None
    assert c.quotes == []


def test_citation_quotes_not_shared():
    a, b = RAGCitation(source="a", text="x"), RAGCitation(source="b", text="y")
    a.quotes.append("q")
    assert b.quotes == []


def test_search_result_accepts_dict_citations():
    """QdrantStorage.search returns plain dicts; main.py builds a RAGSearchResult from them."""
    r = RAGSearchResult(contexts=["t"], sources=["a.pdf"], citations=[{"source": "a.pdf", "page": None, "text": "t"}])
    assert r.citations[0].page is None


def test_query_result_output_contract():
    """The run output read by rag_client.ask and documented in docs/interfaces.md."""
    out = next(m for m in MODELS if isinstance(m, RAGQueryResult)).model_dump()
    assert set(out) == {"answer", "sources", "num_contexts", "citations"}
    assert set(out["citations"][0]) == {"doc_id", "source", "page", "text", "quotes", "rerank_score"}


def test_upsert_result_output_contract():
    assert RAGUpsertResult(ingested=3).model_dump() == {"ingested": 3}


def test_ingest_result_output_contract():
    """The ingest run output read by rag_client.ingest_pdf; still has `ingested` as in 0.1.0."""
    out = RAGIngestResult(doc_id=SHA, source_name="a.pdf", ingested=3, deleted=0).model_dump()
    assert out == {"doc_id": SHA, "source_name": "a.pdf", "ingested": 3, "deleted": 0, "superseded": False}
