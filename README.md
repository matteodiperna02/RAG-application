# RAG-application

A document question-answering service for teams, built on Retrieval-Augmented Generation (RAG). It turns a library of PDFs (contracts, policies, manuals, reports, research papers) into a knowledge base that answers questions in natural language, with every claim traceable to a sentence on a page.

Users upload PDFs and ask questions about them in a chat. An OpenAI model answers **using only passages retrieved from your documents**. Each answer lists its sources, and each source PDF opens with the sentences the model quoted highlighted on the page.

**Deployment model.** The product is designed as a SaaS. This release is the single-tenant core, running in development mode on one host; the path to a hosted, multi-tenant service (authentication, object storage, managed vector database, production orchestration) is described in [docs/optimization-analysis.md](docs/optimization-analysis.md) and in the [roadmap](docs/known-issues.md#2-roadmap).

| Version | Status | Next version |
|---|---|---|
| **`0.5.0`** (2026-12-20) | Better ranking: a local cross-encoder reranker reorders the passages found by search, a harder 128-question golden set measures it, and the project is open source under the AGPL-3.0. Single host, development mode | `0.6.0` (in development): one core service behind every interface, the first step toward using the RAG as an API from other software, see [§ 12.1](#121-next-version-060-unreleased-core-service) and the [plans](docs/plans/1.0.0-reusable-rag-api.md) |

---

## Contents

1. [Features](#1-features)
2. [How it works](#2-how-it-works)
3. [Tech stack](#3-tech-stack)
4. [Project structure](#4-project-structure)
5. [Prerequisites](#5-prerequisites)
6. [Installation (one time)](#6-installation-one-time)
7. [Running the application](#7-running-the-application)
8. [Using the application](#8-using-the-application)
9. [Verifying each component](#9-verifying-each-component)
10. [Stopping and cleaning up](#10-stopping-and-cleaning-up)
11. [Demo](#11-demo)
12. [Version and roadmap](#12-version-and-roadmap)
13. [Documentation](#13-documentation)
14. [License](#14-license)

---

## 1. Features

| Feature | Details |
|---|---|
| **PDF ingestion** | Upload one or more PDFs (up to 50 MB each, hundreds of pages) from the browser. Each one is split into chunks, embedded and stored in a vector database in batches of 100, with the page number of every chunk. |
| **Hybrid search** | Each question is matched both by meaning (embeddings) and by its exact words (BM25), and the two rankings are fused, so contract numbers, error codes and names are found even when the wording differs ([ADR-0016](docs/adr/0016-hybrid-search-bm25-rrf.md)). |
| **Reranking** | A local model (`bge-reranker-v2-m3`, no external service, no per-call cost) rereads the 10 best passages together with the question and puts the most relevant first: the right page comes first more often, especially for codes and exact facts ([ADR-0020](docs/adr/0020-local-cross-encoder-reranking.md)). Downloaded once (about 0.6 GB); `RAG_RERANK_MODEL=none` turns it off. |
| **Grounded answers** | Questions are answered by `gpt-4o-mini` using only the top-k most relevant passages (k is adjustable from 1 to 20). If the passages don't contain the answer, the model says so. |
| **Sources and evidence** | Each answer lists the files the model quoted, with pages. Clicking a source opens the PDF with the quoted sentences highlighted and zoomed in. Files that were retrieved but not quoted aren't listed. |
| **Document library** | The sidebar lists every stored document, from all sessions. Click one to read it; uncheck documents to leave them out of your questions. |
| **Document identity** | A document is identified by the hash of its bytes, not its name. Re-uploading the same file never duplicates it, and a new version leaves no stale chunks behind. With **Replace documents with the same name** on, a new file replaces the stored one with that name; off, both are kept and listed apart. |
| **Observability** | Every ingestion and every question is a traced Inngest run: inputs, step outputs, LLM call, timings, errors and automatic retries are visible in a dashboard. |
| **Automated tests** | `uv run pytest` runs about 390 tests in about half a minute: unit tests without network, integration tests on a temporary Qdrant collection, and a smoke test of the backend. |
| **Quality evaluation** | `uv run python -m rag_application.evaluation run` measures retrieval (recall, MRR, nDCG), answers (faithfulness, relevance, correctness, judged by an LLM), evidence and refusals on a 128-question golden set over eight fictitious documents, and compares them with a committed baseline ([docs/development.md § 7](docs/development.md#7-evaluation)). |

---

## 2. How it works

```
 INGEST   PDF ──▶ text per page ──▶ chunks (≤1000 tokens, 200 overlap) ──▶ OpenAI embeddings ──▶ Qdrant
          (PDFReader)               (SentenceSplitter)                     (text-embedding-3-large, 3072 dims)
                                                                           + BM25 word weights (local)

 QUERY    question ──▶ embedding ──▶ 10 candidate chunks ──▶ reranker ──▶ top-k ──▶ gpt-4o-mini (JSON: answer + quotes) ──▶ answer + sources
                                     (Qdrant: cosine + BM25,   (bge-reranker-v2-m3,                                          + highlighted evidence
                                      fused with RRF)           local, CPU)
```

The system runs as four local processes:

```
┌───────────────────┐ 1. send event ┌───────────────────┐ 2. run function ┌────────────────────┐
│ Streamlit UI      │ ────────────▶ │ Inngest dev server│ ──────────────▶ │ FastAPI app        │
│ rag_application.ui│ ◀──────────── │ :8288 (dashboard) │ ◀────────────── │ :8010 /api/inngest │
│ :8501             │ 4. poll result└───────────────────┘ 3. step results└──────┬──────────┬──┘
└───────────────────┘                                                         │          │
                                                                       OpenAI API   Qdrant :6333
                                                                                    (Docker)
```

The UI never calls the API directly: it sends **events** (`rag/ingest_pdf`, `rag/query_pdf_ai`, `rag/list_documents`) to Inngest, which runs the matching function in the FastAPI app, and then reads the run's output back. Full details: [docs/architecture.md](docs/architecture.md).

---

## 3. Tech stack

| Package | Version | Purpose |
|---|---|---|
| `fastapi` | 0.165.2 | Backend app; exposes `/api/inngest` for the Inngest server |
| `uvicorn` | 0.56.0 | ASGI server that runs the FastAPI app |
| `inngest` | 0.5.20 | Orchestration: event-triggered functions, steps, retries, tracing, traced LLM calls |
| `llama-index-core` | 0.14.26 | Text chunking (`SentenceSplitter`) |
| `llama-index-readers-file` | 0.8.0 | PDF text extraction (`PDFReader`, based on `pypdf`) |
| `openai` | 3.65.0 | Embeddings (`text-embedding-3-large`) |
| `qdrant-client` | 1.20.0 | Client for the Qdrant vector database |
| `snowballstemmer` | 3.2.1 | Word stemming for the BM25 half of hybrid search |
| `fastembed` | 0.10.0 | Runs the local reranker model (ONNX, CPU) |
| `python-dotenv` | 1.2.4 | Loads `OPENAI_API_KEY` from `.env` |
| `streamlit[pdf]` | 1.68.0 | Web UI, including the embedded PDF viewer |
| `pymupdf` | 2.2 | Locates and highlights evidence inside the PDF in the UI |
| `requests` | 2.34.2 | UI polling of the Inngest REST API |

The chat model `gpt-4o-mini` is called through Inngest's `step.ai.infer` with the OpenAI adapter. Python 3.12 is pinned in `.python-version`.

**Development tools** (dependency group `dev`, installed by `uv sync`): `pytest`, `pytest-socket` (blocks the network in unit tests), `pytest-cov` (coverage), `httpx` (FastAPI's `TestClient`).

**External tools:** [uv](https://docs.astral.sh/uv/), [Docker Desktop](https://www.docker.com/products/docker-desktop/) (runs Qdrant), [Node.js](https://nodejs.org/) with `npx` (runs the Inngest dev server), and an [OpenAI API key](https://platform.openai.com/api-keys) with billing enabled.

---

## 4. Project structure

```
RAG-application/
├── src/rag_application/            # Python package, installed in editable mode by `uv sync`
│   ├── config.py                   #   Shared settings: models, chunking, Qdrant, Inngest, uploads
│   ├── backend/                    #   Server side, run by uvicorn
│   │   ├── main.py                 #     FastAPI app, Inngest client, the Inngest functions
│   │   ├── answer.py               #     Prompt, answer JSON schema, answer parsing
│   │   ├── data_loader.py          #     PDF → chunks with page numbers; OpenAI embeddings
│   │   ├── chunk_store.py          #     chunks/<doc_id>.json: parsed chunks read by every batch step
│   │   ├── vector_db.py            #     QdrantStorage: create collection, upsert, hybrid search; point IDs
│   │   ├── sparse.py               #     BM25 sparse vectors (keyword half of hybrid search)
│   │   ├── reindex.py              #     CLI: copy the collection into the current schema behind an alias
│   │   └── custom_types.py         #     Pydantic models passed between steps
│   ├── ui/                         #   Client side, run by Streamlit
│   │   ├── app.py                  #     Sidebar (upload, library), chat, source preview panel
│   │   ├── rag_client.py           #     Sends Inngest events and polls run results
│   │   ├── evidence.py             #     Finds and highlights quotes in a PDF (PyMuPDF)
│   │   ├── library.py              #     Stored documents: labels, which ones a question is about
│   │   ├── sources.py              #     Maps a source to its PDF; groups citations by document
│   │   └── uploads.py              #     Saves uploads as uploads/<doc_id>/<file name>
│   └── evaluation/                 #   Offline quality evaluation (CLI: python -m rag_application.evaluation)
├── tests/                          # pytest suite: unit/, integration/, smoke/, e2e/, eval/ (see docs/development.md § 4)
├── eval/                           # Evaluation corpus, golden set, baseline.json; results/ (git-ignored)
├── .streamlit/config.toml          # Streamlit settings (50 MB upload limit, theme, no telemetry)
├── docs/                           # Project documentation (see docs/README.md)
│   └── images/demo/                #   Demo screenshots
├── CHANGELOG.md                    # Version history
├── pyproject.toml / uv.lock        # Package metadata and locked dependencies
├── .python-version                 # Python 3.12
├── .env                            # OPENAI_API_KEY (create it; never commit it)
├── qdrant_storage/                 # Qdrant data, written by Docker (git-ignored)
├── qdrant_backups/                 # Snapshots saved by the re-index tool (git-ignored)
├── chunks/                         # Parsed chunks of each ingested PDF, <doc_id>.json (git-ignored)
└── uploads/                        # PDFs uploaded through the UI, as <doc_id>/<file name> (git-ignored)
```

`backend` and `ui` never import each other: they only share `config.py` and talk through Inngest events. Why this layout: [ADR-0009](docs/adr/0009-single-package-src-layout.md).

---

## 5. Prerequisites

Install these once. The commands are for macOS; on Linux and Windows use the equivalent installers.

| Tool | Install | Check |
|---|---|---|
| uv | `curl -LsSf https://astral.sh/uv/install.sh \| sh` | `uv --version` |
| Docker Desktop | Download from docker.com, open it and wait for the engine to start | `docker info` (no "Cannot connect" error) |
| Node.js (for `npx`) | `brew install node` or the installer from nodejs.org | `npx --version` |
| OpenAI API key | https://platform.openai.com/api-keys | Starts with `sk-` |

Python itself doesn't need to be installed by hand: `uv` downloads Python 3.12 if it's missing.

---

## 6. Installation (one time)

Run every command from the project root.

### Step 1: Get the code

```bash
git clone <repository-url> RAG-application
cd RAG-application
```

### Step 2: Install the Python dependencies

```bash
uv sync
```

This creates `.venv/` and installs the dependencies plus the `rag_application` package from `src/`.

### Step 3: Configure the OpenAI key

```bash
cp .env.example .env
```

Open `.env` and paste your key after `OPENAI_API_KEY=`. `.env` is git-ignored; `.env.example` is the committed template. Both the embeddings and the LLM call read the key from it. Optional overrides (Qdrant URL, collection, Inngest URL, uploads folder) go in the same file; all settings are listed in [docs/configuration.md](docs/configuration.md).

### Step 4: Create the Qdrant container

Docker Desktop must be running.

```bash
docker pull qdrant/qdrant           # download the official Qdrant image
mkdir -p qdrant_storage             # folder where Qdrant saves its data
docker run -d --name qdrantRagDb -p 6333:6333 -v "./qdrant_storage:/qdrant/storage" qdrant/qdrant
```

| Part | Meaning |
|---|---|
| `-d` | Run in the background. |
| `--name qdrantRagDb` | Container name, shown in Docker Desktop and used by `docker start/stop`. |
| `-p 6333:6333` | Publish Qdrant's HTTP port, so the code reaches it at `http://localhost:6333`. |
| `-v "./qdrant_storage:/qdrant/storage"` | Store the database in the project's `qdrant_storage/` folder, so data survives container restarts and deletions. |

You create the container **only once**. Running `docker run` again fails with `Conflict. The container name "/qdrantRagDb" is already in use`; from now on use `docker start qdrantRagDb`. To create it from the Docker Desktop UI instead, see [docs/technologies/docker.md § 4.1](docs/technologies/docker.md#41-method-a-from-docker-desktop-no-terminal).

### Step 5: Check the installation

```bash
docker ps                           # qdrantRagDb  Up ...  0.0.0.0:6333->6333/tcp
curl http://localhost:6333          # JSON with "title":"qdrant - vector search engine"
uv run python -c "import rag_application.backend.main; print('backend imports OK')"
uv run pytest                       # all tests pass (integration tests are skipped if Qdrant is down)
```

---

## 7. Running the application

### Quick start: one command

```bash
./start.sh
```

Run it from the project root. The script starts the four parts below in order, waits for each one to answer before starting the next, and opens http://localhost:8501 in the browser.

- **Before starting**, it checks that `uv`, `docker` and `npx` are installed, that `.env` contains `OPENAI_API_KEY` and that ports 8010, 8288 and 8501 are free. If `.venv` is missing, it runs `uv sync`.
- **Qdrant:** if Docker Desktop isn't running, the script opens it. It then starts `qdrantRagDb`, or creates it with the `docker run` of [Step 4](#step-4-create-the-qdrant-container) if it doesn't exist.
- **Logs:** each process writes to `logs/backend.log`, `logs/inngest.log` and `logs/ui.log` (git-ignored). If a process fails, the script shows the last lines of its log.
- **Stopping:** `Ctrl+C` stops the backend, Inngest and the UI. Qdrant is stopped only if the script started it. If any process exits on its own, the script stops the others.

### Stopping: one command

```bash
./stop.sh             # stop the backend, Inngest, the UI and the Qdrant container
```

Use it from another terminal, or when the `./start.sh` terminal is no longer available.

- If `./start.sh` is running, `stop.sh` asks it to stop, as `Ctrl+C` would. The PID of the running `start.sh` is in `logs/start.pid`.
- Then it stops anything of this project still listening on ports 8010, 8288 or 8501, for example parts you started by hand with the steps below. A process of another program on one of those ports is left alone, with a warning.
- Finally it stops the `qdrantRagDb` container. The data stays in `qdrant_storage/`, and Docker Desktop is left open.

If you'd rather run each part yourself, for example to watch its output live, follow the steps below.

### Manual start

Start the four parts **in this order**, each in its own terminal, from the project root.

#### Terminal 0: Qdrant (port 6333)

```bash
docker start qdrantRagDb            # if it isn't running already (check with: docker ps)
```

#### Terminal 1: FastAPI backend (port 8010)

```bash
uv run uvicorn rag_application.backend.main:app --reload --port 8010
```

- `rag_application.backend.main:app` is the `app` object in [src/rag_application/backend/main.py](src/rag_application/backend/main.py).
- `--reload` restarts the server when a source file changes.
- Wait for `Application startup complete.`

#### Terminal 2: Inngest dev server (port 8288)

```bash
npx inngest-cli@latest dev -u http://127.0.0.1:8010/api/inngest --no-discovery
```

- `-u` is the app's Inngest endpoint. It **must end in `/api/inngest`**, or the dashboard shows `url_not_found` and no functions.
- `--no-discovery` stops the dev server from scanning other ports, so it uses only the URL above.
- Open http://localhost:8288 → **Apps** shows `rag_app` as synced; **Functions** lists `RAG: Ingest PDF` and `RAG: Query PDF`.

#### Terminal 3: Streamlit UI (port 8501)

```bash
uv run streamlit run src/rag_application/ui/app.py
```

Run it from the project root: Streamlit reads `.streamlit/config.toml` from the current folder, and `uploads/` is created there.

The browser opens at http://localhost:8501. If the page shows *"Can't reach the Inngest dev server"*, Terminal 2 isn't running: start it and reload the page.

### Summary of the local URLs

| URL | What |
|---|---|
| http://localhost:8501 | The application (Streamlit UI) |
| http://localhost:8288 | Inngest dashboard: runs, traces, events, manual invokes |
| http://localhost:6333/dashboard | Qdrant dashboard: collection `docs` and its points |
| http://127.0.0.1:8010/api/inngest | Backend endpoint used by Inngest (JSON health information) |

---

## 8. Using the application

1. **Add documents.** In the sidebar, under **Documents**, choose one or more PDFs (up to 50 MB each) and click **Ingest**. A status box shows the progress; when it's done, each file is listed with the number of chunks stored. The files are saved in `uploads/<doc_id>/`, where `doc_id` is the hash of the file's bytes.

   **Replace documents with the same name** (on by default) decides what happens when a stored document already has the file's name: on, the new file replaces it (use this for a new version); off, both are kept and searched (use this for two different files that happen to share a name). Uploading the exact same file again never creates a duplicate.
The sidebar has three sections, **Add documents**, **Library** and **Retrieval**: click a section's title to collapse or expand it. The sidebar itself has a fixed width and can be hidden with the **«** button at its top. To switch between the light and the dark theme, open the **⋮** menu at the top right (Light, Dark or System).

2. **Choose the documents (optional).** The **Library** in the sidebar lists every document stored in Qdrant, also from earlier sessions, with its number of chunks (documents ingested by version 0.1.0 are marked *0.1.0*). Click a name to read the document in the preview panel. Uncheck the documents you want to leave out: questions search only the checked ones (**All** / **None** select everything or nothing; with nothing checked, the chat is disabled). New documents are checked when they're ingested; **↻** reloads the list.
3. **Set the retrieval depth (optional).** **Retrieval → Passages to retrieve** sets how many chunks are sent to the model (default 5). More passages give more context but are slower and cost more.
4. **Ask a question** in the chat box at the bottom, or click one of the suggested questions shown on an empty chat. The chip at the top right of the page says which documents the question will search. The answer appears with a **Sources** line: the files the model quoted, with pages, and how many passages were retrieved. Files that were retrieved but not quoted are context, not evidence, so they aren't listed.
5. **Check the evidence.** Click a source to open a preview:
   the PDF opens in a panel on the right (drag its edge to resize it) and the chat behind it is blurred. There are two views:
   - **Evidence**: one highlighted sentence at a time, with the quote underneath;
   - **Whole document**: one page at a time, opening on the first page with evidence; those pages are highlighted and marked *evidence* in the page list.

   The toolbar above the image has the **‹ ›** buttons and the list to move between evidences or pages, the **zoom** (100–275 % of the PDF's own size, in steps of 25, or type a value), a ⚠ button listing quotes that couldn't be located, if any, and the **download** icon. The panel always fits the window: when the zoomed image is larger, only the image area scrolls.

6. **Clear chat** at the bottom of the sidebar starts a new conversation, after a confirmation. Documents stay in Qdrant: they remain in the library and searchable after restarts.

Each question is answered independently: the model doesn't see earlier messages of the chat.

### Using it without the UI

You can trigger the functions from the Inngest dashboard (**Functions → Invoke**, or **Events → Send event**):

```json
{ "name": "rag/ingest_pdf",   "data": { "pdf_path": "/absolute/path/to/file.pdf", "source_name": "file.pdf", "replace": true } }
{ "name": "rag/query_pdf_ai", "data": { "question": "What is this document about?", "top_k": 5 } }
{ "name": "rag/list_documents", "data": {} }
```

The run output appears under **Runs**. Full event and output schemas: [docs/interfaces.md](docs/interfaces.md).

---

## 9. Verifying each component

| Check | Expected result |
|---|---|
| `uv run pytest` | All tests pass, in about half a minute. With Qdrant stopped, the integration tests are *skipped* with the reason. Details: [docs/development.md § 4](docs/development.md#4-tests). |
| `curl http://localhost:6333` | JSON with `"title":"qdrant - vector search engine"` |
| `curl http://127.0.0.1:8010/api/inngest` | JSON with `"function_count": 3` and `"mode": "dev"` |
| Inngest dashboard → **Apps** | `rag_app`, synced, no errors |
| Ingest a PDF from the UI | Inngest **Runs**: `RAG: Ingest PDF` completed, steps `load-and-chunk`, `embed-and-upsert-1` (one per 100 chunks, in parallel) and `activate`; output `{"doc_id": "…", "source_name": "file.pdf", "ingested": N, "deleted": M, "superseded": false}` |
| Qdrant dashboard → **Collections** | `docs` (or `docs_v2` with alias `docs` after a re-index), vectors `dense` (3072, Cosine) and `bm25` (sparse); N new points, each with `doc_id` and `source` in its payload, and M points fewer from earlier copies |
| Ask a question | Inngest **Runs**: `RAG: Query PDF` completed, steps `embed-and-search`, `rerank` and `llm-answer` |

The automated tests don't cover the Streamlit UI: for that, a step-by-step manual test plan is in [docs/development.md § 5](docs/development.md#5-manual-test-plan). For errors, see [docs/troubleshooting.md](docs/troubleshooting.md).

---

## 10. Stopping and cleaning up

| Task | Command |
|---|---|
| Stop everything | `./stop.sh`: UI, backend, Inngest and the Qdrant container |
| Stop the UI, backend, Inngest | `Ctrl+C` in the `./start.sh` terminal (in Terminals 1–3 if you started them by hand) |
| Stop Qdrant | `docker stop qdrantRagDb` |
| Delete every ingested document | Qdrant dashboard → **Collections** → delete `docs` (recreated empty on the next run), or `docker stop qdrantRagDb && rm -rf qdrant_storage/*` |
| Delete uploaded PDFs | `rm -rf uploads/` (and their parsed chunks: `rm -rf chunks/`) |
| Recreate the container (e.g. to update Qdrant) | `docker rm -f qdrantRagDb && docker pull qdrant/qdrant`, then the `docker run` from Step 4 (data in `qdrant_storage/` is kept) |

More Docker commands: [docs/technologies/docker.md § 6](docs/technologies/docker.md#6-everyday-commands).

---

## 11. Demo

A question about `GraphTheory.pdf`, a short paper on graph theory: the answer is grounded in the document, only the quoted documents are listed as sources, and each quoted sentence is highlighted on its page.

| Ask | Verify |
|---|---|
| ![Answer with its source](docs/images/demo/03-ui-answer.png) | ![Quoted sentence highlighted in the PDF](docs/images/demo/04-ui-evidence-page-1.png) |

The sidebar library lists every stored document; unchecking some limits the next questions to the others:

![A question scoped to one of two documents](docs/images/demo/13-ui-scoped-question.png)

Every action is a traced Inngest run, with each step's timing and output:

![Inngest trace of a query run](docs/images/demo/12-inngest-run-trace.png)

Full walkthrough with all screenshots, from the empty start page to scoped questions and the Inngest dashboard: **[docs/demo.md](docs/demo.md)**.

---

## 12. Version and roadmap

The project follows [Semantic Versioning](https://semver.org/); every change is listed in the [CHANGELOG](CHANGELOG.md).

**Current version: `0.5.0`.** Below, the version in development and every published version with the features it added; the technical details of each change are in the [CHANGELOG](CHANGELOG.md).

### 12.1 Next version `0.6.0` (unreleased): core service

The first of four versions that make the RAG usable from other software through an API ([plans](docs/plans/1.0.0-reusable-rag-api.md), [0.6.0 plan](docs/plans/0.6.0-core-service.md)): one `RAGService` used by every interface, a metadata database, a file store, questions answered without Inngest, evidence built on the server, document deletion. Nothing is merged yet; features are listed here as they land.

### 12.2 Version `0.5.0` (2026-12-20): better ranking

The next items of the [optimization analysis](docs/optimization-analysis.md): a larger and harder golden set, so that changes the old one couldn't tell apart become measurable, then a local cross-encoder reranker.

| Feature | What it does |
|---|---|
| **Reranking** | A local cross-encoder (`bge-reranker-v2-m3`, int8, run by fastembed on the CPU) reorders the 10 best passages found by search and keeps the top-k, in a new step `rerank`. On the golden set: the right page first for 62 % of the questions instead of 57 % (MRR 0.767 → 0.794), recall@5 unchanged, about +1.4 s per question ([ADR-0020](docs/adr/0020-local-cross-encoder-reranking.md)). The model is downloaded once by `start.sh` (about 0.6 GB, in `models/`); models whose license forbids commercial use are refused. |
| **Harder golden set** | The evaluation's golden set grows from 60 to 128 questions and from 5 to 8 documents, with questions worded differently from the text, values read from tables, two annual reports to tell apart and questions that look answerable but aren't. The old set scored 1.000 on recall@5 and on answer quality, so no improvement could show there; the new baseline is recall@5 0.978, correctness 0.965, correct refusals 0.923 ([docs/development.md § 7.8](docs/development.md#78-golden-set-v2-and-its-baseline-050)). |
| **Open-source license** | The project is licensed under the AGPL-3.0 ([LICENSE](LICENSE), [ADR-0019](docs/adr/0019-agpl-license.md)), so it can be offered as a hosted service with PyMuPDF and without a commercial license. The sidebar links to the source code (`RAG_SOURCE_URL`), and a test fails if a dependency with an incompatible license is added. |

### 12.3 Version `0.4.0` (2026-12-19): measurable retrieval quality

The first items of the [optimization analysis](docs/optimization-analysis.md): measure quality first, then improve the ranking, which the measurement showed to be the weak point.

| Feature | What it does |
|---|---|
| **Quality evaluation** | `uv run python -m rag_application.evaluation run` scores retrieval, answers (LLM judge), evidence and refusals on a 60-question golden set over a fictitious five-document corpus, and `compare` / `check` compare a run with the committed baseline ([docs/development.md § 7](docs/development.md#7-evaluation), [ADR-0015](docs/adr/0015-offline-evaluation-suite.md)). |
| **Hybrid search** | Questions are matched by meaning (embeddings) and by exact words (BM25), fused with Reciprocal Rank Fusion in one Qdrant request; `RAG_SEARCH_MODE` switches to `dense` or `sparse` ([ADR-0016](docs/adr/0016-hybrid-search-bm25-rrf.md)). On the golden set the right page comes first for 50 % of the questions instead of 40 % (MRR 0.682 → 0.758), with the largest gain on codes and names ([docs/development.md § 7.4](docs/development.md#74-hybrid-search-against-the-baseline-040)). |
| **Re-index without cost** | `uv run python -m rag_application.backend.reindex` moves a collection to the current schema behind an alias, reusing the stored embeddings: no OpenAI calls, a backup in `qdrant_backups/` and an atomic switch. |
| **Faster, safer ingestion** | Batches of a large PDF are embedded in parallel (at most 4 at a time across all uploads), and read the parsed chunks from `chunks/<doc_id>.json` instead of parsing the PDF again. A new version of a document is stored first and switched in at the end, in one request: the old version stays searchable meanwhile, and a failed upload leaves it untouched (KI-12 solved, [ADR-0017](docs/adr/0017-parallel-store-then-switch-ingestion.md)). |
| **Leaner, cheaper search** | Passages unrelated to the question (cosine similarity below 0.20) and duplicates are no longer sent to the model; embeddings are kept in RAM as int8, 4× smaller, with exact rescoring ([ADR-0018](docs/adr/0018-quantization-threshold-dedup.md)). |
| **Flow control** | At most 20 new ingestions per minute and 10 questions at a time; the rest wait in Inngest's queue (KI-8 solved). A daily function removes what cancelled uploads left behind. |
| **Interface polish** | Following the [UI/UX Pro Max](.claude/skills/ui-ux-pro-max/SKILL.md) guidelines: a header with a chip that shows which documents the next question searches; an empty state with numbered steps and suggested questions; sources as clickable chips; Material icons instead of emoji; **Try again** when the backend is unreachable; **Clear chat** asks for confirmation; visible keyboard focus, higher-contrast small text and no motion or blur under *reduce motion*. |
| **Backend on port 8010** | The FastAPI backend listens on 8010 instead of 8000, leaving 8000 free for other projects; `start.sh`, `stop.sh` and the docs are updated. |

**Upgrading from 0.3.0:** collections created before 0.4.0 have no BM25 vectors and are searched by meaning only, with a warning in the backend log. Run the re-index once, with the app stopped: `uv run python -m rag_application.backend.reindex` (`--dry-run` shows what it would do). It copies the stored embeddings (no OpenAI cost), saves a backup in `qdrant_backups/` and quantizes the copy ([docs/development.md § 6.5](docs/development.md#65-re-index-the-collection)). Then restart the backend. If the collection is already hybrid, `reindex --quantize` is enough to get int8 quantization.

### 12.4 Version `0.3.0` (2026-12-13): document library

Requested after a manual test of 0.2.0, in which an unrelated PDF was listed as a source.

| Feature | What it does |
|---|---|
| **Document library** | The sidebar lists every document stored in Qdrant, also from earlier sessions, with its number of chunks; **↻** reloads it and a search box appears from 6 documents ([ADR-0013](docs/adr/0013-document-library-and-scoped-questions.md)). |
| **Open a document from the library** | Clicking a name opens the document in the preview panel, page by page, without asking a question first. |
| **Questions about selected documents** | Unchecked documents are left out of the next questions (**All** / **None** change the whole selection); the question shows its scope (*Asked about 1 of 2 documents*). The filter is applied inside Qdrant, so the top-k passages all come from the selected documents. |
| **Only quoted documents as sources** | Under an answer, only the documents the model quoted are listed; those retrieved but not quoted are no longer shown as evidence. |
| **Redesigned sidebar** | Brand header and three collapsible sections (**Add documents**, **Library**, **Retrieval**), styled as cards; a footer with the backend status and **Clear chat**; *Replace documents with the same name* is a toggle. The sidebar has a fixed width: it can be collapsed but not resized. |
| **Light and dark theme** | Light, Dark or System, chosen from the **⋮** menu → Settings. |
| **Fast page loads** | Run results are read through the Inngest dev server's GraphQL API: the page and the library load in ~0.4 s instead of ~15 s, and every answer arrives ~15 s sooner ([ADR-0014](docs/adr/0014-poll-runs-through-graphql.md)). |
| **New Inngest function** | `RAG: List documents` (event `rag/list_documents`), which the library uses; the query event accepts `doc_ids` and `legacy_sources` to limit the search. |
| **One-command start** | `./start.sh` checks the prerequisites, starts Qdrant, backend, Inngest and UI in order, and stops them all with `Ctrl+C` or `./stop.sh` ([§ 7](#7-running-the-application)). |

### 12.5 Version `0.2.0` (2026-12-13): a stable base

Solved the three issues that kept the first release from being a reliable core for the product, because every later feature depends on them.

| Feature | What it does |
|---|---|
| **Automated tests** | `uv run pytest` runs unit tests without network (evidence matching, answer parsing, chunking, embeddings, the UI client, both Inngest functions), integration tests on a temporary Qdrant collection, a smoke test of `/api/inngest` and an opt-in paid test against OpenAI ([docs/development.md § 4](docs/development.md#4-tests), [ADR-0011](docs/adr/0011-testing-strategy.md)). Solves KI-10. |
| **Large PDFs** | Chunks are embedded and stored in batches of 100, one Inngest step per batch, so a failed batch is retried alone and documents with hundreds of pages ingest ([ADR-0010](docs/adr/0010-batched-ingestion-steps.md)). Solves KI-2. |
| **Reliable document identity** | A document is identified by the SHA-256 of its bytes (`doc_id`), not by its name: the same file is never duplicated, and two different files with the same name coexist, in Qdrant and in `uploads/<doc_id>/`. Solves KI-4. |
| **No stale chunks** | A step `delete-old` removes a document's earlier points before its new ones are stored, so a shorter version leaves no outdated passages ([ADR-0012](docs/adr/0012-content-hash-document-identity.md)). Solves KI-1. |
| **Replace documents with the same name** | Option in the sidebar (on by default): on, a new file replaces the stored one with its name; off, both are kept and listed apart. |
| **New PDF preview** | Clicking a source opens a panel on the right, with the chat blurred behind it: **Evidence** view (one highlighted quote at a time) and **Whole document** view (page by page), with navigation, zoom from 100 % to 275 % and download. |
| **Configurable settings** | Single `config.py`, with optional overrides `QDRANT_URL`, `QDRANT_COLLECTION`, `INNGEST_DEV_URL`, `RAG_UPLOADS_DIR`; `.env.example` template. |
| **Single package** | Code in `src/rag_application/` with `backend/` and `ui/` subpackages ([ADR-0009](docs/adr/0009-single-package-src-layout.md)). |
| **Documentation and demo** | Architecture, interfaces, configuration, development guide, troubleshooting, known issues, ADRs, and the [demo walkthrough](docs/demo.md) with screenshots. |

**Upgrading from 0.1.0:** documents ingested by 0.1.0 have no content hash. They stay searchable (marked *0.1.0* in the library), and re-uploading one with *Replace* on removes its old chunks. To start clean instead, delete the `docs` collection in the Qdrant dashboard and the `uploads/` folder, then re-ingest your PDFs.

### 12.6 Version `0.1.0` (2026-12-08): first end-to-end release

The first end-to-end RAG pipeline.

| Feature | What it does |
|---|---|
| **PDF ingestion** | Inngest function `rag/ingest_pdf`: text extraction and chunking with LlamaIndex, OpenAI embeddings (`text-embedding-3-large`), storage in Qdrant with the page number of every chunk. |
| **Grounded answers** | Inngest function `rag/query_pdf_ai`: question embedding, Qdrant search, answer from `gpt-4o-mini` through `step.ai.infer`, using only the retrieved passages. |
| **Structured answers with evidence** | The model answers in JSON (answer + verbatim quotes), and each quote is attached to the passage it comes from. |
| **Streamlit UI** | Upload of several PDFs, chat, adjustable top-k, list of sources with pages, preview with the quoted sentences highlighted and zoomed, embedded PDF viewer. |
| **Observability** | Every ingestion and question is a traced run in the Inngest dashboard, with automatic retries. |
| **Local stack** | FastAPI app serving the Inngest functions, Inngest dev server, Qdrant in Docker, uv project. |

Later versions build on this core: deleting documents from the UI, chat history, OCR and the hosted multi-tenant deployment. Full list: [docs/known-issues.md § 2](docs/known-issues.md#2-roadmap). Ideas not yet planned, such as asking questions by voice, are collected in [docs/future-features.md](docs/future-features.md).

---

## 13. Documentation

Start from the documentation index: **[docs/README.md](docs/README.md)**.

| Document | Contents |
|---|---|
| [Demo walkthrough](docs/demo.md) | The application step by step, with screenshots |
| [Architecture](docs/architecture.md) | System context, components, runtime flows, data model, quality attributes |
| [Interfaces](docs/interfaces.md) | Inngest events, run outputs, Qdrant payload, Pydantic models |
| [Configuration](docs/configuration.md) | Environment variables and every tunable parameter |
| [Development guide](docs/development.md) | Dev workflow, code layout, automated tests, manual test plan, how to extend |
| [Troubleshooting](docs/troubleshooting.md) | Symptoms, causes and fixes by component |
| [Known issues and roadmap](docs/known-issues.md) | Current limitations and planned work |
| [Future features](docs/future-features.md) | Ideas for later implementations, not yet planned |
| [Optimization analysis](docs/optimization-analysis.md) | What can be optimized (retrieval, cost, latency, cloud, multi-tenancy) and how |
| [Architecture Decision Records](docs/adr/README.md) | Why each main design choice was made |
| Technology guides | [Inngest](docs/technologies/inngest.md) · [Qdrant](docs/technologies/qdrant.md) · [Docker](docs/technologies/docker.md) · [Streamlit UI](docs/technologies/streamlit.md) |
| [Changelog](CHANGELOG.md) | What changed in each milestone |

---

## 14. License

Copyright (C) 2026 matteodiperna02. This program is free software: you can redistribute it and/or modify it under the terms of the **GNU Affero General Public License** as published by the Free Software Foundation, either version 3 of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY; see [LICENSE](LICENSE) for the full text.

If you run a modified version for users over a network, the AGPL requires offering them its source: set `RAG_SOURCE_URL` to where it is published. Why this license: [ADR-0019](docs/adr/0019-agpl-license.md).
