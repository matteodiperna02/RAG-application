# RAG-application
A standard RAG (Retrieval-Augmented Generation) application, built to understand how RAG works and how it can be useful in business cases.

You upload PDFs, then ask questions about them. Answers come from an OpenAI model that may only use passages retrieved from your documents, and each answer lists its sources.

> **Status:** project scaffolded and dependencies installed. Application code is not written yet.
> ⚠️ The current Python 3.9 environment cannot run the app: `llama-index-core` fails on import and `inngest` is missing features. Switch to Python 3.12 first (`uv python pin 3.12 && uv sync`). See [docs/architecture.md § 5](docs/architecture.md#5-known-issues-python-39-environment-is-not-usable).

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
uv python pin 3.12 && uv sync
echo "OPENAI_API_KEY=sk-..." > .env

# Qdrant vector DB on :6333
docker run -d --name qdrantRagDb -p 6333:6333 -v "./qdrant_storage:/qdrant/storage" qdrant/qdrant

# each in its own terminal
uv run uvicorn main:app                                                         # API on :8000
npx inngest-cli@latest dev -u http://127.0.0.1:8000/api/inngest --no-discovery  # Inngest dashboard on :8288
uv run streamlit run streamlit_app.py                                           # UI
```

## Documentation
- [docs/architecture.md](docs/architecture.md): architecture, data flows, installed packages and known issues
- [docs/transcription.md](docs/transcription.md): transcript of the reference video

## Consulted Sources
- Video: https://www.youtube.com/watch?v=AUQJ9eeP-Ls ("How to Build a Production-Ready RAG AI Agent in Python", Tech With Tim)
