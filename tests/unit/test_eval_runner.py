"""The evaluation runner and report, with OpenAI and Qdrant faked (rag_application/evaluation)."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from conftest import FakeEmbeddings
from pdf_factory import make_pdf
from rag_application.backend import data_loader
from rag_application.backend.answer import ANSWER_FORMAT
from rag_application.config import LLM_MODEL
from rag_application.evaluation import report, runner
from rag_application.evaluation.dataset import GoldenItem, Location
from rag_application.evaluation.judge import JUDGE_FORMAT

PAGE_1 = "The annual fee is EUR 100. It is invoiced every quarter in advance."
PAGE_2 = "The warranty lasts 24 months from the date of purchase."


class FakeChat:
    """Answers with a quote from passage 1, unless told to refuse; grades every answer 5/5/4."""

    def __init__(self, refuse_questions=()):
        self.refuse_questions = set(refuse_questions)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if kwargs["response_format"] is JUDGE_FORMAT:
            content = {"explanation": "ok", "faithfulness": 5, "relevance": 5, "correctness": 4}
        else:
            prompt = kwargs["messages"][1]["content"]
            if any(q in prompt for q in self.refuse_questions):
                content = {"answer": "The documents don't say.", "evidence": []}
            else:
                passage = prompt.split("[1] (", 1)[1].split("\n", 1)[1]
                content = {"answer": "From passage 1.", "evidence": [{"passage": 1, "quote": passage.split(".")[0] + "."}]}
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(content)))],
            usage=SimpleNamespace(prompt_tokens=200, completion_tokens=30),
        )


class FakeStorage:
    """search() returns fixed passages, in this order, whatever the vector."""

    def __init__(self, passages):
        self.passages = passages  # [(source, page, text)]
        self.upserts = []

    hybrid = True

    def effective_mode(self, mode=None, query_text=None):
        return mode or "hybrid"

    def search(self, vector, top_k, query_filter=None, query_text=None, mode=None, score_threshold=None):
        self.last_search = {"query_text": query_text, "mode": mode, "score_threshold": score_threshold}
        hits = self.passages[:top_k]
        return {
            "contexts": [t for _, _, t in hits],
            "sources": sorted({s for s, _, _ in hits}),
            "citations": [{"doc_id": "d", "source": s, "page": p, "text": t} for s, p, t in hits],
        }

    def upsert(self, ids, vectors, payloads):
        self.upserts.append((ids, vectors, payloads))


@pytest.fixture
def pdfs(tmp_path):
    return {"doc.pdf": make_pdf(tmp_path / "doc.pdf", [PAGE_1, PAGE_2])}


@pytest.fixture
def fake_client(monkeypatch):
    client = SimpleNamespace(embeddings=FakeEmbeddings(), chat=SimpleNamespace(completions=FakeChat(["vacation"])))
    monkeypatch.setattr(data_loader, "openai_client", lambda: client)
    return client


ITEMS = [
    GoldenItem("f-1", "fact", "What is the annual fee?", (Location("doc.pdf", 1, ("annual fee",)),), "EUR 100."),
    GoldenItem("f-2", "fact", "How long is the warranty?", (Location("doc.pdf", 2, ("24 months",)),), "24 months."),
    GoldenItem("u-1", "unanswerable", "How many vacation days?", (), "Not stated."),
]


def test_ingest_corpus_stores_chunks_like_the_ingest_function(fake_client, pdfs):
    storage = FakeStorage([])
    stats = runner.ingest_corpus(storage, pdfs)
    assert stats == {"documents": 1, "pages": 2, "chunks": 2}
    (ids, vectors, payloads), = storage.upserts
    assert len(ids) == len(vectors) == 2
    assert [p["page"] for p in payloads] == [1, 2]
    assert set(payloads[0]) == {"doc_id", "source", "chunk_index", "page", "text"}
    assert payloads[0]["source"] == "doc.pdf" and len(payloads[0]["doc_id"]) == 64


def test_run_scores_retrieval_answers_and_refusals(fake_client, pdfs):
    storage = FakeStorage([("doc.pdf", 1, PAGE_1), ("doc.pdf", 2, PAGE_2)])
    results = runner.run(ITEMS, storage, pdfs, runner.RunOptions(top_k=2, judge_model="judge"))
    by_id = {r["id"]: r for r in results}

    assert by_id["f-1"]["recall_at_k"] == 1.0 and by_id["f-1"]["reciprocal_rank"] == 1.0
    assert by_id["f-2"]["recall_at_k"] == 1.0 and by_id["f-2"]["reciprocal_rank"] == 0.5
    assert by_id["f-1"]["recall_at_1"] == 1.0 and by_id["f-2"]["recall_at_1"] == 0.0
    assert by_id["f-1"]["quotes"] == by_id["f-1"]["quotes_located"] == 1
    assert by_id["f-1"]["judgement"]["correctness"] == 4
    assert by_id["u-1"]["refused"] is True and by_id["u-1"]["judgement"] is None
    assert "recall_at_k" not in by_id["u-1"]

    assert storage.last_search["query_text"] == ITEMS[-1].question and storage.last_search["mode"] == "hybrid"
    assert by_id["f-1"]["search_mode"] == "hybrid"

    # the answer request is the product's own: same model and schema as `llm-answer`
    answer_calls = [c for c in fake_client.chat.completions.calls if c["response_format"] is ANSWER_FORMAT]
    assert len(answer_calls) == 3 and all(c["model"] == LLM_MODEL for c in answer_calls)

    summary = report.summarize(results)
    assert summary["errors"] == 0
    assert summary["retrieval"]["recall_at_k"] == 1.0
    assert summary["retrieval"]["recall_at_1"] == 0.5
    assert summary["retrieval"]["mrr"] == 0.75
    assert summary["answer"]["correctness"] == 0.75
    assert summary["refusal"] == {"correct_refusal_rate": 1.0, "false_refusal_rate": 0.0}
    assert summary["evidence"]["located_rate"] == 1.0
    assert summary["tokens"]["judge_total"] == 2 * 230
    assert summary["by_type"]["fact"]["n"] == 2


def test_refusing_an_answerable_question_scores_zero_correctness(fake_client, pdfs):
    item = GoldenItem("f-3", "fact", "How many vacation days are in the contract?", (Location("doc.pdf", 1, ("fee",)),), "x")
    (result,) = runner.run([item], FakeStorage([("doc.pdf", 1, PAGE_1)]), pdfs, runner.RunOptions(top_k=1, judge_model="j"))
    assert result["refused"] is True
    assert result["judgement"]["correctness"] == 1 and result["judgement"]["faithfulness"] is None
    assert report.summarize([result])["refusal"]["false_refusal_rate"] == 1.0


def test_without_judge_no_judge_calls(fake_client, pdfs):
    runner.run(ITEMS, FakeStorage([("doc.pdf", 1, PAGE_1)]), pdfs, runner.RunOptions(top_k=1, judge_model=None))
    assert all(c["response_format"] is ANSWER_FORMAT for c in fake_client.chat.completions.calls)


def test_an_error_is_recorded_and_the_run_goes_on(fake_client, pdfs):
    class Broken(FakeStorage):
        def search(self, *a, **k):
            raise ConnectionError("qdrant down")

    results = runner.run(ITEMS[:2], Broken([]), pdfs, runner.RunOptions(top_k=1, judge_model=None))
    assert [r["error"] for r in results] == ["ConnectionError: qdrant down"] * 2
    assert report.summarize(results)["errors"] == 2


# --- report ---------------------------------------------------------------------------------
def _report(**summary_overrides) -> dict:
    summary = {
        "questions": 10, "errors": 0,
        "retrieval": {"recall_at_k": 0.9, "mrr": 0.8, "ndcg_at_k": 0.85},
        "answer": {"faithfulness": 0.9, "relevance": 0.9, "correctness": 0.8, "judged": 9},
        "evidence": {"quotes": 20, "located_rate": 0.95},
        "refusal": {"correct_refusal_rate": 1.0, "false_refusal_rate": 0.1},
        "latency_s": {"retrieval_p50": 0.5},
        "tokens": {"judge_total": 1000},
        "by_type": {},
    }
    for path, value in summary_overrides.items():
        group, key = path.split("__")
        summary[group][key] = value
    meta = {"dataset_fingerprint": "f", "judge_model": "j", "judge_rubric_version": 1, "top_k": 5}
    return {"meta": meta, "summary": summary}


def test_no_regression_against_itself():
    assert report.regressions(_report(), _report()) == []


def test_regressions_respect_direction_and_tolerance():
    found = report.regressions(
        _report(),
        _report(retrieval__recall_at_k=0.85, retrieval__mrr=0.79, refusal__false_refusal_rate=0.4, latency_s__retrieval_p50=9.0),
    )
    assert any(f.startswith("retrieval.recall_at_k") for f in found)
    assert not any(f.startswith("retrieval.mrr") for f in found)  # within tolerance
    assert any(f.startswith("refusal.false_refusal_rate") for f in found)  # lower is better: it went up
    assert not any(f.startswith("latency_s") for f in found)  # not guarded


def test_comparison_marks_better_and_worse_and_warns_on_other_dataset():
    other = _report(retrieval__recall_at_k=1.0, refusal__false_refusal_rate=0.3)
    other["meta"]["dataset_fingerprint"] = "g"
    text = report.format_comparison(_report(), other)
    line = next(l for l in text.splitlines() if "retrieval.recall_at_k" in l)
    assert "+0.100" in line and "better" in line
    assert "worse" in next(l for l in text.splitlines() if "false_refusal_rate" in l)
    assert "dataset_fingerprint differs" in text


def test_default_output_path_never_overwrites(tmp_path):
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    first = report.default_output_path(tmp_path, {"sha": "abc1234", "dirty": True}, now)
    assert first.name == "2026-12-17-abc1234-dirty.json"
    report.write_report({"x": 1}, first)
    assert report.default_output_path(tmp_path, {"sha": "abc1234", "dirty": True}, now).name == "2026-12-17-abc1234-dirty-2.json"
    assert report.load_report(first) == {"x": 1}


def test_format_summary_lists_every_metric():
    rep = _report()
    rep["meta"] |= {"timestamp": "2026-12-17T10:00:00+00:00", "git": {"sha": "abc1234", "dirty": False},
                    "config": {"llm_model": "m"}}
    rep["summary"]["by_type"] = {"fact": {"n": 2, "recall_at_k": 1.0, "correctness": None}}
    text = report.format_summary(rep)
    assert "git abc1234" in text and "judge=j" in text
    assert "retrieval.recall_at_k" in text and "fact n=2 recall=1.000 correct=-" in text


def test_git_state(tmp_path):
    state = report.git_state()
    assert len(state["sha"]) >= 7 and isinstance(state["dirty"], bool)
    assert report.git_state(tmp_path) == {"sha": "unknown", "dirty": None}  # not a repository


def test_reranking_reorders_the_search_candidates(fake_client, pdfs, monkeypatch):
    """With a reranker, search returns the candidates and the reranker picks top_k, as in rag_query_pdf_ai."""
    from rag_application.backend import rerank

    monkeypatch.setattr(rerank, "scores", lambda q, texts, model=None: [0.9 if "warranty" in t else 0.1 for t in texts])
    storage = FakeStorage([("doc.pdf", 1, PAGE_1), ("doc.pdf", 2, PAGE_2)])
    options = runner.RunOptions(top_k=1, judge_model=None, rerank_model="fake/model", rerank_candidates=10, rerank_threshold=0)
    (result,) = runner.run([ITEMS[1]], storage, pdfs, options)
    assert result["retrieved"] == [{"source": "doc.pdf", "page": 2}]  # search ranked page 1 first
    assert "rerank" in result["latency_s"]


def test_no_reranking_with_model_none(fake_client, pdfs, monkeypatch):
    from rag_application.backend import rerank

    monkeypatch.setattr(rerank, "scores", lambda *a, **k: pytest.fail("no reranking expected"))
    options = runner.RunOptions(top_k=1, judge_model=None, rerank_model="none")
    (result,) = runner.run([ITEMS[1]], FakeStorage([("doc.pdf", 1, PAGE_1), ("doc.pdf", 2, PAGE_2)]), pdfs, options)
    assert result["retrieved"] == [{"source": "doc.pdf", "page": 1}] and "rerank" not in result["latency_s"]
