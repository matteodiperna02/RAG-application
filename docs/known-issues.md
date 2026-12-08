# Known issues and roadmap

Status as of version 0.1.0 (2026-12-08).

---

## 1. Known issues

| ID | Area | Issue | Impact | Workaround |
|---|---|---|---|---|
| KI-1 | Ingest | Re-ingesting a file that now has **fewer** chunks leaves the old extra chunks in Qdrant (IDs `source:i` for the higher `i` are not deleted). | Outdated passages can still be retrieved. | Delete the `docs` collection and re-ingest. |
| KI-2 | Ingest | All chunks of a PDF are embedded in **one** OpenAI request. | Very large PDFs can exceed the request limits and fail at `embed-and-upsert`. | Split the PDF. |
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

Ordered by priority.

1. **Robust ingestion:** batch embeddings (KI-2); delete a source's points before upserting (KI-1); use a content hash or a unique upload path as `source_id` (KI-4).
2. **Flow control:** throttle and rate limit on `rag/ingest_pdf`, concurrency on `rag/query_pdf_ai` (KI-8).
3. **Tests:** pytest unit tests for `evidence.py`, the answer post-processing and `QdrantStorage` (against a temporary collection); a smoke test of `/api/inngest` (KI-10).
4. **Document management:** list and delete stored documents from the UI (KI-7).
5. **Conversation:** pass recent messages to the query function (KI-6).
6. **Production readiness:** `is_production=True` with keys, hosted Qdrant, object storage for PDFs (KI-5), authentication (KI-9), container images for backend and UI.
7. **OCR** for scanned PDFs (KI-3).

---

## 3. Resolved

| Version | Issue | Resolution |
|---|---|---|
| 0.1.0 | `rag-application` console script crashed (`'module' object is not callable`). | Removed: the app is started with uvicorn and Streamlit. |
| 0.1.0 | `qdrant_client.search` removed in qdrant-client 1.20. | `query_points(...).points`. |
| 0.1.0 | Docs claimed chunks of 1000 *characters*. | Corrected: `SentenceSplitter` counts tokens. |
