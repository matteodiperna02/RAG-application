# Architecture

| | |
|---|---|
| **System** | RAG-application, version 0.3.0 |
| **Scope** | Single-tenant core of a SaaS for question answering over PDFs; development deployment on one host |
| **Related** | [interfaces.md](interfaces.md) · [configuration.md](configuration.md) · [ADRs](adr/README.md) |

---

## 1. Purpose and scope

The system lets a user upload PDFs and ask questions about them in natural language. Answers must be **grounded**: produced only from passages retrieved from the uploaded documents, with sources and quoted evidence the user can check.

**In scope:** PDF ingestion with page tracking, semantic retrieval, grounded answers with evidence, a web UI, observability of every workflow.

**Out of scope for this release:** authentication and multi-tenancy, OCR of scanned PDFs, conversational memory across questions, the hosted production deployment. See [known-issues.md](known-issues.md) and, for the target cloud architecture, [optimization-analysis.md](optimization-analysis.md).

---

## 2. Requirements

### 2.1 Functional

| ID | Requirement | Implemented in |
|---|---|---|
| F1 | Upload one or more PDFs from the browser and index them. | `ui/app.py` → `rag/ingest_pdf` |
| F2 | Store, for each chunk, its text, source file and page number. | `backend/main.py` (`_upsert_batch`) |
| F3 | Re-ingesting the same file must not create duplicates. | Deterministic `uuid5` point IDs |
| F4 | Answer a question using only the top-k retrieved passages, with k chosen by the user. | `rag/query_pdf_ai` |
| F5 | Say so when the passages don't contain the answer. | Prompt in `backend/answer.py` |
| F6 | List the sources of each answer, with pages. | `RAGQueryResult.sources`, `citations` |
| F7 | Show the exact sentences used as evidence, highlighted in the PDF; only documents the model quoted are shown as sources. | Structured output + `ui/evidence.py`, `ui/sources.quoted_groups` |
| F8 | List every stored document and open it. | `rag/list_documents` + sidebar **Library** |
| F9 | Ask a question about selected documents only. | `doc_ids` / `legacy_sources` on `rag/query_pdf_ai` → Qdrant filter |

### 2.2 Quality attributes

| Attribute | How the architecture addresses it |
|---|---|
| **Reliability** | Each workflow step is an Inngest step: failures are retried per step, and completed steps are not re-run. |
| **Observability** | Each run is traced in the Inngest dashboard: event, step inputs and outputs, the LLM request and response, timings, errors. |
| **Trustworthiness** | The model is instructed to use only the provided passages and must return verbatim quotes, which the UI locates in the PDF. Quotes that can't be found are reported. |
| **Idempotency** | A document is identified by the SHA-256 of its bytes (`doc_id`); point IDs are derived from `doc_id` and chunk index, and a document's earlier points are deleted before new ones are stored, so re-ingestion never duplicates or leaves stale chunks ([ADR-0012](adr/0012-content-hash-document-identity.md)). |
| **Modifiability** | Backend and UI are separate subpackages that share only `config.py` and the event contracts. Qdrant access is wrapped in one class. |
| **Cost control** | Small chat model (`gpt-4o-mini`), bounded `max_tokens`, top-k chosen by the user. |
| **Testability** | Pure logic (prompt and answer parsing, chunking, evidence matching, point IDs) lives in modules without Streamlit or Inngest code, covered by `uv run pytest` without network; `QdrantStorage` has integration tests on a temporary collection ([development.md § 4](development.md#4-tests), [ADR-0011](adr/0011-testing-strategy.md)). |

---

## 3. System context

```
                    ┌──────────────┐
                    │     User     │  browser
                    └──────┬───────┘
                           │ upload PDFs, ask questions, inspect evidence
                           ▼
              ┌──────────────────────────┐
              │      RAG-application     │  (runs on one machine)
              └──────┬────────────┬──────┘
         embeddings, │            │ npx inngest-cli (dev server, local)
         chat model  ▼            ▼
              ┌────────────┐  ┌──────────────────────┐
              │ OpenAI API │  │ Docker: qdrant/qdrant │
              └────────────┘  └──────────────────────┘
```

OpenAI is the only remote dependency. Everything else runs locally.

---

## 4. Containers (runtime processes)

```
┌──────────────────────┐ (1) send event  ┌──────────────────────┐ (2) POST /api/inngest ┌──────────────────────────────┐
│ Streamlit UI  :8501  │ ──────────────▶ │ Inngest dev server   │ ────────────────────▶ │ FastAPI app (uvicorn) :8010  │
│ rag_application.ui   │                 │ :8288                │ ◀──────────────────── │ rag_application.backend      │
│                      │ ◀────────────── │ queue, scheduler,    │   (3) step results    │  ├─ RAG: Ingest PDF          │
│                      │ (4) GET runs    │ state, dashboard     │                       │  └─ RAG: Query PDF           │
└──────────┬───────────┘                 └──────────┬───────────┘                       └──────┬──────────────┬────────┘
           │ reads PDFs                             │ step.ai.infer                            │ embeddings   │ upsert / search
           ▼                                        ▼                                          ▼              ▼
     uploads/ (disk) ◀──── backend reads pdf_path   OpenAI chat API                       OpenAI API     Qdrant :6333 (Docker)
                                                    (gpt-4o-mini)                                        collection "docs"
                                                                                                         → ./qdrant_storage
```

| Process | Technology | Port | Responsibility |
|---|---|---|---|
| Streamlit UI | Streamlit 1.68 | 8501 | Upload, chat, source preview with highlighted evidence. Sends events and polls run results. |
| Inngest dev server | `inngest-cli` (Node) | 8288 | Receives events, invokes functions, stores step state, retries, runs the LLM call for `step.ai.infer`, dashboard. |
| FastAPI app | FastAPI + uvicorn | 8010 | Hosts the three Inngest functions at `/api/inngest`. No other endpoints. |
| Qdrant | Docker `qdrant/qdrant` | 6333 | Vector storage; hybrid search (cosine similarity on embeddings + BM25 on words, fused with RRF). |

**Communication rule:** the UI never calls the FastAPI app. All work goes through Inngest events, and results are read from the dev server's GraphQL API, with the REST API (`GET /v1/events/{event_id}/runs`) as fallback. See [ADR-0006](adr/0006-ui-talks-to-backend-through-inngest.md) and [ADR-0014](adr/0014-poll-runs-through-graphql.md).

**Shared filesystem:** the UI saves uploads to `uploads/<doc_id>/<file name>` and sends the **absolute path** in the event. The backend opens that path, so both must run on the same machine (see [known-issues.md](known-issues.md)).

---

## 5. Components (code)

```
src/rag_application/
├── config.py               shared settings
├── backend/
│   ├── main.py             FastAPI app, Inngest client, the three functions
│   ├── answer.py           prompt, answer JSON schema, answer parsing
│   ├── data_loader.py      load_and_chunk_pdf(), embed_texts()
│   ├── vector_db.py        QdrantStorage, point_id(), stale_points_filter()
│   └── custom_types.py     Pydantic models exchanged between steps
└── ui/
    ├── app.py              Streamlit page
    ├── rag_client.py       Inngest transport (send + poll)
    ├── evidence.py         locate and render quotes in a PDF
    ├── library.py          stored documents: keys, labels, which ones a question is about
    ├── sources.py          map a source to a file; group citations by document; choose what to highlight
    └── uploads.py          uploads/<doc_id>/<name>: save, find conflicts, remove replaced versions
evaluation/                 offline quality measurement, not part of the running app (development.md § 7)
├── dataset.py              corpus and golden set: load, validate, generate PDFs
├── metrics.py              recall@k, MRR, nDCG, percentiles
├── judge.py                LLM-as-judge rubric, schema and call
├── runner.py               ingest the corpus, ask each question through the product's pipeline
├── report.py               summary, comparison, regression check
└── __main__.py             CLI: run, compare, check, validate
```

| Module | Responsibility | Depends on |
|---|---|---|
| `config.py` | Single source of settings; loads `.env`. | `python-dotenv` |
| `backend/main.py` | Defines `inngest_client` (`app_id="rag_app"`, dev mode, Pydantic serializer), the functions `rag_ingest_pdf` and `rag_query_pdf_ai`, and `app = FastAPI()` served with `inngest.fast_api.serve`. | all backend modules, `inngest`, `fastapi` |
| `backend/answer.py` | `ANSWER_FORMAT` JSON schema, `SYSTEM_PROMPT`, `build_user_prompt(question, citations)`, `parse_answer(content) → (answer, evidence)`, `attach_quotes(citations, evidence)`. Pure functions. | `custom_types` |
| `backend/data_loader.py` | `load_and_chunk_pdf(path) → (chunks, pages)`: one `PDFReader` document per page, each split with `SentenceSplitter(1000, 200)`. `load_and_chunk_pdf_cached(path, doc_id)`: the same, parsed once per file version. `file_sha256(path)`. `embed_texts(texts)`: OpenAI embeddings, `EMBED_BATCH_SIZE` texts per request, through a client created on first use (`openai_client()`). | `llama-index`, `openai` |
| `backend/vector_db.py` | `QdrantStorage`: creates the collection if missing (dense vector `dense`, 3072 dims, cosine; sparse vector `bm25` with IDF) and the keyword payload indexes on `doc_id` and `source`, `upsert(ids, vectors, payloads)` (adds the BM25 vector from the text), `count(filter)`, `delete(filter) → n`, `list_documents() → [{doc_id, source, chunks}]`, `search(vector, top_k, filter, query_text, mode) → {contexts, sources, citations}` (hybrid by default; dense only on collections from before 0.4.0). `scope_filter(doc_ids, legacy_sources)`: the filter that limits a search to some documents. `point_id(doc_id, i)`: deterministic point ID. `stale_points_filter(doc_id, source, replace)`: the points to remove before storing a document. | `qdrant-client` |
| `backend/sparse.py` | `tokenize(text)`, `encode_document(text)`, `encode_query(text)`: BM25 sparse vectors computed locally. Pure functions. | `snowballstemmer` |
| `backend/reindex.py` | CLI and `reindex(client, name)`: copies a collection into `<name>_vN` with the current schema, reusing stored dense vectors, then points the alias `<name>` at it. | `qdrant-client` |
| `backend/custom_types.py` | `RAGDocument`, `RAGDocumentList`, `RAGIngestPlan`, `RAGDeleteResult`, `RAGUpsertResult`, `RAGIngestResult`, `RAGCitation`, `RAGSearchResult`, `RAGQueryResult`. | `pydantic` |
| `ui/app.py` | Backend health check, sidebar (upload, ingest, library with selection and preview, top-k, clear chat), chat history in `st.session_state`, sources list and evidence preview drawer. | `rag_client`, `evidence`, `sources`, `streamlit` |
| `ui/sources.py` | `find_source_file(source, doc_id)`: the PDF on disk for a stored source. `group_citations(citations, sources)`: one group per document, labelled with a short `doc_id` when two share a name. `evidence_snippets(citations)`: the quotes to highlight, or the passages if the file wasn't quoted. No Streamlit code. | `config` |
| `ui/library.py` | `doc_key(doc)`, `doc_label(doc, docs)`, `scope(docs, selected) → {doc_ids, legacy_sources}` (`{}` when all are selected). No Streamlit code. | `sources` |
| `ui/uploads.py` | `save_upload(data, name) → (doc_id, path)`, `same_name_conflicts(files)`, `remove_other_versions(name, keep_doc_id)`. No Streamlit code. | `config` |
| `ui/rag_client.py` | `is_dev_server_up()`, `ingest_pdf(path, source_name, replace)`, `ask(question, top_k, doc_ids, legacy_sources)`, `list_documents()`; polls until the run completes, fails or times out. No Streamlit code. | `inngest`, `requests` |
| `ui/evidence.py` | `find_evidence(path, [(page, text)]) → Evidence`: fuzzy word-level matching of quotes against PyMuPDF words, returns the matched word boxes; `render_crop` / `render_page` draw them highlighted at any scale. No Streamlit code. | `pymupdf` |

Dependency rule: `backend` and `ui` never import each other ([ADR-0009](adr/0009-single-package-src-layout.md)). `evaluation` may import both; nothing imports `evaluation` ([ADR-0015](adr/0015-offline-evaluation-suite.md)).

---

## 6. Runtime flows

### 6.1 Ingest: event `rag/ingest_pdf`

```
User        UI (app.py)          rag_client       Inngest        backend: RAG: Ingest PDF             OpenAI   Qdrant
 │ choose PDFs, Ingest │              │               │                    │                             │        │
 │────────────────────▶│ save to uploads/<doc_id>/<name>                   │                             │        │
 │                     │─ ingest_pdf ▶│── send event ▶│── invoke ─────────▶│ step load-and-chunk         │        │
 │                     │              │               │◀── RAGIngestPlan ──│  sha256, per page split     │        │
 │                     │              │               │── invoke ─────────▶│ step delete-old             │        │
 │                     │              │               │                    │── filtered delete ───────────────────▶│
 │                     │              │               │◀─ RAGDeleteResult ─│                             │        │
 │                     │              │               │── invoke ─────────▶│ step embed-and-upsert-1     │        │
 │                     │              │               │                    │── embeddings(≤100 chunks) ─▶│        │
 │                     │              │               │                    │── upsert(≤100 points) ──────────────▶│
 │                     │              │               │   … one step per batch of 100 chunks …                 │        │
 │                     │              │◀─ poll runs ──│◀ RAGIngestResult ──│                             │        │
 │◀── "name · n chunks"│◀─ output ────│               │                    │                             │        │
```

| Step | Input | Output | Notes |
|---|---|---|---|
| `load-and-chunk` | `pdf_path`, `source_name` (defaults to the file name), `replace` (default `true`) | `RAGIngestPlan(doc_id, source_name, replace, num_chunks, num_pages, batch_size)` | `doc_id` = SHA-256 of the file. Pages without text are skipped. Returns counts only, not the chunk texts. |
| `delete-old` | `RAGIngestPlan` | `RAGDeleteResult(deleted=n)` | One filtered delete: points with the same `doc_id`; with `replace`, also points with the same `source` (other versions, and 0.1.0 points without `doc_id`). Runs even when the PDF has no text. |
| `embed-and-upsert-N` (N = 1, 2, …) | `RAGIngestPlan`, index of the batch's first chunk | `RAGUpsertResult(ingested=n)` | Checks the file hash, takes chunks `[start, start + batch_size)` from the cached parse, embeds them in one request and upserts them. Point ID = `uuid5(NAMESPACE_URL, f"{doc_id}:{i}")`; payload `{doc_id, source, chunk_index, page, text}`. |

The run output (`RAGIngestResult`) has `doc_id`, `source_name`, `ingested` (the sum of the batches) and `deleted`. Large PDFs are handled in batches so that no request exceeds the OpenAI or Qdrant limits, and no step output exceeds Inngest's ([ADR-0010](adr/0010-batched-ingestion-steps.md)).

**Document identity** ([ADR-0012](adr/0012-content-hash-document-identity.md)): a document is its bytes, not its name. Re-ingesting the same file overwrites the same points; a shorter version leaves no stale chunks, because `delete-old` runs before any new point is stored. With **Replace documents with the same name** on (the default), a new file named like a stored one replaces it; off, both are kept and listed apart under **Sources**. Inngest runs at most one ingestion per name at a time, so two runs never delete each other's points.

### 6.2 Query: event `rag/query_pdf_ai`

```
User   UI          rag_client    Inngest          backend: RAG: Query PDF                    OpenAI          Qdrant
 │ question │           │            │                    │                                     │               │
 │─────────▶│── ask ───▶│─ send ────▶│── invoke ─────────▶│ step embed-and-search               │               │
 │          │           │            │                    │── embed(question) ─────────────────▶│               │
 │          │           │            │                    │── query_points(dense + BM25, RRF) ─────────────────▶│
 │          │           │            │◀── RAGSearchResult─│                                     │               │
 │          │           │            │◀── step.ai.infer ──│ build numbered prompt               │               │
 │          │           │            │── chat completion (gpt-4o-mini, JSON schema) ───────────▶│               │
 │          │           │            │── result ─────────▶│ parse JSON, attach quotes           │               │
 │          │           │◀─ poll ────│◀── RAGQueryResult ─│                                     │               │
 │◀ answer + sources ───│            │                    │                                     │               │
 │ click a source → evidence.find_evidence(PDF, quotes) → highlighted crops (no backend call)   │               │
```

1. **`embed-and-search`:** the question is embedded with the same model used at ingest and turned into a BM25 vector; Qdrant takes the 50 best chunks by each, fuses the two rankings with Reciprocal Rank Fusion and returns the `top_k` best as `RAGSearchResult` ([ADR-0016](adr/0016-hybrid-search-bm25-rrf.md); `RAG_SEARCH_MODE` selects `dense` or `sparse` instead). If the event has `doc_ids` or `legacy_sources` (the documents checked in the library), the search runs only on those documents' points [ADR-0013](adr/0013-document-library-and-scoped-questions.md).
2. **Prompt:** the passages are numbered `[1] (source, page N)`; the model must answer only from them and return, for each sentence it relied on, the passage number and a verbatim quote.
3. **`llm-answer`:** `ctx.step.ai.infer` with the OpenAI adapter, `gpt-4o-mini`, `max_tokens=1024`, `temperature=0.2`, `response_format=ANSWER_FORMAT` (strict JSON schema) ([ADR-0007](adr/0007-structured-answer-with-evidence.md)). The Inngest server sends the request, so it appears in the trace with its prompt, response and token usage.
4. **Post-processing:** the JSON is parsed (if parsing fails, the raw text becomes the answer and evidence is empty), and each quote is attached to its passage's `RAGCitation.quotes`. Invalid passage numbers are ignored.
5. **Evidence rendering** happens only in the UI, when the user opens a source ([ADR-0008](adr/0008-evidence-highlighting-in-the-ui.md)). The UI lists as sources only the documents the model quoted.

### 6.3 Library: event `rag/list_documents`

The UI sends it on first load, after each ingestion and on **↻**. One step, `list-documents`, scrolls the collection (payload `doc_id` and `source` only, 1000 points per request) and returns `{"documents": [{doc_id, source, chunks}]}`, sorted by name. The UI keeps the list in `session_state`; each document has a checkbox (searched or not) and opens in the preview drawer [ADR-0013](adr/0013-document-library-and-scoped-questions.md).

---

## 7. Data model

### 7.1 Qdrant

| Property | Value |
|---|---|
| Collection | `docs` (configurable): an alias of `docs_v2`, `docs_v3`, … once re-indexed ([ADR-0016](adr/0016-hybrid-search-bm25-rrf.md)); a plain collection on a new install |
| Vectors | `dense`: 3072 floats, `text-embedding-3-large`, cosine. `bm25`: sparse, BM25 term weights (`backend/sparse.py`), IDF applied by Qdrant |
| Point ID | `uuid5(NAMESPACE_URL, "<doc_id>:<chunk index>")`, `doc_id` = SHA-256 of the PDF |
| Payload | `{"doc_id": str, "source": str, "chunk_index": int, "page": int, "text": str}` |
| Payload indexes | `doc_id`, `source` (keyword) |

A **document** is a `doc_id` plus its display name (`source`). Points ingested before page numbers were added have no `page`, and points ingested by 0.1.0 have no `doc_id` or `chunk_index` (their ID came from the file name); the code treats missing fields as `None` everywhere.

### 7.2 Data on disk

| Path | Content | Written by | Git |
|---|---|---|---|
| `qdrant_storage/` | Qdrant collections | Qdrant container (volume) | ignored |
| `uploads/<doc_id>/<file name>` | Uploaded PDFs, one folder per content hash, so same-name files don't overwrite each other. 0.1.0 used `uploads/<file name>`, still read for old points. | UI | ignored |
| `.env` | `OPENAI_API_KEY` and optional overrides | User | ignored |

Messages and the list of documents ingested in the session live in Streamlit's `session_state` and are lost when the browser tab is closed.

Full schemas: [interfaces.md](interfaces.md).

---

## 8. Cross-cutting concerns

| Concern | Current approach |
|---|---|
| **Configuration** | `config.py` with defaults and environment overrides; secrets in `.env` ([configuration.md](configuration.md)). |
| **Testing** | pytest: unit tests without network (sockets blocked), integration tests on a temporary Qdrant collection, a smoke test of `/api/inngest`, Inngest functions run with the SDK's mocked runner. ([development.md § 4](development.md#4-tests)). |
| **Quality measurement** | Offline evaluation on a golden set: retrieval, answer, evidence and refusal metrics, compared with a committed baseline ([development.md § 7](development.md#7-evaluation), [ADR-0015](adr/0015-offline-evaluation-suite.md)). |
| **Error handling** | Exceptions inside a step make Inngest retry it. The UI shows failed or timed-out runs as errors with a link to the dashboard. Unparseable LLM output degrades to a plain answer. |
| **Logging** | Inngest SDK logs go to the uvicorn logger; run-level history is in the Inngest dashboard. |
| **Security** | Local only, dev mode, no authentication, no Inngest signing key. The OpenAI key stays in `.env`. Not ready to be exposed on a network. |
| **Performance** | One embeddings request per PDF, one per question; Qdrant search is a single request. Evidence rendering is cached per file, modification time and set of quotes (`st.cache_data`). |
| **Flow control** | Supported by Inngest (throttle, rate limit, concurrency) but **not configured yet** ([known-issues.md](known-issues.md)). |

---

## 9. Deployment

Development only: four processes on one machine, started as described in the [README](../README.md#7-running-the-application). A production deployment would need `is_production=True` with `INNGEST_EVENT_KEY` and `INNGEST_SIGNING_KEY`, a hosted Qdrant, shared object storage for PDFs instead of a local path, and authentication in front of the UI. The target architecture is described in [optimization-analysis.md](optimization-analysis.md).

---

## 10. Design decisions

Recorded in [adr/](adr/README.md):

| ADR | Decision |
|---|---|
| [0001](adr/0001-inngest-for-orchestration.md) | Inngest orchestrates the workflows |
| [0002](adr/0002-qdrant-as-vector-store.md) | Qdrant in Docker as the vector store |
| [0003](adr/0003-openai-models.md) | OpenAI `text-embedding-3-large` and `gpt-4o-mini` |
| [0004](adr/0004-deterministic-point-ids.md) | Deterministic point IDs for idempotent ingestion |
| [0005](adr/0005-page-aware-chunking.md) | Chunk page by page and store the page number |
| [0006](adr/0006-ui-talks-to-backend-through-inngest.md) | The UI talks to the backend only through Inngest |
| [0007](adr/0007-structured-answer-with-evidence.md) | Structured JSON answer with verbatim evidence |
| [0008](adr/0008-evidence-highlighting-in-the-ui.md) | Locate and highlight evidence in the UI with PyMuPDF |
| [0009](adr/0009-single-package-src-layout.md) | One `src/` package with `backend` and `ui` subpackages |
| [0010](adr/0010-batched-ingestion-steps.md) | Ingest in batches, one Inngest step per batch |
| [0011](adr/0011-testing-strategy.md) | Automated tests: pytest, three levels, no network by default |
| [0012](adr/0012-content-hash-document-identity.md) | A document is identified by the hash of its bytes |
| [0013](adr/0013-document-library-and-scoped-questions.md) | Document library through Inngest, questions scoped by a Qdrant filter |
| [0014](adr/0014-poll-runs-through-graphql.md) | Poll run results through the dev server's GraphQL API |
| [0015](adr/0015-offline-evaluation-suite.md) | Offline evaluation on a golden set, with page-level relevance and an LLM judge |
| [0016](adr/0016-hybrid-search-bm25-rrf.md) | Hybrid search: dense + BM25 in one collection, fused with RRF, behind an alias |
