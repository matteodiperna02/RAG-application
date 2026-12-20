import logging
import threading
import time
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path
from fastapi import FastAPI
import inngest
import inngest.fast_api
from inngest.experimental import ai
import os
from rag_application.config import (
    CLEANUP_CRON,
    DEFAULT_TOP_K,
    EMBED_BATCH_SIZE,
    INGEST_PARALLEL_STEPS,
    INGEST_THROTTLE_PER_MINUTE,
    INNGEST_APP_ID,
    LLM_MODEL,
    QUERY_CONCURRENCY,
    RERANK_CANDIDATES,
    STALE_INGEST_HOURS,
)
from rag_application.backend import chunk_store, rerank
from rag_application.backend.data_loader import embed_texts, file_sha256, load_and_chunk_pdf
from rag_application.backend.vector_db import QdrantStorage, chunk_payload, point_id, scope_filter
from rag_application.backend.answer import attach_quotes, llm_request_body, parse_answer
from rag_application.backend.custom_types import (
    RAGActivateResult,
    RAGCleanupResult,
    RAGDocumentList,
    RAGIngestPlan,
    RAGIngestResult,
    RAGQueryResult,
    RAGSearchResult,
    RAGUpsertResult,
)

inngest_client = inngest.Inngest(
    app_id=INNGEST_APP_ID,
    logger=logging.getLogger("uvicorn"),
    is_production=False,
    serializer=inngest.PydanticSerializer(),
)


@lru_cache(maxsize=1)
def storage() -> QdrantStorage:
    """One QdrantStorage per process (optimization-analysis.md § 5.1): one HTTP client, and the collection
    and its indexes checked once, instead of 2-3 extra requests in every step. Restart the backend after
    a re-index that changes the schema (docs/development.md § 6.5)."""
    return QdrantStorage()


def chunks_of(plan: RAGIngestPlan, pdf_path: str) -> tuple[list[str], list[int]]:
    """The chunks `load-and-chunk` stored for the document. If the file is gone (deleted by hand), they are
    made again from the PDF, provided it's still the same version."""
    stored = chunk_store.load_chunks(plan.doc_id)
    if stored is not None:
        return stored
    if not Path(pdf_path).exists() or file_sha256(pdf_path) != plan.doc_id:
        raise inngest.NonRetriableError(f"the chunks of {plan.source_name} are gone and {pdf_path} changed; ingest it again")
    chunks, pages = load_and_chunk_pdf(pdf_path)
    chunk_store.save_chunks(plan.doc_id, chunks, pages)
    return chunks, pages


def ingest_id_of(ctx: inngest.Context) -> str:
    """The ID tagging the points of an ingestion: its run ID, the same in every step and retry of the run,
    and the one the failure handler receives."""
    return ctx.run_id


async def discard_failed_ingest(ctx: inngest.Context):
    """on_failure of the ingest function: remove the points the failed run stored but never activated.
    The document's previous version, if any, was never touched, so it stays searchable (ADR-0017)."""
    run_id = ctx.event.data.get("run_id")
    return {"discarded": storage().discard_ingest(run_id) if run_id else 0}


@inngest_client.create_function(
    fn_id="RAG: Ingest PDF",
    trigger=inngest.TriggerEvent(event="rag/ingest_pdf"),
    # Concurrency counts steps: at most INGEST_PARALLEL_STEPS batches embed at the same time, across
    # every ingestion, which also bounds the load on the embeddings API (ADR-0017). Several ingestions
    # of the same name may overlap: the one started last wins (QdrantStorage.activate).
    concurrency=[inngest.Concurrency(limit=INGEST_PARALLEL_STEPS)],
    # New ingestions start at most INGEST_THROTTLE_PER_MINUTE per minute; the others wait their turn (KI-8)
    throttle=inngest.Throttle(limit=INGEST_THROTTLE_PER_MINUTE, period=60_000, burst=INGEST_THROTTLE_PER_MINUTE),
    on_failure=discard_failed_ingest,
)

async def rag_ingest_pdf(ctx: inngest.Context):
    data = ctx.event.data
    pdf_path = data["pdf_path"]
    # `source_id` is the 0.1.0 name of the field, still accepted
    source_name = data.get("source_name") or data.get("source_id") or Path(pdf_path).name
    replace = bool(data.get("replace", True))
    ingest_id = ingest_id_of(ctx)

    def _load() -> RAGIngestPlan:
        # Returns only counts: the chunk texts of a large PDF would exceed Inngest's step output limit.
        # The chunks are written to the chunk store, where every batch reads its slice (ADR-0017).
        doc_id = file_sha256(pdf_path)  # the document's identity: the hash of its bytes (ADR-0012)
        stored = chunk_store.load_chunks(doc_id)
        if stored is None:
            chunks, pages = load_and_chunk_pdf(pdf_path)
            chunk_store.save_chunks(doc_id, chunks, pages)
        else:
            chunks, pages = stored  # already parsed by an earlier ingestion of the same file
        return RAGIngestPlan(
            doc_id=doc_id,
            source_name=source_name,
            replace=replace,
            num_chunks=len(chunks),
            num_pages=len(set(pages)),
            batch_size=EMBED_BATCH_SIZE,
            ingest_id=ingest_id,
            ingested_at=time.time(),
        )

    def _upsert_batch(plan: RAGIngestPlan, start: int) -> RAGUpsertResult:
        chunks, pages = chunks_of(plan, pdf_path)
        end = min(start + plan.batch_size, plan.num_chunks)
        vecs = embed_texts(list(chunks[start:end]))
        # Stored inactive: invisible to searches until `activate` (ADR-0017)
        ids = [point_id(plan.doc_id, i, plan.ingest_id) for i in range(start, end)]
        payloads = [
            chunk_payload(plan.doc_id, plan.source_name, i, pages[i], chunks[i], plan.ingest_id, plan.ingested_at)
            for i in range(start, end)
        ]
        storage().upsert(ids, vecs, payloads)
        return RAGUpsertResult(ingested=end - start)

    def _activate(plan: RAGIngestPlan) -> RAGActivateResult:
        # The new version becomes searchable and the one it replaces is removed, in one Qdrant request:
        # the document is never missing from search, and a failed run leaves the old version as it was (KI-12)
        result = storage().activate(plan.doc_id, plan.source_name, plan.replace, plan.ingest_id, plan.ingested_at)
        return RAGActivateResult(**result)

    plan = await ctx.step.run("load-and-chunk", _load, output_type=RAGIngestPlan)

    # One step per batch, run in parallel (bounded by the function's concurrency): a failed batch is
    # retried alone, finished batches are not redone, and a large PDF takes about as long as its slowest batch
    starts = range(0, plan.num_chunks, plan.batch_size)
    batches = await ctx.group.parallel(
        tuple(
            (lambda n=n, start=start: ctx.step.run(
                f"embed-and-upsert-{n}", _upsert_batch, plan, start, output_type=RAGUpsertResult
            ))
            for n, start in enumerate(starts, start=1)
        )
    )
    activated = await ctx.step.run("activate", _activate, plan, output_type=RAGActivateResult)
    return RAGIngestResult(
        doc_id=plan.doc_id,
        source_name=plan.source_name,
        ingested=0 if activated.superseded else sum(b.ingested for b in batches),
        deleted=activated.deleted,
        superseded=activated.superseded,
    ).model_dump()


@inngest_client.create_function(
    fn_id="RAG: Clean up ingestions",
    trigger=inngest.TriggerCron(cron=CLEANUP_CRON),
)
async def rag_cleanup_ingestions(ctx: inngest.Context):
    """Daily: remove the points of ingestions never activated, older than STALE_INGEST_HOURS. Normally
    the failure handler removes them; this catches runs that were cancelled or lost (ADR-0017)."""

    def _cleanup() -> RAGCleanupResult:
        cutoff = time.time() - STALE_INGEST_HOURS * 3600
        return RAGCleanupResult(discarded=storage().discard_stale_ingests(cutoff))

    result = await ctx.step.run("discard-stale-ingests", _cleanup, output_type=RAGCleanupResult)
    return result.model_dump()


@inngest_client.create_function(
    fn_id="RAG: Query PDF",
    trigger=inngest.TriggerEvent(event="rag/query_pdf_ai"),
    # At most QUERY_CONCURRENCY questions run at the same time; the others are queued (KI-8)
    concurrency=[inngest.Concurrency(limit=QUERY_CONCURRENCY)],
)

async def rag_query_pdf_ai(ctx: inngest.Context): 
    question = ctx.event.data["question"]
    top_k = int(ctx.event.data.get("top_k", DEFAULT_TOP_K))
    # Optional: search only these documents (ADR-0013); both missing or empty = every document
    doc_ids = ctx.event.data.get("doc_ids") or []
    legacy_sources = ctx.event.data.get("legacy_sources") or []

    reranking = rerank.enabled()

    def _search(question: str, top_k: int = DEFAULT_TOP_K):
        query_vec = embed_texts([question])[0]
        # With reranking, search returns more candidates and the reranker keeps the best top_k (ADR-0020)
        limit = max(RERANK_CANDIDATES, top_k) if reranking else top_k
        found = storage().search(query_vec, limit, scope_filter(doc_ids, legacy_sources), query_text=question)
        return RAGSearchResult(contexts=found["contexts"], sources=found["sources"], citations=found["citations"])

    def _rerank(found: RAGSearchResult) -> RAGSearchResult:
        kept = rerank.rerank(question, [c.model_dump() for c in found.citations], top_k)
        return RAGSearchResult(
            contexts=[c["text"] for c in kept], sources=sorted({c["source"] for c in kept}), citations=kept
        )

    found = await ctx.step.run("embed-and-search", lambda: _search(question, top_k), output_type=RAGSearchResult)
    if reranking:
        found = await ctx.step.run("rerank", lambda: _rerank(found), output_type=RAGSearchResult)

    # adapter openai
    adapter = ai.openai.Adapter(
        auth_key=os.getenv("OPENAI_API_KEY"),
        model=LLM_MODEL
    )

    # model response params
    res = await ctx.step.ai.infer(
        "llm-answer", 
        adapter=adapter, 
        body=llm_request_body(question, found.citations),
    )

    answer, evidence = parse_answer(res["choices"][0]["message"]["content"])
    attach_quotes(found.citations, evidence)  # each quote goes to the passage it was taken from

    return RAGQueryResult(
        answer=answer,
        sources=found.sources,
        num_contexts=len(found.contexts),
        citations=found.citations,
    ).model_dump()


@inngest_client.create_function(
    fn_id="RAG: List documents",
    trigger=inngest.TriggerEvent(event="rag/list_documents"),
)
async def rag_list_documents(ctx: inngest.Context):
    """Every stored document, for the UI's library (ADR-0013)."""

    def _list() -> RAGDocumentList:
        return RAGDocumentList(documents=storage().list_documents())

    found = await ctx.step.run("list-documents", _list, output_type=RAGDocumentList)
    return found.model_dump()


def _warm_up_reranker() -> None:
    try:
        rerank.cross_encoder()
    except Exception:  # noqa: BLE001 - the backend still starts; the first question will report the error
        logging.getLogger("uvicorn").exception("could not load the reranker model")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Load the reranker in the background, so that the first question doesn't wait for it (ADR-0020)
    if rerank.enabled():
        threading.Thread(target=_warm_up_reranker, name="reranker-warm-up", daemon=True).start()
    yield


app = FastAPI(lifespan=lifespan)

inngest.fast_api.serve(app, inngest_client, [rag_ingest_pdf, rag_query_pdf_ai, rag_list_documents, rag_cleanup_ingestions])
