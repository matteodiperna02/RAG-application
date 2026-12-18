# 0010. Ingest in batches, one Inngest step per batch

- **Status:** Accepted, amended by [0017](0017-parallel-store-then-switch-ingestion.md)

> **Amended by [ADR-0017](0017-parallel-store-then-switch-ingestion.md) (2026-12-18):** the batches now run in parallel and read their chunks from `chunks/<doc_id>.json`, written by `load-and-chunk`, instead of the in-process `load_and_chunk_pdf_cached`.
- **Date:** 2026-12-08

## Context
Version 0.1.0 ingested a PDF in two steps: `load-and-chunk` returned every chunk text, and `embed-and-upsert` sent all chunks to OpenAI in one embeddings request and all points to Qdrant in one upsert (KI-2). A large PDF breaks this in several places:

- OpenAI accepts at most 2048 inputs and 300k tokens per embeddings request.
- Qdrant rejects requests over 32 MB; one 3072-dimension vector is about 60 KB as JSON, so a single upsert fails at roughly 500 chunks.
- Inngest stores every step output and limits its size (a few MB), so returning all chunk texts from `load-and-chunk` fails for long documents.
- One long step is retried from the beginning on any error, for example an OpenAI rate limit halfway through.

## Decision
- `EMBED_BATCH_SIZE = 100` in `config.py`: chunks per embeddings request and per upsert. 100 chunks of at most 1000 tokens are at most 100k tokens, and 100 vectors are a few MB.
- `load-and-chunk` returns a `RAGIngestPlan` (`source_id`, `file_hash`, `num_chunks`, `num_pages`, `batch_size`), not the chunk texts.
- The function runs one step `embed-and-upsert-N` per batch. Each one gets the chunks from `load_and_chunk_pdf_cached(path, file_hash)`, an in-process LRU cache, embeds them in one request and upserts them.
- Each batch first hashes the file. If the hash differs from the plan's, it raises `NonRetriableError`: the plan no longer describes the file.
- `embed_texts` also batches internally, so any caller is safe.
- The UI waits up to 30 minutes for an ingestion.

## Consequences
- PDFs of several hundred pages ingest. A 600-page test PDF ran as 6 batches.
- A failed batch is retried alone; finished batches are not redone and their points are not paid for twice.
- The dashboard shows progress batch by batch.
- The PDF is parsed once per backend process. After a uvicorn restart in the middle of a run, the next batch parses it again. This costs time, not correctness, because parsing is deterministic and the hash guards against a changed file.
- Inngest runs up to 1000 steps per function, so the limit is about 100,000 chunks per PDF, far above the 50 MB upload limit.
- Batches run one after the other. Parallel batches would be faster but would hit OpenAI rate limits sooner. Flow control is on the roadmap.

## Alternatives considered
- **Batch inside the single `embed-and-upsert` step:** this fixes the OpenAI and Qdrant limits but not the step output size, and a failure restarts all the batches.
- **Pass each batch's texts in the step output:** this still stores the whole document in the run state.
- **Token-based batching with `tiktoken`:** this is more precise, but chunks already have a token limit, so a fixed count is enough.
- **Fan out one event per batch to a child function:** this enables parallelism but adds an event, a function and the work of collecting results, which is not needed yet.
