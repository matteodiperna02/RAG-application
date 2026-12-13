import logging
from pathlib import Path
from fastapi import FastAPI
import inngest
import inngest.fast_api
from inngest.experimental import ai
import os
from rag_application.config import DEFAULT_TOP_K, EMBED_BATCH_SIZE, INNGEST_APP_ID, LLM_MAX_TOKENS, LLM_MODEL, LLM_TEMPERATURE
from rag_application.backend.data_loader import embed_texts, file_sha256, load_and_chunk_pdf_cached
from rag_application.backend.vector_db import QdrantStorage, point_id, scope_filter, stale_points_filter
from rag_application.backend.answer import ANSWER_FORMAT, SYSTEM_PROMPT, attach_quotes, build_user_prompt, parse_answer
from rag_application.backend.custom_types import (
    RAGDeleteResult,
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

@inngest_client.create_function(
    fn_id="RAG: Ingest PDF",
    trigger=inngest.TriggerEvent(event="rag/ingest_pdf"),
    # One ingestion at a time per name: otherwise one run's `delete-old` could remove the points
    # another run with the same name has just stored (ADR-0012)
    concurrency=[inngest.Concurrency(limit=1, key="event.data.source_name")],
)

async def rag_ingest_pdf(ctx: inngest.Context):
    data = ctx.event.data
    pdf_path = data["pdf_path"]
    # `source_id` is the 0.1.0 name of the field, still accepted
    source_name = data.get("source_name") or data.get("source_id") or Path(pdf_path).name
    replace = bool(data.get("replace", True))

    def _load() -> RAGIngestPlan:
        # Returns only counts: the chunk texts of a large PDF would exceed Inngest's step output limit
        doc_id = file_sha256(pdf_path)  # the document's identity: the hash of its bytes (ADR-0012)
        chunks, pages = load_and_chunk_pdf_cached(pdf_path, doc_id)
        return RAGIngestPlan(
            doc_id=doc_id,
            source_name=source_name,
            replace=replace,
            num_chunks=len(chunks),
            num_pages=len(set(pages)),
            batch_size=EMBED_BATCH_SIZE,
        )

    def _delete_old(plan: RAGIngestPlan) -> RAGDeleteResult:
        # Before storing: an earlier copy of this document (possibly with more chunks: KI-1) and,
        # with replace, every other document with the same name (KI-4)
        query_filter = stale_points_filter(plan.doc_id, plan.source_name, plan.replace)
        return RAGDeleteResult(deleted=QdrantStorage().delete(query_filter))

    def _upsert_batch(plan: RAGIngestPlan, start: int) -> RAGUpsertResult:
        if file_sha256(pdf_path) != plan.doc_id:
            raise inngest.NonRetriableError(f"{pdf_path} changed during ingestion; ingest it again")
        chunks, pages = load_and_chunk_pdf_cached(pdf_path, plan.doc_id)  # parsed again only after a restart
        end = min(start + plan.batch_size, plan.num_chunks)
        vecs = embed_texts(list(chunks[start:end]))
        ids = [point_id(plan.doc_id, i) for i in range(start, end)]
        payloads = [
            {"doc_id": plan.doc_id, "source": plan.source_name, "chunk_index": i, "page": pages[i], "text": chunks[i]}
            for i in range(start, end)
        ]
        QdrantStorage().upsert(ids, vecs, payloads)
        return RAGUpsertResult(ingested=end - start)

    plan = await ctx.step.run("load-and-chunk", _load, output_type=RAGIngestPlan)
    removed = await ctx.step.run("delete-old", _delete_old, plan, output_type=RAGDeleteResult)

    # One step per batch: a failed batch is retried alone, and finished batches are not redone
    ingested = 0
    for n, start in enumerate(range(0, plan.num_chunks, plan.batch_size), start=1):
        batch = await ctx.step.run(
            f"embed-and-upsert-{n}", _upsert_batch, plan, start, output_type=RAGUpsertResult
        )
        ingested += batch.ingested
    return RAGIngestResult(
        doc_id=plan.doc_id, source_name=plan.source_name, ingested=ingested, deleted=removed.deleted
    ).model_dump()

@inngest_client.create_function(
    fn_id="RAG: Query PDF", 
    trigger=inngest.TriggerEvent(event="rag/query_pdf_ai")
)

async def rag_query_pdf_ai(ctx: inngest.Context): 
    question = ctx.event.data["question"]
    top_k = int(ctx.event.data.get("top_k", DEFAULT_TOP_K))
    # Optional: search only these documents (ADR-0013); both missing or empty = every document
    doc_ids = ctx.event.data.get("doc_ids") or []
    legacy_sources = ctx.event.data.get("legacy_sources") or []

    def _search(question: str, top_k: int = DEFAULT_TOP_K):
        query_vec = embed_texts([question])[0]
        store = QdrantStorage()
        found = store.search(query_vec, top_k, scope_filter(doc_ids, legacy_sources))
        return RAGSearchResult(contexts=found["contexts"], sources=found["sources"], citations=found["citations"])

    # LLM prompt construction

    found = await ctx.step.run("embed-and-search", lambda: _search(question, top_k), output_type=RAGSearchResult)

    user_content = build_user_prompt(question, found.citations)

    # adapter openai
    adapter = ai.openai.Adapter(
        auth_key=os.getenv("OPENAI_API_KEY"),
        model=LLM_MODEL
    )

    # model response params
    res = await ctx.step.ai.infer(
        "llm-answer", 
        adapter=adapter, 
        body={
            "max_tokens": LLM_MAX_TOKENS,
            "temperature": LLM_TEMPERATURE,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content}
            ],
            "response_format": ANSWER_FORMAT,
        }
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
        return RAGDocumentList(documents=QdrantStorage().list_documents())

    found = await ctx.step.run("list-documents", _list, output_type=RAGDocumentList)
    return found.model_dump()


app = FastAPI()

inngest.fast_api.serve(app, inngest_client, [rag_ingest_pdf, rag_query_pdf_ai, rag_list_documents])
