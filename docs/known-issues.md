# Known issues and roadmap

Status as of version 0.1.0 (2026-12-08).

---

## 1. Known issues

| ID | Area | Issue | Impact | Workaround |
|---|---|---|---|---|
| KI-1 | Ingest | Re-ingesting a file that now has **fewer** chunks leaves the old extra chunks in Qdrant (IDs `source:i` for the higher `i` are not deleted). | Outdated passages can still be retrieved. | Delete the `docs` collection and re-ingest. |
| KI-3 | Ingest | No OCR: pages without a text layer are skipped. | Scanned PDFs are ingested with 0 chunks. | Run OCR before uploading. |
| KI-4 | Ingest | `source_id` is the file name, so two different files with the same name overwrite each other, both in `uploads/` and in Qdrant. | Silent replacement. | Use distinct file names. |
| KI-5 | Architecture | The event carries a local file path, so the backend must share the UI's filesystem. | Can't run UI and backend on different machines. | — |
| KI-6 | Query | Questions are answered one by one, without chat history. | Follow-ups like "and the second one?" lack context. | Ask self-contained questions. |
| KI-7 | UI | The sidebar lists only files ingested in the current session; there is no list or delete of stored documents. | No document management from the UI. | Use the Qdrant dashboard. |
| KI-8 | Operations | No throttling, rate limiting or concurrency limits configured, although Inngest supports them. | Many uploads at once can hit OpenAI rate limits (retried by Inngest). | [development.md § 6.2](development.md#62-add-flow-control) |
| KI-9 | Security | Dev mode only: no authentication, no Inngest signing key. | Must not be exposed on a network. | Run locally. |
| KI-10 | Quality | No automated tests. | Regressions are caught only by the manual test plan. | [development.md § 5](development.md#5-manual-test-plan) |
| KI-11 | Config | The UI sends events through the Inngest SDK default URL; `INNGEST_DEV_URL` affects only health check and polling. | Moving the dev server off port 8288 needs `INNGEST_BASE_URL` too. | Keep the default port. |

---

## 2. Roadmap

### 2.1 Version 0.2.0: stable base

Goal: a reliable starting point for building more complete RAG projects on top of this repository. All three items are required for the release; item 2 is done.

| # | Item | Solves | Done when |
|---|---|---|---|
| 1 | **Automated tests** with pytest: unit tests for `ui/evidence.py`, the answer post-processing in `backend/main.py` and `load_and_chunk_pdf`; integration tests for `QdrantStorage` on a temporary collection; a smoke test of `/api/inngest`. | KI-10 | `uv run pytest` passes; unit tests need no network. |
| 2 | ✅ **Batched embeddings** in `embed_texts`, one Inngest step per batch ([ADR-0010](adr/0010-batched-ingestion-steps.md)). | KI-2 | **Done:** a 600-page PDF ingests in 6 batches of 100 chunks. |
| 3 | **Reliable document identity:** delete a document's points before upserting; use a unique `source_id` (for example a content hash) with the file name kept as a display name. | KI-1, KI-4 | Re-ingesting a shorter version leaves no stale chunks; two files with the same name coexist. |

### 2.2 Later versions

Ordered by priority.

1. **Flow control:** throttle and rate limit on `rag/ingest_pdf`, concurrency on `rag/query_pdf_ai` (KI-8).
2. **Document management:** list and delete stored documents from the UI (KI-7).
3. **Conversation:** pass recent messages to the query function (KI-6).
4. **Production readiness:** `is_production=True` with keys, hosted Qdrant, object storage for PDFs (KI-5), authentication (KI-9), container images for backend and UI.
5. **OCR** for scanned PDFs (KI-3).

Ideas that aren't planned for a version yet are in [future-features.md](future-features.md).

---

## 3. Resolved

| Version | Issue | Resolution |
|---|---|---|
| Unreleased | **KI-2:** all chunks of a PDF were embedded in one OpenAI request and upserted in one Qdrant request, so large PDFs could fail at `embed-and-upsert`. | Batches of `EMBED_BATCH_SIZE` (100) chunks, one Inngest step `embed-and-upsert-N` per batch; `load-and-chunk` returns counts only ([ADR-0010](adr/0010-batched-ingestion-steps.md)). |
| 0.1.0 | `rag-application` console script crashed (`'module' object is not callable`). | Removed: the app is started with uvicorn and Streamlit. |
| 0.1.0 | `qdrant_client.search` removed in qdrant-client 1.20. | `query_points(...).points`. |
| 0.1.0 | Docs claimed chunks of 1000 *characters*. | Corrected: `SentenceSplitter` counts tokens. |
