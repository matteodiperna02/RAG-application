# RAG-application
A standard RAG (Retrieval-Augmented Generation) application, built to understand how RAG works and how it can be useful in business cases.

You upload PDFs, then ask questions about them. Answers come from an OpenAI model that may only use passages retrieved from your documents, and each answer lists its sources.

> **Status:** project scaffolded and dependencies installed. Application code is not written yet.
> Runs on **Python 3.12** (3.9 was dropped: key packages don't work on it, see [docs/architecture.md § 5](docs/architecture.md#5-notes-and-known-differences-from-the-video)).

## How it works
1. **Ingest:** PDF → text (LlamaIndex `PDFReader`) → chunks of 1000 characters with 200 overlap (`SentenceSplitter`) → OpenAI embeddings (`text-embedding-3-large`, 3072 dims) → stored in Qdrant.
2. **Query:** question → embedding → top-k most similar chunks from Qdrant → `gpt-4o-mini` answers using only that context → answer + sources.

Both workflows are Inngest functions served by a FastAPI app. Inngest adds retries, step-level tracing, throttling and rate limiting. A Streamlit UI sends events to Inngest.

Full details: [docs/architecture.md](docs/architecture.md).

## Tech stack
| Package | Purpose |
|---|---|
| `fastapi` | Backend API; exposes `/api/inngest` for the Inngest server |
| `uvicorn` | ASGI server that runs the FastAPI app |
| `inngest` | Orchestration: event-triggered functions, retries, observability, throttling/rate limiting |
| `llama-index-core` | Text chunking (`SentenceSplitter`) |
| `llama-index-readers-file` | PDF loading (`PDFReader`) |
| `openai` | Embeddings and chat completions |
| `qdrant-client` | Client for the Qdrant vector database |
| `python-dotenv` | Loads `OPENAI_API_KEY` from `.env` |
| `streamlit` | Python web UI for uploading PDFs and asking questions |

External tools: [uv](https://docs.astral.sh/uv/), Docker (to run Qdrant), Node.js/npx (to run the Inngest dev server), and an OpenAI API key.

## Quick start
```bash
uv sync
echo "OPENAI_API_KEY=sk-..." > .env

# Qdrant vector DB on :6333
docker run -d --name qdrantRagDb -p 6333:6333 -v "./qdrant_storage:/qdrant/storage" qdrant/qdrant

# each in its own terminal
uv run uvicorn rag_application.main:app --reload                                # API on :8000
npx inngest-cli@latest dev -u http://127.0.0.1:8000/api/inngest --no-discovery  # Inngest dashboard on :8288
uv run streamlit run streamlit_app.py                                           # UI
```

## Running the dev servers (current state)
At this stage only the FastAPI app and the Inngest dev server are needed. Run each in its own terminal from the project root.

**Terminal 1: FastAPI app (port 8000)**
```bash
uv run uvicorn rag_application.main:app --reload
```
- `rag_application.main:app` is the `app` object in [src/rag_application/main.py](src/rag_application/main.py). `uv sync` installs the package from `src/`, so the module path starts at `rag_application`, not `src`.
- `--reload` restarts the server whenever a file changes.
- Check: `curl http://127.0.0.1:8000/api/inngest` should return JSON with `"function_count": 1`.

**Terminal 2: Inngest dev server (dashboard on port 8288)**
```bash
npx inngest-cli@latest dev -u http://127.0.0.1:8000/api/inngest --no-discovery
```
- `-u` is the URL of your app's Inngest endpoint. It **must end in `/api/inngest`**. If you pass only `http://127.0.0.1:8000`, the dashboard opens but the app shows `url_not_found` and no functions.
- `--no-discovery` stops the dev server from scanning other ports for apps, so it only uses the URL above.
- Open http://localhost:8288 → **Apps** should list `rag_app` as synced, and **Functions** should list `RAG: Ingest PDF`.

**Test it:** in the dashboard, open the function → **Invoke** (or send an event named `rag/ingest_pdf` from the **Events** tab). The run should appear in **Runs** with output `{"hello": "world"}`.

## Documentation
- [docs/architecture.md](docs/architecture.md): architecture, data flows, installed packages and known issues
- [docs/inngest.md](docs/inngest.md): what Inngest is, how `main.py` uses it, how to run and test it, troubleshooting
- [docs/transcription.md](docs/transcription.md): transcript of the reference video

## Consulted Sources
- Video: https://www.youtube.com/watch?v=AUQJ9eeP-Ls ("How to Build a Production-Ready RAG AI Agent in Python", Tech With Tim)
