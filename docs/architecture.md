# Architecture

| | |
|---|---|
| **System** | RAG-application, version 0.5.0 |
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
| **Idempotency** | A document is identified by the SHA-256 of its bytes (`doc_id`); point IDs are derived from `doc_id`, chunk index and ingestion, so a retried step overwrites its own points. A new version is stored inactive and switched in one request, replacing the old one: re-ingestion never duplicates, never leaves stale chunks, and the document stays searchable meanwhile ([ADR-0012](adr/0012-content-hash-document-identity.md), [ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md)). |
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
| FastAPI app | FastAPI + uvicorn | 8010 | Hosts the Inngest functions at `/api/inngest` (ingest with its failure handler, query, list, daily clean-up). No other endpoints. |
| Qdrant | Docker `qdrant/qdrant` | 6333 | Vector storage; hybrid search (cosine similarity on embeddings + BM25 on words, fused with RRF). |

**Communication rule:** the UI never calls the FastAPI app. All work goes through Inngest events, and results are read from the dev server's GraphQL API, with the REST API (`GET /v1/events/{event_id}/runs`) as fallback. See [ADR-0006](adr/0006-ui-talks-to-backend-through-inngest.md) and [ADR-0014](adr/0014-poll-runs-through-graphql.md).

**Shared filesystem:** the UI saves uploads to `uploads/<doc_id>/<file name>` and sends the **absolute path** in the event. The backend opens that path, so both must run on the same machine (see [known-issues.md](known-issues.md)).

---

## 5. Components (code)

```
src/rag_application/
├── config.py               shared settings
├── backend/
│   ├── main.py             FastAPI app, Inngest client, the functions
│   ├── answer.py           prompt, answer JSON schema, answer parsing
│   ├── data_loader.py      load_and_chunk_pdf(), embed_texts()
│   ├── chunk_store.py      chunks/<doc_id>.json: parsed chunks, read by every batch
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
| `backend/data_loader.py` | `load_and_chunk_pdf(path) → (chunks, pages)`: one `PDFReader` document per page, each split with `SentenceSplitter(1000, 200)`. `file_sha256(path)`. `embed_texts(texts)`: OpenAI embeddings, `EMBED_BATCH_SIZE` texts per request, through a client created on first use (`openai_client()`). | `llama-index`, `openai` |
| `backend/chunk_store.py` | `save_chunks(doc_id, chunks, pages)` (atomic write), `load_chunks(doc_id) → (chunks, pages) \| None` (None when missing or made with other chunking settings), `delete_chunks(doc_id)`, in `CHUNKS_DIR` ([ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md)). | — |
| `backend/vector_db.py` | `QdrantStorage`: creates the collection if missing (dense vector `dense`, 3072 dims, cosine; sparse vector `bm25` with IDF) and the payload indexes (`doc_id`, `source`, `ingest_id`, `active`, `ingested_at`), `upsert(ids, vectors, payloads)` (adds the BM25 vector from the text), `count(filter)`, `delete(filter) → n`, `activate(doc_id, source, replace, ingest_id, ingested_at) → {deleted, superseded}`, `discard_ingest(ingest_id)`, `discard_stale_ingests(started_before)`, `list_documents() → [{doc_id, source, chunks}]`, `search(vector, top_k, filter, query_text, mode) → {contexts, sources, citations}` (hybrid by default; dense only on collections from before 0.4.0). `scope_filter(doc_ids, legacy_sources)`: the filter that limits a search to some documents. `point_id(doc_id, i, ingest_id)`: deterministic point ID. `stale_points_filter(doc_id, source, replace)`: the points a new version replaces. `visible(filter)`: the filter without inactive points. Searches and the library never see points of an ingestion in progress. | `qdrant-client` |
| `backend/rerank.py` | `enabled()`, `check_model(model)` (refuses unknown and non-commercial models), `cross_encoder()` (loads the fastembed model once), `scores(question, texts) → 0–1`, `rerank(question, citations, top_k, threshold) → citations`; CLI that downloads the model ([ADR-0020](adr/0020-local-cross-encoder-reranking.md)). | `fastembed` |
| `backend/sparse.py` | `tokenize(text)`, `encode_document(text)`, `encode_query(text)`: BM25 sparse vectors computed locally. Pure functions. | `snowballstemmer` |
| `backend/reindex.py` | CLI and `reindex(client, name)`: copies a collection into `<name>_vN` with the current schema, reusing stored dense vectors, then points the alias `<name>` at it. | `qdrant-client` |
| `backend/custom_types.py` | `RAGDocument`, `RAGDocumentList`, `RAGIngestPlan`, `RAGUpsertResult`, `RAGActivateResult`, `RAGCleanupResult`, `RAGIngestResult`, `RAGCitation`, `RAGSearchResult`, `RAGQueryResult`. | `pydantic` |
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
 │                     │              │               │                    │  sha256, split, chunks/<doc_id>.json │
 │                     │              │               │◀── RAGIngestPlan ──│                             │        │
 │                     │              │               │══ invoke, parallel ▶│ steps embed-and-upsert-1…N  │        │
 │                     │              │               │                    │── embeddings(≤100 chunks) ─▶│        │
 │                     │              │               │                    │── upsert(≤100 points, active=false) ▶│
 │                     │              │               │── invoke ─────────▶│ step activate               │        │
 │                     │              │               │                    │── set active + delete old (1 request)▶│
 │                     │              │◀─ poll runs ──│◀ RAGIngestResult ──│                             │        │
 │◀── "name · n chunks"│◀─ output ────│               │                    │                             │        │
```

| Step | Input | Output | Notes |
|---|---|---|---|
| `load-and-chunk` | `pdf_path`, `source_name` (defaults to the file name), `replace` (default `true`) | `RAGIngestPlan(doc_id, source_name, replace, num_chunks, num_pages, batch_size, ingest_id, ingested_at)` | `doc_id` = SHA-256 of the file. Pages without text are skipped. Writes the chunks to `chunks/<doc_id>.json`, or reuses that file if the same file was parsed before with the same settings. Returns counts only, not the chunk texts. `ingest_id` = the run ID. |
| `embed-and-upsert-N` (N = 1, 2, …), in parallel | `RAGIngestPlan`, index of the batch's first chunk | `RAGUpsertResult(ingested=n)` | Reads chunks `[start, start + batch_size)` from the chunk store, embeds them in one request and upserts them **inactive**. Point ID = `uuid5(NAMESPACE_URL, f"{doc_id}:{i}:{ingest_id}")`; payload `{doc_id, source, chunk_index, page, text, ingest_id, ingested_at, active: false}`. At most `INGEST_PARALLEL_STEPS` (4) batches run at once, across all ingestions. |
| `activate` | `RAGIngestPlan` | `RAGActivateResult(deleted, superseded)` | One Qdrant batch request: `active = true` on this run's points, and delete the active points of the same `doc_id` (with `replace`, also of the same `source`, including 0.1.0 points) from ingestions started earlier. If a later ingestion is already active, this one is dropped instead (`superseded`). Runs even when the PDF has no text. |

The run output (`RAGIngestResult`) has `doc_id`, `source_name`, `ingested` (the sum of the batches, 0 when superseded), `deleted` and `superseded`. Large PDFs are handled in batches so that no request exceeds the OpenAI or Qdrant limits, and no step output exceeds Inngest's ([ADR-0010](adr/0010-batched-ingestion-steps.md)). The batches run in parallel and read their chunks from the chunk store, not from the process that parsed the PDF ([ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md)).

**Document identity** ([ADR-0012](adr/0012-content-hash-document-identity.md)): a document is its bytes, not its name. With **Replace documents with the same name** on (the default), a new file named like a stored one replaces it; off, both are kept and listed apart under **Sources**.

**Store then switch** ([ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md)): the old version stays searchable, whole, until `activate` replaces it; a re-ingested shorter version leaves no stale chunks. If the run fails, its failure handler removes its inactive points and the old version is untouched; a daily function, `RAG: Clean up ingestions`, removes inactive points older than 24 h left by cancelled runs. Two ingestions of the same document or name may overlap: the one started last is kept.

### 6.2 Query: event `rag/query_pdf_ai`

```
User   UI          rag_client    Inngest          backend: RAG: Query PDF                    OpenAI          Qdrant
 │ question │           │            │                    │                                     │               │
 │─────────▶│── ask ───▶│─ send ────▶│── invoke ─────────▶│ step embed-and-search               │               │
 │          │           │            │                    │── embed(question) ─────────────────▶│               │
 │          │           │            │                    │── query_points(dense + BM25, RRF) ─────────────────▶│
 │          │           │            │◀── RAGSearchResult─│                                     │               │
 │          │           │            │── invoke ─────────▶│ step rerank (local cross-encoder, CPU)               │
 │          │           │            │◀── RAGSearchResult─│ best top_k of the candidates        │               │
 │          │           │            │◀── step.ai.infer ──│ build numbered prompt               │               │
 │          │           │            │── chat completion (gpt-4o-mini, JSON schema) ───────────▶│               │
 │          │           │            │── result ─────────▶│ parse JSON, attach quotes           │               │
 │          │           │◀─ poll ────│◀── RAGQueryResult ─│                                     │               │
 │◀ answer + sources ───│            │                    │                                     │               │
 │ click a source → evidence.find_evidence(PDF, quotes) → highlighted crops (no backend call)   │               │
```

1. **`embed-and-search`:** the question is embedded with the same model used at ingest and turned into a BM25 vector; Qdrant takes the 50 best chunks by each (dense: int8 vectors, rescored with the originals), fuses the two rankings with Reciprocal Rank Fusion and returns `2 × top_k` candidates ([ADR-0016](adr/0016-hybrid-search-bm25-rrf.md); `RAG_SEARCH_MODE` selects `dense` or `sparse` instead). The backend drops candidates with a cosine similarity to the question below 0.20 and duplicates of a better-ranked passage, and keeps up to `top_k` as `RAGSearchResult` ([ADR-0018](adr/0018-quantization-threshold-dedup.md)); with reranking on (the default) it keeps up to `RAG_RERANK_CANDIDATES` (10) instead. If the event has `doc_ids` or `legacy_sources` (the documents checked in the library), the search runs only on those documents' points [ADR-0013](adr/0013-document-library-and-scoped-questions.md).
2. **`rerank`** (when `RAG_RERANK_MODEL` isn't `none`): a local cross-encoder, `bge-reranker-v2-m3` (int8, fastembed, CPU), scores each candidate together with the question and keeps the best `top_k`, each with its `rerank_score` (0–1); an optional `RAG_RERANK_THRESHOLD` drops weak ones. The model is loaded once per process, in the background at startup ([ADR-0020](adr/0020-local-cross-encoder-reranking.md)).
3. **Prompt:** the passages are numbered `[1] (source, page N)`; the model must answer only from them and return, for each sentence it relied on, the passage number and a verbatim quote.
4. **`llm-answer`:** `ctx.step.ai.infer` with the OpenAI adapter, `gpt-4o-mini`, `max_tokens=1024`, `temperature=0.2`, `response_format=ANSWER_FORMAT` (strict JSON schema) ([ADR-0007](adr/0007-structured-answer-with-evidence.md)). The Inngest server sends the request, so it appears in the trace with its prompt, response and token usage.
5. **Post-processing:** the JSON is parsed (if parsing fails, the raw text becomes the answer and evidence is empty), and each quote is attached to its passage's `RAGCitation.quotes`. Invalid passage numbers are ignored.
6. **Evidence rendering** happens only in the UI, when the user opens a source ([ADR-0008](adr/0008-evidence-highlighting-in-the-ui.md)). The UI lists as sources only the documents the model quoted.

### 6.3 Library: event `rag/list_documents`

The UI sends it on first load, after each ingestion and on **↻**. One step, `list-documents`, scrolls the collection (payload `doc_id` and `source` only, 1000 points per request) and returns `{"documents": [{doc_id, source, chunks}]}`, sorted by name. The UI keeps the list in `session_state`; each document has a checkbox (searched or not) and opens in the preview drawer [ADR-0013](adr/0013-document-library-and-scoped-questions.md).

---

## 7. Data model

### 7.1 Qdrant

| Property | Value |
|---|---|
| Collection | `docs` (configurable): an alias of `docs_v2`, `docs_v3`, … once re-indexed ([ADR-0016](adr/0016-hybrid-search-bm25-rrf.md)); a plain collection on a new install |
| Vectors | `dense`: 3072 floats, `text-embedding-3-large`, cosine. `bm25`: sparse, BM25 term weights (`backend/sparse.py`), IDF applied by Qdrant |
| Point ID | `uuid5(NAMESPACE_URL, "<doc_id>:<chunk index>:<ingest_id>")`, `doc_id` = SHA-256 of the PDF, `ingest_id` = the ingest run ID. Points stored before 0.4.0, and by the evaluation, use `"<doc_id>:<chunk index>"` |
| Payload | `{"doc_id": str, "source": str, "chunk_index": int, "page": int, "text": str, "ingest_id": str, "ingested_at": float, "active": bool}` |
| Payload indexes | `doc_id`, `source`, `ingest_id` (keyword), `active` (bool), `ingested_at` (float) |

A **document** is a `doc_id` plus its display name (`source`). Points with `active: false` belong to an ingestion in progress (or failed) and are invisible to searches and to the library; points without `active` (before 0.4.0) are visible. Points ingested before page numbers were added have no `page`, and points ingested by 0.1.0 have no `doc_id` or `chunk_index` (their ID came from the file name); the code treats missing fields as `None` everywhere.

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
| **Performance** | One embeddings request per batch of 100 chunks, batches in parallel; one per question; one Qdrant client per backend process; Qdrant search is a single request. Evidence rendering is cached per file, modification time and set of quotes (`st.cache_data`). |
| **Flow control** | Ingestion: at most `INGEST_PARALLEL_STEPS` (4) batch steps at once across all runs, new runs throttled to 20 per minute; questions: at most 10 at once ([ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md)). |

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
| [0017](adr/0017-parallel-store-then-switch-ingestion.md) | Ingestion: stored chunks, parallel batches, store then switch |
| [0018](adr/0018-quantization-threshold-dedup.md) | Dense vectors quantized to int8; passages filtered by similarity and deduplicated |
| [0019](adr/0019-agpl-license.md) | The project is licensed under the AGPL-3.0 |
| [0020](adr/0020-local-cross-encoder-reranking.md) | Reranking with a local cross-encoder |
