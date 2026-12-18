# 0017. Ingestion: stored chunks, parallel batches, store then switch

- **Status:** Accepted
- **Date:** 2026-12-18
- **Changes:** [ADR-0004](0004-deterministic-point-ids.md) (point IDs), [ADR-0010](0010-batched-ingestion-steps.md) (sequential batches, in-process parse cache), [ADR-0012](0012-content-hash-document-identity.md) (`delete-old` before storing, one run per name)

## Context
Since 0.2.0, `rag/ingest_pdf` runs `load-and-chunk`, then `delete-old`, then one `embed-and-upsert-N` step per batch of 100 chunks, one after the other ([optimization-analysis.md § 4](../optimization-analysis.md#4-ingestion-pipeline)). This has three problems:

- **Slow on large PDFs (§ 4.1).** A 600-page PDF waits for six OpenAI requests in a row.
- **The batches depend on one process (§ 4.2).** Each batch takes its chunks from `load_and_chunk_pdf_cached`, an `lru_cache` in the backend process, and hashes the whole PDF again. With several workers, or after a restart, the PDF is parsed again for almost every batch.
- **The document is missing during re-ingestion (§ 4.3, KI-12).** `delete-old` removes the old version before the new one is stored. Until the last batch finishes, searches find part of the document or nothing. If a batch fails for good, the document stays partly indexed.

## Decision
- **Stored chunks.** `load-and-chunk` writes the chunks and their pages once per document to `CHUNKS_DIR/<doc_id>.json` (`backend/chunk_store.py`), written atomically. Each batch reads its slice from this file and no longer hashes the PDF. The file records the chunking settings. A file made with other settings is ignored and written again, and so is a missing file, as long as the PDF still has the same hash. An ingestion of a file that was already parsed reuses its chunks. The directory stands in for object storage (`chunks/<doc_id>.json` in § 6.2), behind three functions that can be moved to S3 or GCS without changing the steps.
- **Parallel batches.** The `embed-and-upsert-N` steps run together through `ctx.group.parallel`. The function's concurrency (`INGEST_PARALLEL_STEPS` = 4, no key) counts steps across all ingestions, so it bounds both the parallelism and the load on the embeddings API. New ingestions are throttled to `INGEST_THROTTLE_PER_MINUTE` (20) per minute, and questions to `QUERY_CONCURRENCY` (10) at a time (KI-8).
- **Store then switch.** Each ingestion has an ID, `ingest_id` (the Inngest run ID), and a start time, `ingested_at` (from `load-and-chunk`, the same for every step). Its points are stored with `ingest_id`, `ingested_at` and `active: false`. Their point ID is `uuid5(f"{doc_id}:{i}:{ingest_id}")`, so the new version sits next to the old one, and a retried step overwrites only its own points. Searches, scoped searches and the library skip points with `active: false`. Points without the field (stored before 0.4.0, or by the evaluation) count as visible. The `delete-old` step is gone. A final step, `activate`, sends one Qdrant batch request that sets `active: true` on the run's points and deletes the versions they replace: the same `doc_id`, plus, with `replace`, the same `source`. It deletes only active points of runs that started earlier.
- **The newest ingestion wins.** Ingestions of the same document or name are no longer queued one at a time: a per-name concurrency key would also count each run's own batches, so they couldn't run in parallel. Instead, `activate` first checks whether a run that started later is already active. If one is, this run is *superseded*: its points are deleted and the run returns `superseded: true` with `ingested: 0`. The check runs again after the switch, to catch two activations at the same moment. Whatever order the runs finish in, the one started last is kept.
- **Clean-up.** An `on_failure` handler deletes the inactive points of a failed run. A daily cron function, `RAG: Clean up ingestions` (`CLEANUP_CRON`, 03:00 UTC), deletes the inactive points of every ingestion that started more than `STALE_INGEST_HOURS` (24) ago, which covers cancelled or lost runs.
- **One `QdrantStorage` per process** (§ 5.1, `main.storage()`). Every step used to create a client and check the collection and its indexes, which cost two or three extra requests. Payload indexes are added for `ingest_id` (keyword), `active` (bool) and `ingested_at` (float).

## Consequences
- A re-ingested document stays searchable, whole, until its new version replaces it in one request (KI-12 solved). A failed ingestion leaves the previous version as it was.
- A large PDF takes about as long as its slowest batch plus the queueing under the concurrency limit, instead of the sum of its batches.
- The batches don't depend on the process that parsed the PDF, and a re-ingestion of the same file skips parsing.
- For a moment between the set and the delete inside `activate`, a search may see both versions. That is better than seeing neither.
- During an ingestion, Qdrant holds both versions, so storage briefly doubles for that document.
- `chunks/` grows with every distinct document. It is never cleaned automatically, because it serves later re-ingestions and re-indexes. It is removed with the document once deletion exists (KI-7).
- Point IDs now depend on the run, so re-ingesting the same file replaces its points with new IDs instead of overwriting them in place. The 0.2.0 formula (`point_id(doc_id, i)`) is still used by the evaluation suite, and is still pinned by its test.
- After a re-index that changes the collection's schema, the backend must be restarted, because the storage object and its `hybrid` flag are created once.
- In the UI, a superseded upload shows "a newer upload of this document was kept instead".

## Alternatives considered
- **Keep `delete-old` and serialize by name:** simple, but the document is missing during re-ingestion, and the per-name concurrency key serializes the batches of one run too.
- **A new collection per ingestion, switched with an alias:** atomic, but it works for the whole collection, not for one document.
- **Keep the 0.2.0 point IDs and overwrite in place:** no duplicate storage, but a failed run would leave a mix of old and new chunks, and a version with fewer chunks would leave stale ones until the end.
- **Run activations through a separate function with concurrency 1:** it serializes them strictly, but it needs `step.invoke` and one more function. The "newest wins" check gives the same result with a single Qdrant batch request and two counts.
- **Parse cache in Redis:** one more service to run. A file per document needs no service locally, and maps directly to object storage in the cloud.
