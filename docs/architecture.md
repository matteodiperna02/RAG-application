# Architecture

| | |
|---|---|
| **System** | RAG-application, version 0.1.0 |
| **Scope** | Local, single-user prototype for question answering over PDFs |
| **Related** | [interfaces.md](interfaces.md) · [configuration.md](configuration.md) · [ADRs](adr/README.md) |

---

## 1. Purpose and scope

The system lets a user upload PDFs and ask questions about them in natural language. Answers must be **grounded**: produced only from passages retrieved from the uploaded documents, with sources and quoted evidence the user can check.

**In scope:** PDF ingestion with page tracking, semantic retrieval, grounded answers with evidence, a web UI, observability of every workflow.

**Out of scope (for now):** authentication and multi-tenancy, OCR of scanned PDFs, conversational memory across questions, deployment to production. See [known-issues.md](known-issues.md).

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
| F7 | Show the exact sentences used as evidence, highlighted in the PDF. | Structured output + `ui/evidence.py` |

### 2.2 Quality attributes

| Attribute | How the architecture addresses it |
|---|---|
| **Reliability** | Each workflow step is an Inngest step: failures are retried per step, and completed steps are not re-run. |
| **Observability** | Each run is traced in the Inngest dashboard: event, step inputs and outputs, the LLM request and response, timings, errors. |
| **Trustworthiness** | The model is instructed to use only the provided passages and must return verbatim quotes, which the UI locates in the PDF. Quotes that can't be found are reported. |
| **Idempotency** | Point IDs are derived from `source_id` and chunk index, so re-ingestion overwrites. |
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
│ Streamlit UI  :8501  │ ──────────────▶ │ Inngest dev server   │ ────────────────────▶ │ FastAPI app (uvicorn) :8000  │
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
| FastAPI app | FastAPI + uvicorn | 8000 | Hosts the two Inngest functions at `/api/inngest`. No other endpoints. |
| Qdrant | Docker `qdrant/qdrant` | 6333 | Vector storage and cosine similarity search. |

**Communication rule:** the UI never calls the FastAPI app. All work goes through Inngest events, and results are read from the Inngest REST API (`GET /v1/events/{event_id}/runs`). See [ADR-0006](adr/0006-ui-talks-to-backend-through-inngest.md).

**Shared filesystem:** the UI saves uploads to `uploads/` and sends the **absolute path** in the event. The backend opens that path, so both must run on the same machine (see [known-issues.md](known-issues.md)).

---

## 5. Components (code)

```
src/rag_application/
├── config.py               shared settings
├── backend/
│   ├── main.py             FastAPI app, Inngest client, the two functions
│   ├── answer.py           prompt, answer JSON schema, answer parsing
│   ├── data_loader.py      load_and_chunk_pdf(), embed_texts()
│   ├── vector_db.py        QdrantStorage, point_id()
│   └── custom_types.py     Pydantic models exchanged between steps
└── ui/
    ├── app.py              Streamlit page
    ├── rag_client.py       Inngest transport (send + poll)
    ├── evidence.py         locate and render quotes in a PDF
    └── sources.py          map a source to a file; choose what to highlight
```

| Module | Responsibility | Depends on |
|---|---|---|
| `config.py` | Single source of settings; loads `.env`. | `python-dotenv` |
| `backend/main.py` | Defines `inngest_client` (`app_id="rag_app"`, dev mode, Pydantic serializer), the functions `rag_ingest_pdf` and `rag_query_pdf_ai`, and `app = FastAPI()` served with `inngest.fast_api.serve`. | all backend modules, `inngest`, `fastapi` |
| `backend/answer.py` | `ANSWER_FORMAT` JSON schema, `SYSTEM_PROMPT`, `build_user_prompt(question, citations)`, `parse_answer(content) → (answer, evidence)`, `attach_quotes(citations, evidence)`. Pure functions. | `custom_types` |
| `backend/data_loader.py` | `load_and_chunk_pdf(path) → (chunks, pages)`: one `PDFReader` document per page, each split with `SentenceSplitter(1000, 200)`. `load_and_chunk_pdf_cached(path, file_hash)`: the same, parsed once per file version. `file_sha256(path)`. `embed_texts(texts)`: OpenAI embeddings, `EMBED_BATCH_SIZE` texts per request, through a client created on first use (`openai_client()`). | `llama-index`, `openai` |
| `backend/vector_db.py` | `QdrantStorage`: creates the collection if missing (3072 dims, cosine), `upsert(ids, vectors, payloads)`, `search(vector, top_k) → {contexts, sources, citations}`. `point_id(source_id, i)`: deterministic point ID. | `qdrant-client` |
| `backend/custom_types.py` | `RAGIngestPlan`, `RAGUpsertResult`, `RAGCitation`, `RAGSearchResult`, `RAGQueryResult`. | `pydantic` |
| `ui/app.py` | Backend health check, sidebar (upload, ingest, top-k, clear chat), chat history in `st.session_state`, sources list and evidence preview drawer. | `rag_client`, `evidence`, `sources`, `streamlit` |
| `ui/sources.py` | `find_source_file(source)`: the PDF on disk for a stored source. `evidence_snippets(citations)`: the quotes to highlight, or the passages if the file wasn't quoted. No Streamlit code. | `config` |
| `ui/rag_client.py` | `is_dev_server_up()`, `ingest_pdf(path, source_id)`, `ask(question, top_k)`; polls until the run completes, fails or times out. No Streamlit code. | `inngest`, `requests` |
| `ui/evidence.py` | `find_evidence(path, [(page, text)]) → Evidence`: fuzzy word-level matching of quotes against PyMuPDF words, returns the matched word boxes; `render_crop` / `render_page` draw them highlighted at any scale. No Streamlit code. | `pymupdf` |

Dependency rule: `backend` and `ui` never import each other ([ADR-0009](adr/0009-single-package-src-layout.md)).

---

## 6. Runtime flows

### 6.1 Ingest: event `rag/ingest_pdf`

```
User        UI (app.py)          rag_client       Inngest        backend: RAG: Ingest PDF             OpenAI   Qdrant
 │ choose PDFs, Ingest │              │               │                    │                             │        │
 │────────────────────▶│ save to uploads/<name>       │                    │                             │        │
 │                     │─ ingest_pdf ▶│── send event ▶│── invoke ─────────▶│ step load-and-chunk         │        │
 │                     │              │               │◀── RAGIngestPlan ──│  PDFReader → per page split │        │
 │                     │              │               │── invoke ─────────▶│ step embed-and-upsert-1     │        │
 │                     │              │               │                    │── embeddings(≤100 chunks) ─▶│        │
 │                     │              │               │                    │── upsert(≤100 points) ──────────────▶│
 │                     │              │               │   … one step per batch of 100 chunks …                 │        │
 │                     │              │◀─ poll runs ──│◀── {"ingested": n}─│                             │        │
 │◀── "name · n chunks"│◀──── n ──────│               │                    │                             │        │
```

| Step | Input | Output | Notes |
|---|---|---|---|
| `load-and-chunk` | `pdf_path`, `source_id` (defaults to `pdf_path`) | `RAGIngestPlan(source_id, file_hash, num_chunks, num_pages, batch_size)` | Pages without text are skipped. Returns counts only, not the chunk texts. |
| `embed-and-upsert-N` (N = 1, 2, …) | `RAGIngestPlan`, index of the batch's first chunk | `RAGUpsertResult(ingested=n)` | Checks the file hash, takes chunks `[start, start + batch_size)` from the cached parse, embeds them in one request and upserts them. Point ID = `uuid5(NAMESPACE_URL, f"{source_id}:{i}")`; payload `{source, page, text}`. |

The run output sums the batches. Large PDFs are handled in batches so that no request exceeds the OpenAI or Qdrant limits, and no step output exceeds Inngest's ([ADR-0010](adr/0010-batched-ingestion-steps.md)).

The UI uses the **file name** as `source_id`, so the same name always maps to the same points ([ADR-0004](adr/0004-deterministic-point-ids.md)).

### 6.2 Query: event `rag/query_pdf_ai`

```
User   UI          rag_client    Inngest          backend: RAG: Query PDF                    OpenAI          Qdrant
 │ question │           │            │                    │                                     │               │
 │─────────▶│── ask ───▶│─ send ────▶│── invoke ─────────▶│ step embed-and-search               │               │
 │          │           │            │                    │── embed(question) ─────────────────▶│               │
 │          │           │            │                    │── query_points(vector, top_k) ─────────────────────▶│
 │          │           │            │◀── RAGSearchResult─│                                     │               │
 │          │           │            │◀── step.ai.infer ──│ build numbered prompt               │               │
 │          │           │            │── chat completion (gpt-4o-mini, JSON schema) ───────────▶│               │
 │          │           │            │── result ─────────▶│ parse JSON, attach quotes           │               │
 │          │           │◀─ poll ────│◀── RAGQueryResult ─│                                     │               │
 │◀ answer + sources ───│            │                    │                                     │               │
 │ click a source → evidence.find_evidence(PDF, quotes) → highlighted crops (no backend call)   │               │
```

1. **`embed-and-search`:** the question is embedded with the same model used at ingest, and Qdrant returns the `top_k` nearest chunks as `RAGSearchResult`.
2. **Prompt:** the passages are numbered `[1] (source, page N)`; the model must answer only from them and return, for each sentence it relied on, the passage number and a verbatim quote.
3. **`llm-answer`:** `ctx.step.ai.infer` with the OpenAI adapter, `gpt-4o-mini`, `max_tokens=1024`, `temperature=0.2`, `response_format=ANSWER_FORMAT` (strict JSON schema) ([ADR-0007](adr/0007-structured-answer-with-evidence.md)). The Inngest server sends the request, so it appears in the trace with its prompt, response and token usage.
4. **Post-processing:** the JSON is parsed (if parsing fails, the raw text becomes the answer and evidence is empty), and each quote is attached to its passage's `RAGCitation.quotes`. Invalid passage numbers are ignored.
5. **Evidence rendering** happens only in the UI, when the user opens a source ([ADR-0008](adr/0008-evidence-highlighting-in-the-ui.md)).

---

## 7. Data model

### 7.1 Qdrant

| Property | Value |
|---|---|
| Collection | `docs` (configurable) |
| Vector | 3072 floats, `text-embedding-3-large` |
| Distance | Cosine |
| Point ID | `uuid5(NAMESPACE_URL, "<source_id>:<chunk index>")` |
| Payload | `{"source": str, "page": int, "text": str}` |

Points ingested before page numbers were added have no `page`; the code treats it as `None` everywhere.

### 7.2 Data on disk

| Path | Content | Written by | Git |
|---|---|---|---|
| `qdrant_storage/` | Qdrant collections | Qdrant container (volume) | ignored |
| `uploads/` | Uploaded PDFs, by file name | UI | ignored |
| `.env` | `OPENAI_API_KEY` and optional overrides | User | ignored |

Messages and the list of documents ingested in the session live in Streamlit's `session_state` and are lost when the browser tab is closed.

Full schemas: [interfaces.md](interfaces.md).

---

## 8. Cross-cutting concerns

| Concern | Current approach |
|---|---|
| **Configuration** | `config.py` with defaults and environment overrides; secrets in `.env` ([configuration.md](configuration.md)). |
| **Testing** | pytest: unit tests without network (sockets blocked), integration tests on a temporary Qdrant collection, a smoke test of `/api/inngest`, Inngest functions run with the SDK's mocked runner. ([development.md § 4](development.md#4-tests)). |
| **Error handling** | Exceptions inside a step make Inngest retry it. The UI shows failed or timed-out runs as errors with a link to the dashboard. Unparseable LLM output degrades to a plain answer. |
| **Logging** | Inngest SDK logs go to the uvicorn logger; run-level history is in the Inngest dashboard. |
| **Security** | Local only, dev mode, no authentication, no Inngest signing key. The OpenAI key stays in `.env`. Not ready to be exposed on a network. |
| **Performance** | One embeddings request per PDF, one per question; Qdrant search is a single request. Evidence rendering is cached per file, modification time and set of quotes (`st.cache_data`). |
| **Flow control** | Supported by Inngest (throttle, rate limit, concurrency) but **not configured yet** ([known-issues.md](known-issues.md)). |

---

## 9. Deployment

Development only: four processes on one machine, started as described in the [README](../README.md#7-running-the-application). A production deployment would need `is_production=True` with `INNGEST_EVENT_KEY` and `INNGEST_SIGNING_KEY`, a hosted Qdrant, shared object storage for PDFs instead of a local path, and authentication in front of the UI.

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
| [0011](adr/0011-testing-strategy.md) | Automated tests: pytest, three levels, no network by default |
