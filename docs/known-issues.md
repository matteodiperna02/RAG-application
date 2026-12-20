# Known issues and roadmap

Status as of version 0.5.0 (2026-12-20).

---

## 1. Known issues

| ID | Area | Issue | Impact | Workaround |
|---|---|---|---|---|
| KI-3 | Ingest | No OCR: pages without a text layer are skipped. | Scanned PDFs are ingested with 0 chunks. | Run OCR before uploading. |
| KI-5 | Architecture | The event carries a local file path, so the backend must share the UI's filesystem. | Can't run UI and backend on different machines. | — |
| KI-6 | Query | Questions are answered one by one, without chat history. | Follow-ups like "and the second one?" lack context. | Ask self-contained questions. |
| KI-7 | UI | Stored documents can be listed, opened and selected in the sidebar's library, but not deleted from the UI. | Removing a document needs the Qdrant dashboard. | Qdrant dashboard → filter by `doc_id` or `source` → delete. |
| KI-9 | Security | Dev mode only: no authentication, no Inngest signing key. | Must not be exposed on a network. | Run locally. |
| KI-13 | Ingest | Points ingested by 0.1.0 have no `doc_id`. Re-uploading such a file with *Replace* off keeps the old and new copies. | Duplicated passages; the file appears twice under **Sources**. | Re-upload it with *Replace* on, or start clean. |
| KI-14 | Query | BM25 stemming and stop words are English ([ADR-0016](adr/0016-hybrid-search-bm25-rrf.md)). | In other languages, plurals and verb forms don't match each other in the keyword half of hybrid search; exact words, codes and the dense half work. | Set `BM25_LANGUAGE` (stemmer only) and re-index, for a corpus in one language. |
| KI-11 | Config | The UI sends events through the Inngest SDK default URL; `INNGEST_DEV_URL` affects only health check and polling. | Moving the dev server off port 8288 needs `INNGEST_BASE_URL` too. | Keep the default port. |

---

## 2. Roadmap

### 2.1 Version 0.2.0: stable base (released 2026-12-13)

Goal: a reliable core for every later feature of the product. All three items are required for the release, and all three are done.

| # | Item | Solves | Done when |
|---|---|---|---|
| 1 | ✅ **Automated tests** with pytest: unit tests for evidence matching, answer parsing, chunking, embeddings, point IDs, the UI client and both Inngest functions; integration tests for `QdrantStorage` on a temporary collection; a smoke test of `/api/inngest` ([ADR-0011](adr/0011-testing-strategy.md)). | KI-10 | **Done:** `uv run pytest` runs about 160 tests in about 2 s; unit tests run with sockets blocked ([development.md § 4](development.md#4-tests)). |
| 2 | ✅ **Batched embeddings** in `embed_texts`, one Inngest step per batch ([ADR-0010](adr/0010-batched-ingestion-steps.md)). | KI-2 | **Done:** a 600-page PDF ingests in 6 batches of 100 chunks. |
| 3 | ✅ **Reliable document identity:** a document's points are deleted before its new ones are stored; each document is identified by the SHA-256 of its bytes (`doc_id`), with the file name kept as display name ([ADR-0012](adr/0012-content-hash-document-identity.md)). | KI-1, KI-4 | **Done:** re-ingesting a shorter version leaves no stale chunks; with *Replace documents with the same name* off, two files with the same name coexist. |

### 2.2 Version 0.3.0: document library (released 2026-12-13)

Requests from a manual test of 0.2.0, where an unrelated PDF was listed as a source ([plan](plans/0.3.0-document-library.md)).

| # | Item | Done when |
|---|---|---|
| 1 | ✅ **Only quoted documents are sources:** documents retrieved but not quoted are no longer listed under an answer. | **Done:** an answer about `GraphTheory.pdf` lists only that file, with the quoted pages. |
| 2 | ✅ **Document library** in the sidebar: every stored document, with its chunk count; click to open it, uncheck to leave it out of questions; questions are filtered inside Qdrant ([ADR-0013](adr/0013-document-library-and-scoped-questions.md)). Part of KI-7. | **Done:** with one of two documents selected, every retrieved passage comes from it. |
| 3 | ✅ **Sidebar redesign and themes:** collapsible sections, fixed width, Light / Dark / System theme. | **Done:** both themes render the sidebar correctly. |
| 4 | ✅ **Fast page loads:** run results read through the dev server's GraphQL API ([ADR-0014](adr/0014-poll-runs-through-graphql.md)). | **Done:** the library loads in ~0.4 s instead of ~15 s. |

### 2.3 Version 0.4.0: measurable retrieval quality (released 2026-12-19)

The first items of the [optimization analysis](optimization-analysis.md) (§ 8, phases 0 and 1).

| # | Item | Done when |
|---|---|---|
| 1 | ✅ **Offline evaluation** with a 60-question golden set and the 0.3.0 baseline ([ADR-0015](adr/0015-offline-evaluation-suite.md)). | **Done:** every retrieval change is judged against `eval/baseline.json`. |
| 2 | ✅ **Hybrid search** (dense + BM25, RRF) and alias-based re-index ([ADR-0016](adr/0016-hybrid-search-bm25-rrf.md)). | **Done:** MRR 0.682 → 0.758, no regression. |
| 3 | ✅ **Flow control** (KI-8) and **store-then-switch, parallel ingestion** (KI-12) ([ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md)). | **Done:** a failed re-ingestion leaves the old version searchable. |
| 4 | ✅ **Similarity threshold, deduplication, int8 quantization** ([ADR-0018](adr/0018-quantization-threshold-dedup.md)). | **Done:** 60 % of unrelated passages dropped, 4× less vector RAM, no regression. |

### 2.4 Version 0.5.0: better ranking (released 2026-12-20)

The next items of the [optimization analysis](optimization-analysis.md) (§ 8, phase 1) and the license.

| # | Item | Done when |
|---|---|---|
| 1 | ✅ **AGPL-3.0 license** ([ADR-0019](adr/0019-agpl-license.md)), solves KI-15. | **Done:** `LICENSE` in the repository, source link in the UI, license test on every dependency. |
| 2 | ✅ **Golden set v2:** 128 questions on 8 documents ([development.md § 7.8](development.md#78-golden-set-v2-and-its-baseline-050)). | **Done:** new baseline, recall@5 0.978, correctness 0.965. |
| 3 | ✅ **Local cross-encoder reranker** ([ADR-0020](adr/0020-local-cross-encoder-reranking.md)). | **Done:** MRR 0.767 → 0.794, recall@1 0.570 → 0.622, no regression. |

### 2.5 Later versions

Ordered by priority.

1. **The RAG as a reusable API (0.6.0 → 1.0.0)**, planned in [plans/1.0.0-reusable-rag-api.md](plans/1.0.0-reusable-rag-api.md):
   - **0.6.0 core service:** one `RAGService` used by every adapter; metadata database; file store; questions answered without Inngest; server-side evidence; delete documents (KI-7); migration of 0.1.0 data (KI-13).
   - **0.7.0 public API (beta):** `/v1` REST API with workspaces and API keys (KI-9), uploads over HTTP instead of local paths (KI-5); the conversation's previous turns sent by the client (part of KI-6); Streamlit becomes an API client.
   - **0.8.0 deployment and clients:** one container image, `docker compose up`, production Inngest, S3 and PostgreSQL, Python client, generated TypeScript client.
   - **1.0.0 hardening:** security, observability, performance targets, per-workspace language (KI-14), backups, frozen `/v1` contract.
2. **OCR** for scanned PDFs (KI-3), after 1.0.0.

Ideas that aren't planned for a version yet are in [future-features.md](future-features.md). The technical analysis behind the later items (retrieval quality, cost, latency, cloud deployment) is in [optimization-analysis.md](optimization-analysis.md).

---

## 3. Resolved

| Version | Issue | Resolution |
|---|---|---|
| 0.5.0 | **KI-15:** `pymupdf` is AGPL-3.0, and the project had no license, so it couldn't be offered as a hosted service without buying PyMuPDF's commercial license. | The project is licensed under the AGPL-3.0, the UI links to its source, and a test keeps every dependency compatible ([ADR-0019](adr/0019-agpl-license.md)). |
| 0.4.0 | **KI-12:** with *Replace* on, a document was deleted before its new version was stored, so it was missing from search during re-ingestion, and stayed partly indexed if the run failed. | Store then switch: new points are stored inactive and `activate` switches them in and removes the old version in one Qdrant request; a failed run's points are discarded by its failure handler and by a daily clean-up ([ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md)). |
| 0.4.0 | **KI-8:** no flow control configured. | Ingestion: at most 4 batch steps at once across all runs, 20 new runs per minute; questions: at most 10 at once ([ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md)). |
| 0.2.0 | **KI-1:** re-ingesting a file with fewer chunks left the old extra chunks in Qdrant. | Step `delete-old` removes a document's earlier points before storing the new ones ([ADR-0012](adr/0012-content-hash-document-identity.md)). |
| 0.2.0 | **KI-4:** two different files with the same name overwrote each other, in `uploads/` and in Qdrant. | Identity = SHA-256 of the bytes (`doc_id`); point IDs from `doc_id`; uploads in `uploads/<doc_id>/`; a *Replace documents with the same name* option ([ADR-0012](adr/0012-content-hash-document-identity.md)). |
| 0.2.0 | **KI-10:** no automated tests; regressions were caught only by the manual test plan. | pytest suite: unit tests without network, integration tests on a temporary Qdrant collection, a smoke test of `/api/inngest`, Inngest functions through the mocked runner ([ADR-0011](adr/0011-testing-strategy.md)). |
| 0.2.0 | **KI-2:** all chunks of a PDF were embedded in one OpenAI request and upserted in one Qdrant request, so large PDFs could fail at `embed-and-upsert`. | Batches of `EMBED_BATCH_SIZE` (100) chunks, one Inngest step `embed-and-upsert-N` per batch; `load-and-chunk` returns counts only ([ADR-0010](adr/0010-batched-ingestion-steps.md)). |
| 0.1.0 | `rag-application` console script crashed (`'module' object is not callable`). | Removed: the app is started with uvicorn and Streamlit. |
| 0.1.0 | `qdrant_client.search` removed in qdrant-client 1.20. | `query_points(...).points`. |
| 0.1.0 | Docs claimed chunks of 1000 *characters*. | Corrected: `SentenceSplitter` counts tokens. |
