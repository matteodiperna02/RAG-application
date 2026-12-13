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
| Only `ui/app.py` contains Streamlit code. `rag_client.py`, `evidence.py` and `sources.py` stay framework-free. | They can be tested and reused without Streamlit. |
| Logic worth testing goes in a pure function outside the Inngest function body or the Streamlit page (`backend/answer.py`, `vector_db.point_id`, `ui/sources.py`). | It can be unit tested without a server or a browser. |
| Each change in behaviour comes with a test. | The suite is the first check against regressions ([§ 4](#4-tests)). |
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
3. Run `uv run pytest` and add or update the tests for the change ([§ 4](#4-tests)).
4. Test the change from the UI or by sending an event from the Inngest dashboard.
5. Inspect the run in the Inngest dashboard: each step's input, output and error.
6. Update the documentation and the [CHANGELOG](../CHANGELOG.md) in the same commit.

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

The automated suite runs with pytest. Run it before every commit:

```bash
uv run pytest
```

`uv sync` installs the test tools (the `dev` dependency group: `pytest`, `pytest-socket`, `pytest-cov`, `httpx`). Why the suite is built this way: [ADR-0011](adr/0011-testing-strategy.md).

### 4.1 Commands

| Command | What runs | Needs |
|---|---|---|
| `uv run pytest` | everything; integration tests are skipped if Qdrant is down | nothing (Qdrant optional) |
| `uv run pytest -m "not integration"` | unit and smoke tests only | nothing |
| `uv run pytest -m integration` | integration tests only | `docker start qdrantRagDb` |
| `uv run pytest --cov` | everything, with a coverage report | — |
| `uv run pytest tests/unit/test_evidence.py -k hyphen` | one file, tests whose name matches | — |
| `QDRANT_TEST_URL=http://localhost:6334 uv run pytest -m integration` | integration tests against another Qdrant | a second Qdrant |
| `RUN_OPENAI_TESTS=1 uv run pytest -m openai` | the paid end-to-end test (a fraction of a cent) | a real key in `.env` |

The whole suite takes a few seconds (under 1 s without Qdrant). There is no CI: run it locally.

### 4.2 Layout

```
tests/
├── conftest.py                  safe environment, shared fixtures, markers, Qdrant check
├── pdf_factory.py               builds test PDFs with PyMuPDF (no binary fixtures in git)
├── unit/                        no network, no servers
│   ├── test_answer.py           prompt, answer JSON parsing, quote attachment (backend/answer.py)
│   ├── test_chunking.py         load_and_chunk_pdf, its cache, file_sha256
│   ├── test_embeddings.py       embed_texts batching, lazy OpenAI client
│   ├── test_evidence.py         word normalization, matching, find_evidence, page rendering
│   ├── test_functions.py        the three Inngest functions, run with the SDK's mocked runner
│   ├── test_library.py          library keys, labels and question scope (ui/library.py)
│   ├── test_models.py           Pydantic models round-trip; run output contracts
│   ├── test_point_ids.py        deterministic point IDs (ADR-0004, ADR-0012)
│   ├── test_rag_client.py       event sending and run polling, with HTTP faked
│   ├── test_sources.py          source file lookup, grouping by document, snippet choice (ui/sources.py)
│   └── test_uploads.py          uploads/<doc_id>/<name>: save, conflicts, replaced versions (ui/uploads.py)
├── integration/
│   ├── test_vector_db.py        QdrantStorage on a temporary collection: search, scoped search, list, count, delete, indexes
│   └── test_document_identity.py  KI-1 / KI-4 end to end: the real ingest function on a temporary collection
├── smoke/
│   └── test_inngest_endpoint.py GET /api/inngest through FastAPI's TestClient
└── e2e/
    └── test_openai_roundtrip.py real embeddings + Qdrant (marker `openai`, skipped by default)
```

### 4.3 How the isolation works

| Concern | Mechanism |
|---|---|
| Your `.env` | `conftest.py` sets `OPENAI_API_KEY` to a fake key and `QDRANT_COLLECTION` to `test_should_not_be_used` **before** any project import, so `load_dotenv()` never overrides them. Tests never use your key or the `docs` collection. |
| Network | `pytest-socket` blocks every socket (`--disable-socket` in `pyproject.toml`). A unit test that reaches the network fails with `SocketBlockedError`. |
| Qdrant | Tests marked `integration` may connect to `localhost` only. The `qdrant_url` fixture skips them if Qdrant isn't reachable. Each test creates a collection `test_<random>` with 4-dimensional vectors and deletes it afterwards; leftovers from a killed run are deleted at the start of the next run, so don't run two test sessions against the same Qdrant at once. |
| OpenAI | The `fake_openai` fixture replaces `data_loader.openai_client()` with a fake that records every request and returns predictable vectors. Only tests marked `openai` use the real API, and only with `RUN_OPENAI_TESTS=1`. |
| Caches | `load_and_chunk_pdf_cached` and `openai_client` are cleared before and after every test. |

### 4.4 Writing a new test

- **Where:** `tests/unit/` if it needs nothing outside the process; `tests/integration/` with `pytestmark = pytest.mark.integration` if it needs Qdrant.
- **PDFs:** use the fixtures `simple_pdf`, `pdf_with_blank_page`, `empty_pdf`, `long_pdf`, `hyphenated_pdf`, or build one with `make_pdf(tmp_path / "x.pdf", ["page 1 text", None, "page 3 text"])` (`None` is a page without text). The texts of `simple_pdf` are `PAGE_1`…`PAGE_3` in `conftest.py`.
- **Embeddings:** take the `fake_openai` fixture; `fake_openai.embeddings.calls` lists the requests.
- **Qdrant:** in `tests/integration/test_vector_db.py`, the `storage` fixture gives a `QdrantStorage` on a fresh collection.
- **Inngest functions:** `mocked.trigger(main.rag_query_pdf_ai, event, client, step_stubs={"llm-answer": ...})`, as in `tests/unit/test_functions.py`. The runner is experimental in the SDK; keep such tests in that file.
- **Logic in the UI:** put it in a module without Streamlit (`ui/sources.py`, `ui/library.py`, `ui/uploads.py`, `ui/evidence.py`) and test it there; `ui/app.py` is covered only by the manual test plan.

### 4.5 Tests that guard decisions

Some tests fail on purpose when a decision changes. Update them only when the change is intended:

| Test | Guards |
|---|---|
| `test_point_ids.py::test_point_id_known_value` | The point ID formula. Changing it gives every stored document new IDs on its next ingestion. |
| `test_document_identity.py` | Document identity ([ADR-0012](adr/0012-content-hash-document-identity.md)): no stale chunks after re-ingesting a shorter file (KI-1), same-name files coexist with *replace* off (KI-4), legacy 0.1.0 points are removed by *replace*. They fail if `delete-old` is removed. |
| `test_functions.py::test_ingest_concurrency_config` | One ingestion per `source_name` at a time, so two runs never delete each other's points. |
| `test_answer.py::test_user_prompt_snapshot` | The exact prompt text. |
| `test_answer.py::test_answer_format_schema_is_strict` | The strict JSON schema required by OpenAI structured outputs. |
| `test_inngest_endpoint.py` | Function IDs and event names used by the UI and the dashboard. |

The automated tests don't cover the Streamlit UI. Run the manual test plan below for any change to `ui/app.py`, and once in full before a release.

---

## 5. Manual test plan

Prerequisites: all four processes running, and a text-based PDF (not a scan).

| # | Action | Expected result |
|---|---|---|
| T1 | `curl http://127.0.0.1:8000/api/inngest` | `"function_count": 3`, `"mode": "dev"` |
| T2 | Open the UI with the Inngest dev server stopped | Error "Can't reach the Inngest dev server" and the start commands |
| T3 | Ingest one PDF | Status "Done", toast, file listed with N > 0 chunks; Inngest run `RAG: Ingest PDF` completed with steps `load-and-chunk`, `delete-old`, `embed-and-upsert-1…`; output has `doc_id`, `ingested: N`; Qdrant `docs` gains N points, each with `doc_id`; the file is in `uploads/<doc_id>/` |
| T4 | Ingest the same PDF again | Same N; output `deleted: N`; the Qdrant point count doesn't change |
| T5 | Ingest two PDFs at once | Both listed; two completed runs |
| T6 | Ask a question answered in the PDF | Answer plus "Sources · 1 file(s), 5 passages" with pages |
| T7 | Click the source | Right-hand drawer, background blurred, no scrollbar on the drawer; Evidence view with one highlighted quote at a time and ‹ › navigation across evidences; "Whole document" view one page at a time; zoom 100–275 % changes the image size (the image area scrolls); download icon in the toolbar |
| T8 | Ask something not in the PDF | The answer says the documents don't contain it; no source listed, caption "No source quoted · N passages retrieved" |
| T9 | Set "Passages to retrieve" to 1, then ask | "1 passages"; the `embed-and-search` output in Inngest has one context |
| T10 | Stop Qdrant, ask a question | The run fails and retries in Inngest; the UI shows "Couldn't get an answer: the run failed…" |
| T11 | Clear chat | History empty; documents still searchable |
| T12 | Restart everything, ask about a PDF ingested earlier | Answered; source preview still works (file is in `uploads/<doc_id>/`) |
| T13 | Ingest `GraphTheory.pdf`. Make a 1-page copy with the same name (`mkdir -p short && uv run python -c "import pymupdf; d=pymupdf.open('GraphTheory.pdf'); d.select([0]); d.save('short/GraphTheory.pdf')"`) and ingest it with *Replace* on | The status says the previous version was replaced. In the Qdrant dashboard, filtering `source = GraphTheory.pdf` shows only the new chunk count, all with the new `doc_id`; `uploads/` has only the new folder for that name. A question about page 2+ no longer cites it |
| T14 | Turn *Replace* off and ingest the original `GraphTheory.pdf` again. Ask a question covered by page 1 | Two `uploads/<doc_id>/GraphTheory.pdf` folders; the sidebar lists both with a short ID. Sources lists two `GraphTheory.pdf · xxxxxx` entries when both are retrieved, and each preview opens its own PDF (one page vs. full) |
| T15 | With old 0.1.0 data in Qdrant, ask a question, open the source, then re-upload that file with *Replace* on | Before: the answer and preview work as in 0.1.0. After: the points have `doc_id`; the old-style points and `uploads/<name>` are gone |
| T16 | With *Replace* on, select two different files with the same name in one upload and click **Ingest** | Error naming the file; nothing is ingested |
| T17 | With `GraphTheory.pdf` and an unrelated PDF stored and both checked, ask about graph theory | Sources lists only `GraphTheory.pdf`; the caption still counts all passages retrieved |
| T18 | Reload the page | The library lists every stored document with its chunk count (0.1.0 ones marked *0.1.0*); a `RAG: List documents` run appears in Inngest; clicking a name opens the whole document; ingesting a file adds it, checked; **↻** reloads |
| T19 | Uncheck every document except one and ask a question; then click **None** | The question shows "Asked about 1 of N documents"; the `embed-and-search` output in Inngest has only passages of that document. With nothing checked, the chat input is disabled |

---

## 6. How to extend

### 6.1 Add an Inngest function

1. Define input and output models in `backend/custom_types.py`.
2. In `backend/main.py`, decorate an `async def` with `@inngest_client.create_function(fn_id="RAG: ...", trigger=inngest.TriggerEvent(event="rag/..."))` and split the work into `ctx.step.run` steps.
3. Add it to the list in `inngest.fast_api.serve(app, inngest_client, [...])`.
4. Sync the app in the dashboard; `function_count` in `/api/inngest` goes up by one.
5. If the UI calls it, add a wrapper in `ui/rag_client.py`.
6. Document the event in [interfaces.md](interfaces.md).
7. Update `function_count` and the expected triggers in `tests/smoke/test_inngest_endpoint.py`, and add a test in `tests/unit/test_functions.py`.

### 6.2 Add flow control

Pass options to `create_function`, for example on the ingest function:

```python
import datetime

@inngest_client.create_function(
    fn_id="RAG: Ingest PDF",
    trigger=inngest.TriggerEvent(event="rag/ingest_pdf"),
    throttle=inngest.Throttle(limit=2, period=datetime.timedelta(minutes=1)),
    rate_limit=inngest.RateLimit(limit=1, period=datetime.timedelta(hours=4), key="event.data.source_name"),
    concurrency=[inngest.Concurrency(limit=1, key="event.data.source_name")],  # already set: keep it (ADR-0012)
)
```

The argument names match the installed SDK (`inngest` 0.5.20). Note that the video uses `count=` for `Throttle`; this SDK version uses `limit=`.

### 6.3 Change the embedding model

1. Set `EMBED_MODEL` and `EMBED_DIM` in `config.py`. Check the new model with `RUN_OPENAI_TESTS=1 uv run pytest -m openai`.
2. Use a new collection (`QDRANT_COLLECTION=docs_small`) or delete `docs`: Qdrant rejects vectors of a different size.
3. Re-ingest every document.

### 6.4 Change the chat model or the prompt

`LLM_MODEL` in `config.py`; the prompt, `SYSTEM_PROMPT` and `ANSWER_FORMAT` in `backend/answer.py`. The model must support strict `json_schema` responses. A prompt change makes `test_user_prompt_snapshot` fail: update its expected string. Check T6–T8 afterwards.

---

## 7. Git workflow

- Branch from `main` for each change; keep commits focused, with an imperative subject line.
- Never commit `.env`, `qdrant_storage/`, `uploads/` or `__pycache__/` (already in `.gitignore`).
- Update docs and CHANGELOG in the same commit as the code.
- `uv run pytest` must pass before committing and merging.
