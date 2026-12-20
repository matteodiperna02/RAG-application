"""Reranking (backend/rerank.py, ADR-0020) with a fake scorer: no model is loaded, no network."""

import pytest

from rag_application.backend import rerank


def cites(*texts):
    return [{"source": "a.pdf", "page": n, "text": t} for n, t in enumerate(texts, start=1)]


def by_length(question, texts):
    """Fake relevance: longer text = more relevant, scaled into 0-1."""
    return [len(t) / 100 for t in texts]


def test_reorders_by_relevance_and_keeps_top_k():
    kept = rerank.rerank("q", cites("aa", "aaaa", "a", "aaa"), top_k=2, threshold=0, scorer=by_length)
    assert [c["text"] for c in kept] == ["aaaa", "aaa"]
    assert [c["rerank_score"] for c in kept] == [0.04, 0.03]
    assert [c["page"] for c in kept] == [2, 4]  # the other fields travel with the text


def test_threshold_drops_irrelevant_passages_even_below_top_k():
    kept = rerank.rerank("q", cites("a" * 50, "a" * 10, "a" * 80), top_k=3, threshold=0.4, scorer=by_length)
    assert [len(c["text"]) for c in kept] == [80, 50]


def test_threshold_can_drop_everything():
    assert rerank.rerank("q", cites("a", "b"), top_k=5, threshold=0.9, scorer=by_length) == []


def test_ties_keep_the_search_order():
    kept = rerank.rerank("q", cites("x", "y", "z"), top_k=3, threshold=0, scorer=lambda q, t: [0.5, 0.5, 0.5])
    assert [c["text"] for c in kept] == ["x", "y", "z"]


def test_no_citations_means_no_model_call():
    def boom(q, t):
        raise AssertionError("the model must not be called without passages")

    assert rerank.rerank("q", [], top_k=5, scorer=boom) == []


def test_input_citations_are_not_modified():
    original = cites("aa", "a")
    rerank.rerank("q", original, top_k=1, threshold=0, scorer=by_length)
    assert "rerank_score" not in original[0]


def test_scores_are_sigmoid_of_the_model_logits(monkeypatch):
    class FakeEncoder:
        def rerank(self, query, documents, batch_size):
            return [0.0, 4.0, -800.0]  # -800 would overflow a naive exp()

    monkeypatch.setattr(rerank, "cross_encoder", lambda model: FakeEncoder())
    s = rerank.scores("q", ["a", "b", "c"], model="any")
    assert s[0] == 0.5 and 0.98 < s[1] < 0.99 and s[2] == 0.0
    assert rerank.scores("q", [], model="any") == []


@pytest.mark.parametrize("model, on", [("BAAI/bge-reranker-v2-m3-int8", True), ("none", False), ("NONE", False), ("", False), (None, False)])
def test_enabled(model, on):
    assert rerank.enabled(model) is on


def test_refuses_a_non_commercial_model():
    """The project is a service (ADR-0019): models whose license forbids commercial use are refused."""
    with pytest.raises(ValueError, match="commercial"):
        rerank.check_model("jinaai/jina-reranker-v2-base-multilingual")


def test_refuses_an_unknown_model():
    with pytest.raises(ValueError, match="unknown reranker model"):
        rerank.check_model("someone/not-a-model")


def test_accepts_the_default_model():
    rerank.check_model("BAAI/bge-reranker-v2-m3-int8")  # Apache-2.0; checked from fastembed's list, no download


def test_cli_does_nothing_when_off(capsys):
    assert rerank.main([]) == 0  # RAG_RERANK_MODEL=none in tests
    assert "off" in capsys.readouterr().out
