import logging
from fastapi import FastAPI
import inngest
import inngest.fast_api
from inngest.experimental import ai
import uuid
import os
import json
from rag_application.config import DEFAULT_TOP_K, INNGEST_APP_ID, LLM_MAX_TOKENS, LLM_MODEL, LLM_TEMPERATURE
from rag_application.backend.data_loader import load_and_chunk_pdf, embed_texts
from rag_application.backend.vector_db import QdrantStorage
from rag_application.backend.custom_types import RAGQueryResult, RAGChunkAndSrc, RAGSearchResult, RAGUpsertResult

# Structured answer: the text plus the exact sentences it relies on, used by the UI to highlight evidence
ANSWER_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "rag_answer",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["answer", "evidence"],
            "properties": {
                "answer": {"type": "string"},
                "evidence": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["passage", "quote"],
                        "properties": {
                            "passage": {"type": "integer", "description": "Number of the passage, e.g. 1 for [1]"},
                            "quote": {"type": "string", "description": "Exact sentence copied from that passage"},
                        },
                    },
                },
            },
        },
    },
}

inngest_client = inngest.Inngest(
    app_id=INNGEST_APP_ID,
    logger=logging.getLogger("uvicorn"),
    is_production=False,
    serializer=inngest.PydanticSerializer(),
)

@inngest_client.create_function(
    fn_id="RAG: Ingest PDF",
    trigger=inngest.TriggerEvent(event="rag/ingest_pdf"),
)

async def rag_ingest_pdf(ctx: inngest.Context):
    def _load(ctx: inngest.Context) -> RAGChunkAndSrc: 
        pdf_path = ctx.event.data["pdf_path"]
        source_id = ctx.event.data.get("source_id", pdf_path)
        chunks, pages = load_and_chunk_pdf(pdf_path)
        return RAGChunkAndSrc(chunks=chunks, pages=pages, source_id=source_id)

    def _upsert(chunks_and_src: RAGChunkAndSrc) -> RAGUpsertResult:
        chunks = chunks_and_src.chunks
        pages = chunks_and_src.pages
        source_id = chunks_and_src.source_id
        vecs = embed_texts(chunks)
        ids = [str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source_id}:{i}")) for i in range(len(chunks))]
        payloads = [{"source": source_id, "page": pages[i], "text": chunks[i]} for i in range(len(chunks))]
        QdrantStorage().upsert(ids, vecs, payloads)
        return RAGUpsertResult(ingested=len(chunks))

    chunks_and_src = await ctx.step.run("load-and-chunk", lambda: _load(ctx), output_type=RAGChunkAndSrc)
    inngested = await ctx.step.run("embed-and-upsert", lambda: _upsert(chunks_and_src), output_type=RAGUpsertResult)
    return inngested.model_dump()

@inngest_client.create_function(
    fn_id="RAG: Query PDF", 
    trigger=inngest.TriggerEvent(event="rag/query_pdf_ai")
)

async def rag_query_pdf_ai(ctx: inngest.Context): 
    def _search(question: str, top_k: int = DEFAULT_TOP_K):
        query_vec = embed_texts([question])[0]
        store = QdrantStorage()
        found = store.search(query_vec, top_k)
        return RAGSearchResult(contexts=found["contexts"], sources=found["sources"], citations=found["citations"])
    
    # LLM prompt construction 
    question = ctx.event.data["question"]
    top_k = int(ctx.event.data.get("top_k", DEFAULT_TOP_K))

    found = await ctx.step.run("embed-and-search", lambda: _search(question, top_k), output_type=RAGSearchResult)

    # Numbered passages, so the model can say which one each quote comes from
    context_block = "\n\n".join(
        f"[{i}] ({c.source}, page {c.page or '?'})\n{c.text}" for i, c in enumerate(found.citations, start=1)
    )
    user_content = (
        "Use the following numbered passages to answer the question.\n\n"
        f"Passages:\n{context_block}\n\n"
        f"Question: {question}\n\n"
        "Answer concisely using only the passages above. "
        "In `evidence`, list the sentences you relied on: for each one, the passage number and a quote "
        "copied word for word from that passage (one or two full sentences, no ellipses, no paraphrasing). "
        "If the passages don't contain the answer, say so and leave `evidence` empty."
    )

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
                {"role": "system", "content": "You answer questions using only the provided context."},
                {"role": "user", "content": user_content}
            ],
            "response_format": ANSWER_FORMAT,
        }
    )

    content = res["choices"][0]["message"]["content"]
    try:
        parsed = json.loads(content)
        answer, evidence = parsed["answer"].strip(), parsed.get("evidence") or []
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
        answer, evidence = content.strip(), []

    # Attach each quote to the passage it was taken from
    for e in evidence:
        i, quote = e.get("passage"), (e.get("quote") or "").strip()
        if isinstance(i, int) and 1 <= i <= len(found.citations) and quote:
            found.citations[i - 1].quotes.append(quote)

    return RAGQueryResult(
        answer=answer,
        sources=found.sources,
        num_contexts=len(found.contexts),
        citations=found.citations,
    ).model_dump()


app = FastAPI()

inngest.fast_api.serve(app, inngest_client, [rag_ingest_pdf, rag_query_pdf_ai])
