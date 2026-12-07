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

# Qdrant vector DB on :6333 (first time; afterwards: docker start qdrantRagDb)
mkdir -p qdrant_storage
docker run -d --name qdrantRagDb -p 6333:6333 -v "./qdrant_storage:/qdrant/storage" qdrant/qdrant

# each in its own terminal
uv run uvicorn rag_application.main:app --reload                                # API on :8000
npx inngest-cli@latest dev -u http://127.0.0.1:8000/api/inngest --no-discovery  # Inngest dashboard on :8288
uv run streamlit run streamlit_app.py                                           # UI
```

## Running the dev servers (current state)
At this stage you need the Qdrant container, the FastAPI app and the Inngest dev server. Run each command from the project root.

**Qdrant vector database (port 6333, Docker)**

We don't build our own image: we use the official `qdrant/qdrant` image from Docker Hub and create one container from it, named `qdrantRagDb`. Full explanation in [docs/technologies/docker.md](docs/technologies/docker.md).

*0. Prerequisites (once)*
```bash
# Docker Desktop must be open and the engine running
docker --version     # if "command not found": open a new terminal, or run: source ~/.zprofile
docker info          # if "Cannot connect to the Docker daemon": Docker Desktop is not running
```

*1. Download the image (once)*
```bash
docker pull qdrant/qdrant          # download the latest official Qdrant image
docker images qdrant/qdrant        # check it is there
```
Optional: `docker run` also downloads the image automatically if it's missing.

*2. Create and start the container (once)*
```bash
mkdir -p qdrant_storage            # folder in the project root where Qdrant saves its data
docker run -d --name qdrantRagDb -p 6333:6333 -v "./qdrant_storage:/qdrant/storage" qdrant/qdrant
```
- `-d` runs the container in the background; `--name qdrantRagDb` is its name in Docker Desktop.
- `-p 6333:6333` exposes Qdrant's HTTP port, so the code reaches it at `http://localhost:6333`.
- `-v "./qdrant_storage:/qdrant/storage"` saves the database in the project's `qdrant_storage/` folder, so data survives container restarts and deletions.
- `qdrant/qdrant` is the image the container is created from.

*3. Check that it runs*
```bash
docker ps                          # qdrantRagDb  Up ...  0.0.0.0:6333->6333/tcp
curl http://localhost:6333         # JSON with "title":"qdrant - vector search engine"
```
Qdrant dashboard: http://localhost:6333/dashboard

*4. Everyday use (after the container exists)*
```bash
docker start qdrantRagDb           # start it (e.g. after a reboot)
docker stop qdrantRagDb            # stop it
docker restart qdrantRagDb         # stop + start
docker logs -f qdrantRagDb         # follow its logs (Ctrl+C to exit)
docker ps -a                       # list all containers, including stopped ones
```
Don't run `docker run` again: it fails with `Conflict. The container name "/qdrantRagDb" is already in use`. Use `docker start` instead.

*5. Recreate the container (wrong ports/volume, or to update Qdrant)*
```bash
docker rm -f qdrantRagDb           # delete the container (data in ./qdrant_storage is kept)
docker pull qdrant/qdrant          # optional: get the newest image
docker run -d --name qdrantRagDb -p 6333:6333 -v "./qdrant_storage:/qdrant/storage" qdrant/qdrant
```

*6. Clean up*
```bash
docker inspect qdrantRagDb --format '{{json .Mounts}}'   # see which folder/volume the container uses
docker volume ls                   # list Docker-managed volumes
docker volume rm qdrant_storage    # delete a named volume created by mistake (not the project folder)
docker rmi qdrant/qdrant           # delete the image (remove the container first)
rm -rf qdrant_storage/*            # wipe all Qdrant data (irreversible)
```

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
- [docs/technologies/inngest.md](docs/technologies/inngest.md): what Inngest is, how `main.py` uses it, how to run and test it, troubleshooting
- [docs/technologies/docker.md](docs/technologies/docker.md): what Docker is, how to create the Qdrant container from Docker Desktop or the terminal
- [docs/technologies/qdrant.md](docs/technologies/qdrant.md): what Qdrant is, the `QdrantStorage` class, how to test it
- [docs/transcription.md](docs/transcription.md): transcript of the reference video

## Consulted Sources
- Video: https://www.youtube.com/watch?v=AUQJ9eeP-Ls ("How to Build a Production-Ready RAG AI Agent in Python", Tech With Tim)
