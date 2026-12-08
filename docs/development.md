# Development guide

How to work on the code: environment, workflow, conventions, manual testing and common extensions. Installation and first run are in the [README](../README.md).

---

## 1. Environment

| Tool | Version | Notes |
|---|---|---|
| Python | 3.12 (`.python-version`) | Managed by uv |
| uv | any recent | `uv sync` creates `.venv/` and installs `rag_application` in editable mode |
| Docker Desktop | any recent | Runs Qdrant |
| Node.js | LTS | `npx inngest-cli@latest dev` |

Dependency management:

```bash
uv add <package>          # add a runtime dependency (updates pyproject.toml and uv.lock)
uv remove <package>
uv sync                   # install exactly what uv.lock says
uv lock --upgrade         # upgrade within the constraints of pyproject.toml
```

Commit `pyproject.toml` and `uv.lock` together.

---

## 2. Code layout and rules

```
src/rag_application/
├── config.py        settings: the only place for constants and environment variables
├── backend/         runs inside uvicorn; may use OpenAI, Qdrant, Inngest functions
└── ui/              runs inside Streamlit; may use Inngest only as a client
```

| Rule | Why |
|---|---|
| `backend` and `ui` don't import each other. | They are separate processes and could be deployed separately ([ADR-0009](adr/0009-single-package-src-layout.md)). |
| Use absolute imports (`from rag_application.backend.vector_db import QdrantStorage`). | Works the same under uvicorn, Streamlit and plain Python. |
| New settings go in `config.py`, with an environment override if they differ between machines. | One place to read and change them ([configuration.md](configuration.md)). |
| Only `ui/app.py` contains Streamlit code. `rag_client.py` and `evidence.py` stay framework-free. | They can be tested and reused without Streamlit. |
| Work inside an Inngest function goes in a named step (`ctx.step.run("verb-noun", ...)`). | Retries and traces happen per step. |
| Step outputs are Pydantic models from `custom_types.py`, with `output_type=` set. | They are serialized by Inngest and must round-trip. |
| A change to an event, output or payload updates [interfaces.md](interfaces.md). | The contracts are shared by processes and stored data. |

Style: PEP 8, type hints on public functions, a docstring on each module and on non-obvious functions.

---

## 3. Daily workflow

1. Start Qdrant, the backend, the Inngest dev server and the UI ([README § 7](../README.md#7-running-the-application)).
2. Edit code:
   - **backend:** uvicorn `--reload` restarts automatically. If you added or renamed a function, also add it to `inngest.fast_api.serve(...)` and click **Sync** on the app in the Inngest dashboard (or restart the dev server).
   - **ui:** Streamlit shows **Rerun** in the top-right corner; choose **Always rerun** to reload on every save.
3. Test the change from the UI or by sending an event from the Inngest dashboard.
4. Inspect the run in the Inngest dashboard: each step's input, output and error.
5. Update the documentation and the [CHANGELOG](../CHANGELOG.md) in the same commit.

### Running a module on its own

```bash
# Chunk a PDF without calling OpenAI
uv run python -c "
from rag_application.backend.data_loader import load_and_chunk_pdf
chunks, pages = load_and_chunk_pdf('uploads/GraphTheory.pdf')
print(len(chunks), 'chunks; first on page', pages[0]); print(chunks[0][:300])
"

# Search Qdrant directly (one embeddings call)
uv run python -c "
from rag_application.backend.data_loader import embed_texts
from rag_application.backend.vector_db import QdrantStorage
r = QdrantStorage().search(embed_texts(['What is a tree?'])[0], top_k=3)
for c in r['citations']: print(c['source'], c['page'], c['text'][:80].replace(chr(10), ' '))
"

# Locate a quote in a PDF (no network)
uv run python -c "
from pathlib import Path
from rag_application.ui.evidence import find_evidence
ev = find_evidence(Path('uploads/GraphTheory.pdf'), [(None, 'a graph')])
print([p.page_number for p in ev.pages], ev.not_found)
"
```

---

## 4. Tests

There is no automated test suite yet ([known-issues.md](known-issues.md)). Until there is one, run the manual test plan below before every commit that changes behaviour. Good first candidates for unit tests, because they need no network: `ui/evidence.py` (`_norm`, `_match`, `find_evidence` on a small PDF) and the JSON post-processing in `backend/main.py`.

---

## 5. Manual test plan

Prerequisites: all four processes running, and a text-based PDF (not a scan).

| # | Action | Expected result |
|---|---|---|
| T1 | `curl http://127.0.0.1:8000/api/inngest` | `"function_count": 2`, `"mode": "dev"` |
| T2 | Open the UI with the Inngest dev server stopped | Error "Can't reach the Inngest dev server" and the start commands |
| T3 | Ingest one PDF | Status "Done", toast, file listed with N > 0 chunks; Inngest run `RAG: Ingest PDF` completed; Qdrant `docs` gains N points |
| T4 | Ingest the same PDF again | Same N; the Qdrant point count doesn't change |
| T5 | Ingest two PDFs at once | Both listed; two completed runs |
| T6 | Ask a question answered in the PDF | Answer plus "Sources · 1 file(s), 5 passages" with pages |
| T7 | Click the source | Dialog with page tabs, highlighted quote crops, "Whole document" viewer, Download button |
| T8 | Ask something not in the PDF | The answer says the documents don't contain it; sources marked "retrieved, not quoted" |
| T9 | Set "Passages to retrieve" to 1, then ask | "1 passages"; the `embed-and-search` output in Inngest has one context |
| T10 | Stop Qdrant, ask a question | The run fails and retries in Inngest; the UI shows "Couldn't get an answer: the run failed…" |
| T11 | Clear chat | History empty; documents still searchable |
| T12 | Restart everything, ask about a PDF ingested earlier | Answered; source preview still works (file is in `uploads/`) |

---

## 6. How to extend

### 6.1 Add an Inngest function

1. Define input and output models in `backend/custom_types.py`.
2. In `backend/main.py`, decorate an `async def` with `@inngest_client.create_function(fn_id="RAG: ...", trigger=inngest.TriggerEvent(event="rag/..."))` and split the work into `ctx.step.run` steps.
3. Add it to the list in `inngest.fast_api.serve(app, inngest_client, [...])`.
4. Sync the app in the dashboard; `function_count` in `/api/inngest` goes up by one.
5. If the UI calls it, add a wrapper in `ui/rag_client.py`.
6. Document the event in [interfaces.md](interfaces.md).

### 6.2 Add flow control

Pass options to `create_function`, for example on the ingest function:

```python
import datetime

@inngest_client.create_function(
    fn_id="RAG: Ingest PDF",
    trigger=inngest.TriggerEvent(event="rag/ingest_pdf"),
    throttle=inngest.Throttle(limit=2, period=datetime.timedelta(minutes=1)),
    rate_limit=inngest.RateLimit(limit=1, period=datetime.timedelta(hours=4), key="event.data.source_id"),
)
```

The argument names match the installed SDK (`inngest` 0.5.20). Note that the video uses `count=` for `Throttle`; this SDK version uses `limit=`.

### 6.3 Change the embedding model

1. Set `EMBED_MODEL` and `EMBED_DIM` in `config.py`.
2. Use a new collection (`QDRANT_COLLECTION=docs_small`) or delete `docs`: Qdrant rejects vectors of a different size.
3. Re-ingest every document.

### 6.4 Change the chat model or the prompt

`LLM_MODEL` in `config.py`; the prompt and `ANSWER_FORMAT` in `backend/main.py`. The model must support strict `json_schema` responses. Check T6–T8 afterwards.

---

## 7. Git workflow

- Branch from `main` for each change; keep commits focused, with an imperative subject line.
- Never commit `.env`, `qdrant_storage/`, `uploads/` or `__pycache__/` (already in `.gitignore`).
- Update docs and CHANGELOG in the same commit as the code.
