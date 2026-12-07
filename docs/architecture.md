# Architecture and Tooling

This document describes how the RAG (Retrieval-Augmented Generation) application is structured and what each installed package does. It follows the design from the reference video ([transcription](transcription.md)).

> **Status:** the project is scaffolded (`uv init` + dependencies). The source under `src/rag_application/` is still a stub; the modules described below are the target design.

---

## 1. What the application does

A PDF question-answering app:

1. **Ingest:** the user uploads a PDF. It is read, split into chunks, embedded with OpenAI and stored in a Qdrant vector database.
2. **Query:** the user asks a question. The question is embedded, the most similar chunks are retrieved from Qdrant, and an OpenAI chat model answers using only those chunks as context. The answer is returned with its sources.

Both workflows run as **Inngest functions**, which adds retries, step-level logging and tracing, throttling, rate limiting and concurrency control on top of a normal FastAPI app. How Inngest works is explained in [inngest.md](inngest.md).

---

## 2. High-level architecture

```
┌──────────────────┐   send event    ┌──────────────────────┐   HTTP (/api/inngest)   ┌──────────────────────────┐
│  Streamlit UI    │ ──────────────▶ │  Inngest Dev Server  │ ──────────────────────▶ │  FastAPI app (uvicorn)    │
│ streamlit_app.py │ ◀────────────── │  localhost:8288      │ ◀────────────────────── │  main.py                  │
└──────────────────┘  poll run result└──────────────────────┘     step results        │  ├─ rag/ingest_pdf         │
                                                                                      │  └─ rag/query_pdf_ai       │
                                                                                      └──────┬──────────────┬─────┘
                                                                                             │              │
                                                                          data_loader.py     │              │ vector_db.py
                                                                     (LlamaIndex + OpenAI)   ▼              ▼
                                                                                      ┌────────────┐  ┌──────────────┐
                                                                                      │ OpenAI API │  │ Qdrant :6333 │
                                                                                      │ embeddings │  │ (Docker)     │
                                                                                      │ + chat LLM │  │ collection:  │
                                                                                      └────────────┘  │ "docs"       │
                                                                                                      └──────────────┘
```

The front end never calls the API directly. It **sends events** to the Inngest server, which calls the matching function on the FastAPI app through the `/api/inngest` endpoint. Results are read back by polling the Inngest REST API (`GET /v1/events/{event_id}/runs`).

---

## 3. Components (planned modules)

| File | Role |
|---|---|
| `.env` | Secrets: `OPENAI_API_KEY` (never commit it). |
| `main.py` | FastAPI app, Inngest client, Pydantic models, and the two Inngest functions; served with `inngest.fast_api.serve(app, client, [functions])`. |
| `vector_db.py` | `QdrantStorage` class: creates the collection if missing (`size=3072`, `Distance.COSINE`), `upsert(ids, vectors, payloads)`, `search(query_vector, top_k=5)` → `{contexts, sources}`. |
| `data_loader.py` | `load_and_chunk_pdf(path)` with `PDFReader` + `SentenceSplitter(chunk_size=1000, chunk_overlap=200)`; `embed_texts(texts)` with OpenAI `text-embedding-3-large` (3072 dims). |
| `custom_types.py` (or inside `main.py`) | Pydantic models: `RAGChunkAndSrc`, `RAGUpsertResult`, `RAGSearchResult`, `RAGQueryResult`. |
| `streamlit_app.py` | UI: upload a PDF → send `rag/ingest_pdf`; ask a question → send `rag/query_pdf_ai`, then poll for the run output. |
| `qdrant_storage/` | Docker volume holding the Qdrant data (add it to `.gitignore`). |

### 3.1 Ingest flow — event `rag/ingest_pdf`

Event data: `{ "pdf_path": "...", "source_id": "..." }` (`source_id` defaults to `pdf_path`).

| Step | What it does |
|---|---|
| `load-and-chunk` | `PDFReader().load_data(file=path)` → texts → `SentenceSplitter.split_text` → `RAGChunkAndSrc(chunks, source_id)` |
| `embed-and-upsert` | `embed_texts(chunks)` → one deterministic `uuid5(source_id:i)` per chunk → payload `{source, text}` → `QdrantStorage.upsert` → `RAGUpsertResult(ingested=n)` |

### 3.2 Query flow — event `rag/query_pdf_ai`

Event data: `{ "question": "...", "top_k": 5 }`.

| Step | What it does |
|---|---|
| `embed-and-search` | Embed the question → `QdrantStorage.search(vector, top_k)` → `RAGSearchResult(contexts, sources)` |
| `llm-answer` | Build the prompt ("Use the following context to answer…") and call the chat model (`gpt-4o-mini`, `max_tokens=1024`, `temperature=0.2`, system prompt: answer only from the provided context) |
| return | `{ answer, sources, num_contexts }` |

### 3.3 Production controls (Inngest flow control)

Added on `create_function`, for example:

- `throttle=inngest.Throttle(count=2, period=datetime.timedelta(minutes=1))`
- `rate_limit=inngest.RateLimit(limit=1, period=datetime.timedelta(hours=4), key="event.data.source_id")` — at most one ingest of the same PDF every 4 hours.
- Also available: concurrency, priority, debounce, singleton.

In production, set `is_production=True` and configure an event key and signing key (see the Inngest deployment docs).

---

## 4. Installed packages

Direct dependencies from `pyproject.toml`. Versions are those installed in `.venv` (Python 3.12.16). All imports used by the app were checked and work.

| Package | Installed | Role in this project |
|---|---|---|
| **fastapi** | 0.165.2 | Web framework for the backend API. Hosts the `/api/inngest` endpoint that the Inngest server calls to run our functions. Normal REST endpoints can live next to it. |
| **uvicorn** | 0.56.0 | ASGI server that runs FastAPI: `uv run uvicorn rag_application.main:app --reload`. Its logger (`uvicorn`) is passed to the Inngest client. |
| **inngest** | 0.5.20 | Orchestration and observability. Python SDK: `inngest.Inngest` client (`app_id="rag_app"`, `is_production=False`, `serializer=inngest.PydanticSerializer()`), `@client.create_function(fn_id=..., trigger=inngest.TriggerEvent(event=...))`, `ctx.step.run(...)` for retryable, traced steps, `ctx.step.ai.infer(...)` with `inngest.experimental.ai.openai.Adapter` for traced LLM calls, `client.send(inngest.Event(...))` from the UI. Gives retries, logs, run history, throttling and rate limiting. |
| **llama-index-core** | 0.14.26 | LlamaIndex core. Here it is used only for `SentenceSplitter` (`llama_index.core.node_parser`), which turns long text into overlapping chunks before embedding. |
| **llama-index-readers-file** | 0.8.0 | File readers for LlamaIndex. `PDFReader` (`llama_index.readers.file`) extracts text from PDFs (backed by `pypdf`). |
| **openai** | 3.65.0 | OpenAI SDK. `client.embeddings.create(model="text-embedding-3-large", input=[...])` for vectors, and the chat model (`gpt-4o-mini`) for the final answer. Reads `OPENAI_API_KEY` from the environment automatically. |
| **qdrant-client** | 1.20.0 | Client for the Qdrant vector database. `QdrantClient(url="http://localhost:6333", timeout=30)`, `collection_exists`, `create_collection(VectorParams(size=3072, distance=Distance.COSINE))`, `upsert(PointStruct(...))`, similarity search with `query_points` (see section 5). |
| **python-dotenv** | 1.2.4 | `load_dotenv()` loads `OPENAI_API_KEY` (and optional `INNGEST_API_BASE`) from `.env`. |
| **streamlit** | 1.68.0 | Pure-Python web UI: PDF upload, question box, `top_k` selector, answer and sources display. Run with `uv run streamlit run streamlit_app.py`. |

Notable transitive packages: **pydantic** 2.14.4 (typed step inputs/outputs, via FastAPI and Inngest), **pypdf** 6.21.4 (PDF parsing under `PDFReader`), **httpx** 0.29.0 (HTTP client used by the OpenAI SDK and for polling Inngest).

### 4.1 External tools (not Python packages)

| Tool | Why | How |
|---|---|---|
| **uv** | Project and dependency manager (`uv init`, `uv add`, `uv run`). | `uv sync` |
| **Docker** (Docker Desktop) | Runs Qdrant locally. | `docker run -d --name qdrantRagDb -p 6333:6333 -v "./qdrant_storage:/qdrant/storage" qdrant/qdrant` |
| **Node.js / npx** | Runs the Inngest dev server and dashboard on `http://localhost:8288`. | `npx inngest-cli@latest dev -u http://127.0.0.1:8000/api/inngest --no-discovery` |
| **OpenAI account** | API key with billing enabled (`platform.openai.com/api-keys`). | Put it in `.env` |

---

## 6. Running locally (four processes)

```bash
uv sync                                   # 1. install dependencies
echo "OPENAI_API_KEY=sk-..." > .env       #    configure secrets
docker run -d --name qdrantRagDb -p 6333:6333 \
  -v "./qdrant_storage:/qdrant/storage" qdrant/qdrant      # 2. vector DB
uv run uvicorn rag_application.main:app --reload   # 3. API on :8000
npx inngest-cli@latest dev -u http://127.0.0.1:8000/api/inngest --no-discovery   # 4. Inngest on :8288
uv run streamlit run streamlit_app.py     # 5. UI
```

Functions can also be invoked by hand from the Inngest dashboard (`Functions → Invoke`) without the UI.
