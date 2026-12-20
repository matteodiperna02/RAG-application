"""Runs the golden set through the product's retrieval and answer pipeline.

The steps are the same functions the Inngest functions call (chunking, embeddings, `QdrantStorage`,
`llm_request_body`, `parse_answer`, `attach_quotes`), without Inngest: the evaluation measures the
pipeline, not the orchestration. The corpus goes into its own collection, recreated on each run.
"""

import time
from dataclasses import dataclass
from pathlib import Path

from rag_application.backend import data_loader, rerank
from rag_application.backend.answer import attach_quotes, llm_request_body, parse_answer
from rag_application.backend.custom_types import RAGCitation
from rag_application.backend.vector_db import QdrantStorage, chunk_payload, point_id
from rag_application.config import (
    EMBED_DIM,
    LLM_MODEL,
    QDRANT_URL,
    RERANK_CANDIDATES,
    RERANK_MODEL,
    RERANK_THRESHOLD,
    SCORE_THRESHOLD,
    SEARCH_MODE,
)
from rag_application.evaluation import judge as judge_module
from rag_application.evaluation import metrics
from rag_application.evaluation.dataset import GoldenItem
from rag_application.ui.evidence import find_evidence


@dataclass
class RunOptions:
    top_k: int
    judge_model: str | None  # None: no LLM-as-judge (answer quality scores are left empty)
    search_mode: str = SEARCH_MODE  # hybrid, dense or sparse (QdrantStorage.search)
    score_threshold: float = SCORE_THRESHOLD  # passages below this cosine similarity are dropped; 0 = off
    rerank_model: str = RERANK_MODEL  # "none" or empty: no reranking (ADR-0020)
    rerank_candidates: int = RERANK_CANDIDATES  # passages search returns for the reranker
    rerank_threshold: float = RERANK_THRESHOLD  # passages below this relevance are dropped; 0 = off

    @property
    def reranking(self) -> bool:
        return rerank.enabled(self.rerank_model)


def fresh_storage(collection: str, url: str = QDRANT_URL) -> QdrantStorage:
    """An empty collection for the eval corpus: deleted first if it already exists."""
    storage = QdrantStorage(url=url, collection=collection, dim=EMBED_DIM)
    storage.client.delete_collection(collection)
    return QdrantStorage(url=url, collection=collection, dim=EMBED_DIM)


def ingest_corpus(storage: QdrantStorage, pdfs: dict[str, Path]) -> dict:
    """Index each PDF as `rag/ingest_pdf` does. Returns {"documents", "pages", "chunks"}."""
    pages_total = chunks_total = 0
    for source, path in pdfs.items():
        doc_id = data_loader.file_sha256(str(path))
        chunks, pages = data_loader.load_and_chunk_pdf(str(path))
        if chunks:
            vectors = data_loader.embed_texts(chunks)
            storage.upsert(
                [point_id(doc_id, i) for i in range(len(chunks))],
                vectors,
                [chunk_payload(doc_id, source, i, pages[i], chunks[i]) for i in range(len(chunks))],
            )
        pages_total += len(set(pages))
        chunks_total += len(chunks)
    return {"documents": len(pdfs), "pages": pages_total, "chunks": chunks_total}


def _locate_quotes(citations: list[RAGCitation], pdfs: dict[str, Path]) -> tuple[int, int]:
    """(quotes, quotes located in their PDF), as the UI's evidence preview would find them."""
    total = located = 0
    for c in citations:
        if not c.quotes:
            continue
        total += len(c.quotes)
        path = pdfs.get(c.source)
        if path is None:
            continue
        ev = find_evidence(path, [(c.page, q) for q in c.quotes])
        located += len(c.quotes) - len(ev.not_found)
    return total, located


def evaluate_item(item: GoldenItem, storage: QdrantStorage, pdfs: dict[str, Path], options: RunOptions) -> dict:
    """Ask one question and score it. Errors are recorded in the result instead of stopping the run."""
    result = {"id": item.id, "type": item.type, "question": item.question, "answerable": item.answerable}
    client = data_loader.openai_client()
    try:
        # embed-and-search, as in rag_query_pdf_ai
        t0 = time.perf_counter()
        limit = max(options.rerank_candidates, options.top_k) if options.reranking else options.top_k
        found = storage.search(
            data_loader.embed_texts([item.question])[0], limit, query_text=item.question, mode=options.search_mode,
            score_threshold=options.score_threshold,
        )
        hits = found["citations"]
        t_search = time.perf_counter()

        # rerank, as in rag_query_pdf_ai
        if options.reranking:
            hits = rerank.rerank(
                item.question, hits, options.top_k, options.rerank_threshold,
                scorer=lambda q, texts: rerank.scores(q, texts, options.rerank_model),
            )
        citations = [RAGCitation(**c) for c in hits]
        t1 = time.perf_counter()

        # llm-answer
        response = client.chat.completions.create(model=LLM_MODEL, **llm_request_body(item.question, citations))
        answer, evidence = parse_answer(response.choices[0].message.content)
        attach_quotes(citations, evidence)
        t2 = time.perf_counter()

        retrieved = [(c.source, c.page) for c in citations]
        quotes, located = _locate_quotes(citations, pdfs)
        refused = quotes == 0  # the prompt asks for empty evidence when the passages lack the answer
        result.update(
            search_mode=storage.effective_mode(options.search_mode, item.question),
            retrieved=[{"source": s, "page": p} for s, p in retrieved],
            answer=answer,
            refused=refused,
            quotes=quotes,
            quotes_located=located,
            latency_s={"retrieval": t1 - t0, "answer": t2 - t1, **({"rerank": t1 - t_search} if options.reranking else {})},
            tokens={"answer_prompt": response.usage.prompt_tokens, "answer_completion": response.usage.completion_tokens},
        )
        if item.answerable:
            expected = item.expected_pages
            result.update(
                recall_at_1=metrics.recall_at_k(retrieved, expected, 1),
                recall_at_k=metrics.recall_at_k(retrieved, expected, options.top_k),
                reciprocal_rank=metrics.reciprocal_rank(retrieved, expected),
                ndcg_at_k=metrics.ndcg_at_k(retrieved, expected, options.top_k),
            )

        judgement = None
        if options.judge_model and not refused:
            t3 = time.perf_counter()
            judgement, usage = judge_module.judge(
                client, options.judge_model, item.question, item.reference_answer, answer, [c.text for c in citations]
            )
            result["latency_s"]["judge"] = time.perf_counter() - t3
            result["tokens"].update(judge_prompt=usage["prompt"], judge_completion=usage["completion"])
        elif options.judge_model and item.answerable:
            # Refusing an answerable question: nothing to check for faithfulness, but the answer is wrong
            judgement = {"explanation": "refused an answerable question", "faithfulness": None, "relevance": None, "correctness": 1}
        result["judgement"] = judgement
    except Exception as e:  # noqa: BLE001 - one failing question must not lose the whole run
        result["error"] = f"{type(e).__name__}: {e}"
    return result


def run(items: list[GoldenItem], storage: QdrantStorage, pdfs: dict[str, Path], options: RunOptions, progress=None) -> list[dict]:
    results = []
    for n, item in enumerate(items, start=1):
        results.append(evaluate_item(item, storage, pdfs, options))
        if progress:
            progress(n, len(items), results[-1])
    return results
