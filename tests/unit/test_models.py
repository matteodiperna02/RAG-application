"""Pydantic models passed between Inngest steps: they must round-trip through JSON."""

import pytest

from rag_application.backend.custom_types import (
    RAGCitation,
    RAGIngestPlan,
    RAGQueryResult,
    RAGSearchResult,
    RAGUpsertResult,
)

CITATION = RAGCitation(source="a.pdf", page=2, text="A tree.", quotes=["A tree."])

MODELS = [
    RAGIngestPlan(source_id="a.pdf", file_hash="ab" * 32, num_chunks=250, num_pages=40, batch_size=100),
    RAGUpsertResult(ingested=100),
    RAGSearchResult(contexts=["A tree."], sources=["a.pdf"], citations=[CITATION]),
    RAGQueryResult(answer="A tree.", sources=["a.pdf"], num_contexts=1, citations=[CITATION]),
]


@pytest.mark.parametrize("model", MODELS, ids=lambda m: type(m).__name__)
def test_models_round_trip_json(model):
    assert type(model).model_validate_json(model.model_dump_json()) == model


def test_citation_defaults():
    c = RAGCitation(source="a.pdf", text="x")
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
    out = MODELS[3].model_dump()
    assert set(out) == {"answer", "sources", "num_contexts", "citations"}
    assert set(out["citations"][0]) == {"source", "page", "text", "quotes"}


def test_upsert_result_output_contract():
    assert RAGUpsertResult(ingested=3).model_dump() == {"ingested": 3}
