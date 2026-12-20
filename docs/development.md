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
| `RUN_EVAL=1 uv run pytest -m eval` | the evaluation suite on the golden set, against `eval/baseline.json` ([§ 7](#7-evaluation)) | Qdrant and a real key in `.env`; well under one US dollar |

The whole suite takes a few seconds (under 1 s without Qdrant). CI runs it on every push and pull request on GitHub ([.github/workflows/tests.yml](../.github/workflows/tests.yml)): unit, smoke and integration tests against a Qdrant service container; the run fails if the integration tests were skipped. The paid tests stay skipped there (no OpenAI key).

### 4.2 Layout

```
tests/
├── conftest.py                  safe environment, shared fixtures, markers, Qdrant check
├── pdf_factory.py               builds test PDFs with PyMuPDF (no binary fixtures in git)
├── unit/                        no network, no servers
│   ├── test_answer.py           prompt, answer JSON parsing, quote attachment (backend/answer.py)
│   ├── test_chunking.py         load_and_chunk_pdf, file_sha256
│   ├── test_chunk_store.py      chunks/<doc_id>.json: write, read, stale settings
│   ├── test_embeddings.py       embed_texts batching, lazy OpenAI client
│   ├── test_eval_*.py           evaluation: golden set and its PDFs, metrics, judge, runner, report, CLI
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
├── e2e/
│   └── test_openai_roundtrip.py real embeddings + Qdrant (marker `openai`, skipped by default)
└── eval/
    └── test_eval_suite.py       the full evaluation against the baseline (marker `eval`, skipped by default)
```

### 4.3 How the isolation works

| Concern | Mechanism |
|---|---|
| Your `.env` | `conftest.py` sets `OPENAI_API_KEY` to a fake key and `QDRANT_COLLECTION` to `test_should_not_be_used` **before** any project import, so `load_dotenv()` never overrides them. Tests never use your key or the `docs` collection. |
| Network | `pytest-socket` blocks every socket (`--disable-socket` in `pyproject.toml`). A unit test that reaches the network fails with `SocketBlockedError`. |
| Qdrant | Tests marked `integration` may connect to `localhost` only. The `qdrant_url` fixture skips them if Qdrant isn't reachable. Each test creates a collection `test_<random>` with 4-dimensional vectors and deletes it afterwards; leftovers from a killed run are deleted at the start of the next run, so don't run two test sessions against the same Qdrant at once. |
| OpenAI | The `fake_openai` fixture replaces `data_loader.openai_client()` with a fake that records every request and returns predictable vectors. Only tests marked `openai` use the real API, and only with `RUN_OPENAI_TESTS=1`. |
| Caches | `openai_client` and the backend's `storage()` are cleared before and after every test; each test gets its own empty chunk store (`CHUNKS_DIR` in `tmp_path`). |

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
| `test_document_identity.py` | Document identity ([ADR-0012](adr/0012-content-hash-document-identity.md)): no stale chunks after re-ingesting a shorter file (KI-1), same-name files coexist with *replace* off (KI-4), legacy 0.1.0 points are removed by *replace*. Store then switch ([ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md)): an ingestion in progress is invisible and the old version stays whole, a failed run leaves the old version and its points are discarded, the ingestion started last wins, clean-up of stale ingestions. |
| `test_functions.py::test_ingest_flow_control_config` | Batch steps bounded by `INGEST_PARALLEL_STEPS` with no key (a per-name key would serialize a run's own batches), ingestions throttled. |
| `test_answer.py::test_user_prompt_snapshot` | The exact prompt text. |
| `test_answer.py::test_answer_format_schema_is_strict` | The strict JSON schema required by OpenAI structured outputs. |
| `test_inngest_endpoint.py` | Function IDs and event names used by the UI and the dashboard. |
| `test_dependency_licenses.py` | Every installed package has a license an AGPL-3.0 project can use ([ADR-0019](adr/0019-agpl-license.md)). A new dependency without license metadata fails it until it is checked at the source and added to `REVIEWED`. |

The automated tests don't cover the Streamlit UI. Run the manual test plan below for any change to `ui/app.py`, and once in full before a release.

---

## 5. Manual test plan

Prerequisites: all four processes running, and a text-based PDF (not a scan).

| # | Action | Expected result |
|---|---|---|
| T1 | `curl http://127.0.0.1:8010/api/inngest` | `"function_count": 3`, `"mode": "dev"` |
| T2 | Open the UI with the Inngest dev server stopped | Error "Can't reach the Inngest dev server" and the start commands |
| T3 | Ingest one PDF | Status "Done", toast, file listed with N > 0 chunks; Inngest run `RAG: Ingest PDF` completed with steps `load-and-chunk`, `embed-and-upsert-1…` (in parallel), `activate`; output has `doc_id`, `ingested: N`; Qdrant `docs` gains N points, each with `doc_id`; the file is in `uploads/<doc_id>/` |
| T4 | Ingest the same PDF again | Same N; output `deleted: N`; the Qdrant point count doesn't change |
| T5 | Ingest two PDFs at once | Both listed; two completed runs |
| T6 | Ask a question answered in the PDF | Answer plus "Sources · 1 file(s), 5 passages" with pages |
| T7 | Click the source | Right-hand drawer, background blurred, no scrollbar on the drawer; Evidence view with one highlighted quote at a time and ‹ › navigation across evidences; "Whole document" view one page at a time; zoom 100–275 % changes the image size (the image area scrolls); download icon in the toolbar |
| T8 | Ask something not in the PDF | The answer says the documents don't contain it; no source listed, caption "No source quoted · N passages retrieved" |
| T9 | Set "Passages to retrieve" to 1, then ask | "1 passages"; in Inngest the `rerank` output has one context (`embed-and-search` has 10, the candidates; with `RAG_RERANK_MODEL=none` there is no `rerank` step and `embed-and-search` has one) |
| T10 | Stop Qdrant, ask a question | The run fails and retries in Inngest; the UI shows "Couldn't get an answer: the run failed…" |
| T11 | Clear chat, then **Clear** in the confirmation | History empty; documents still searchable |
| T12 | Restart everything, ask about a PDF ingested earlier | Answered; source preview still works (file is in `uploads/<doc_id>/`) |
| T13 | Ingest `GraphTheory.pdf`. Make a 1-page copy with the same name (`mkdir -p short && uv run python -c "import pymupdf; d=pymupdf.open('GraphTheory.pdf'); d.select([0]); d.save('short/GraphTheory.pdf')"`) and ingest it with *Replace* on | The status says the previous version was replaced. In the Qdrant dashboard, filtering `source = GraphTheory.pdf` shows only the new chunk count, all with the new `doc_id`; `uploads/` has only the new folder for that name. A question about page 2+ no longer cites it |
| T14 | Turn *Replace* off and ingest the original `GraphTheory.pdf` again. Ask a question covered by page 1 | Two `uploads/<doc_id>/GraphTheory.pdf` folders; the sidebar lists both with a short ID. Sources lists two `GraphTheory.pdf · xxxxxx` entries when both are retrieved, and each preview opens its own PDF (one page vs. full) |
| T15 | With old 0.1.0 data in Qdrant, ask a question, open the source, then re-upload that file with *Replace* on | Before: the answer and preview work as in 0.1.0. After: the points have `doc_id`; the old-style points and `uploads/<name>` are gone |
| T16 | With *Replace* on, select two different files with the same name in one upload and click **Ingest** | Error naming the file; nothing is ingested |
| T17 | With `GraphTheory.pdf` and an unrelated PDF stored and both checked, ask about graph theory | Sources lists only `GraphTheory.pdf`; the caption still counts all passages retrieved |
| T18 | Reload the page | The library lists every stored document with its chunk count (0.1.0 ones marked *0.1.0*); a `RAG: List documents` run appears in Inngest; clicking a name opens the whole document; ingesting a file adds it, checked; **↻** reloads |
| T19 | Uncheck every document except one and ask a question; then click **None** | The question shows "Asked about 1 of N documents"; the `embed-and-search` output in Inngest has only passages of that document. With nothing checked, the chat input is disabled |
| T20 | On an empty chat with documents stored, click **None**, then **All**, then a suggested question | With nothing checked the header chip reads "No document selected" in amber and the suggestions are disabled; with all checked it reads "Searching all N documents", and the clicked question is asked as if typed |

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
    throttle=inngest.Throttle(limit=2, period=datetime.timedelta(minutes=1)),  # already set to 20/min
    rate_limit=inngest.RateLimit(limit=1, period=datetime.timedelta(hours=4), key="event.data.source_name"),
    concurrency=[inngest.Concurrency(limit=4)],  # already set: steps across all runs (ADR-0017)
)
```

Don't add a concurrency `key` to the ingest function: concurrency counts steps, so a key such as `event.data.source_name` with a low limit would also serialize the parallel batches of one run.

The argument names match the installed SDK (`inngest` 0.5.20). `Throttle` takes `limit=` in this version; older examples use `count=`.

### 6.3 Change the embedding model

1. Set `EMBED_MODEL` and `EMBED_DIM` in `config.py`. Check the new model with `RUN_OPENAI_TESTS=1 uv run pytest -m openai`.
2. Use a new collection (`QDRANT_COLLECTION=docs_small`) or delete `docs`: Qdrant rejects vectors of a different size. The re-index tool (§ 6.5) can't help here: it copies the stored embeddings, it doesn't recompute them.
3. Re-ingest every document.

### 6.4 Change the chat model or the prompt

`LLM_MODEL` in `config.py`; the prompt, `SYSTEM_PROMPT` and `ANSWER_FORMAT` in `backend/answer.py`. The model must support strict `json_schema` responses. A prompt change makes `test_user_prompt_snapshot` fail: update its expected string. Check T6–T8 afterwards.

### 6.5 Re-index the collection

Needed once on every installation created before 0.4.0 (its collection has no BM25 vectors and is searched dense only), and after any change to `backend/sparse.py` or to the `BM25_*` settings. No OpenAI call: the stored embeddings are copied ([ADR-0016](adr/0016-hybrid-search-bm25-rrf.md)).

```bash
./stop.sh && docker start qdrantRagDb                        # nothing may write during the copy
uv run python -m rag_application.backend.reindex --dry-run  # what the collection is now, and what would happen
uv run python -m rag_application.backend.reindex            # copy docs -> docs_v2, then docs becomes an alias of it
```

- The first time, `docs` is a plain collection: it's saved as a snapshot in `qdrant_backups/` (git-ignored; skip with `--no-backup`), deleted, and replaced by the alias `docs` → `docs_v2`.
- Later runs create `docs_v3`, switch the alias in one atomic call and delete `docs_v2` (keep it with `--keep-old`).
- If the point counts differ at the end (something wrote during the copy), the new collection is deleted and nothing is switched.
- Quantization only ([ADR-0018](adr/0018-quantization-threshold-dedup.md)): `uv run python -m rag_application.backend.reindex --quantize` turns on int8 quantization of the existing collection in place, without copying and without stopping the app. A collection created or copied since 0.4.0 is quantized already.
- To go back to the backup: `curl -X POST "http://localhost:6333/collections/docs_restored/snapshots/upload?priority=snapshot" -F "snapshot=@qdrant_backups/<file>.snapshot"`, then set `QDRANT_COLLECTION=docs_restored`. It's searched dense only, as before.

### 6.6 Change the search mode

`RAG_SEARCH_MODE=dense` (or `sparse`) in `.env`, then restart the backend. Compare the modes with the evaluation first: `run --search-mode dense` and `run --search-mode hybrid` ([§ 7.2](#72-commands)).

---

## 7. Evaluation

The test suite checks that the code does what it should; the evaluation measures **how well** the product answers. Run it before and after any change that can move answer quality: chunking, embeddings, search, prompt, model, top-k. Why it exists and how it was designed: [ADR-0015](adr/0015-offline-evaluation-suite.md), [optimization-analysis.md § 2](optimization-analysis.md#2-measure-first-retrieval-and-answer-evaluation).

### 7.1 What it measures

The golden set ([eval/golden_set.json](../eval/golden_set.json), version 2) has 128 questions about eight fictitious business documents in [eval/corpus/](../eval/corpus/), 43 pages in all: two contracts with the same structure and different numbers, two annual reports (2024 and 2025) with the same structure and different numbers, a product manual, a product administrator guide with error codes and tables, a travel policy and an information security policy with many similar deadlines. Each question lists the pages that answer it, with snippets copied from them, and a reference answer. Types: `fact`, `keyword` (contract numbers, error codes, part numbers), `paraphrase` (worded without the words of the page that answers it), `table` (a value read from a table row), `multi_page`, `multi_doc` and `unanswerable` (including near misses: the documents discuss the subject but don't give the answer). A question about a yearly figure names the year, because the two annual reports would otherwise both answer it.

A run indexes the corpus in its own collection (`eval_corpus`, recreated each time) with the product's chunking and embeddings, then asks every question through the same search, prompt and answer parsing as `RAG: Query PDF`, without Inngest.

| Group | Metric | Meaning |
|---|---|---|
| `retrieval` | `recall_at_1`, `recall_at_k`, `mrr`, `ndcg_at_k` | Whether the expected pages are among the retrieved passages, and how high. Relevance is by page, so the numbers stay comparable when chunking changes. |
| `answer` | `faithfulness`, `relevance`, `correctness` (0–1) | Scored by an LLM judge (`gpt-4o`, fixed rubric in `evaluation/judge.py`): claims supported by the passages; answers the question; agrees with the reference answer. |
| `evidence` | `located_rate` | Share of the model's quotes that the UI's highlighter finds in the PDF. |
| `refusal` | `correct_refusal_rate`, `false_refusal_rate` | Unanswerable questions answered with "not in the documents"; answerable ones wrongly refused. An answer counts as a refusal when it quotes nothing. |
| `latency_s`, `tokens` | p50 / p95 seconds; mean tokens | Retrieval and answer time per question; answer tokens; total judge tokens (evaluation cost only). |

### 7.2 Commands

Qdrant must be running and `.env` must hold a real `OPENAI_API_KEY`. A full run of the 128 questions takes a few minutes and costs about 0.60–0.70 US dollars, almost all for the judge (about 210,000 judge tokens); `--no-judge` costs a few cents.

| Command | What it does |
|---|---|
| `uv run python -m rag_application.evaluation validate` | Checks the golden set against the corpus. No network; also run by the unit tests. |
| `uv run python -m rag_application.evaluation run` | Full run; writes `eval/results/<date>-<git sha>[-dirty].json` and prints the summary. |
| `... run --no-judge` | Retrieval, evidence, refusal, latency only. |
| `... run --only msa-01,hx-02` | A few items, for quick checks while developing. |
| `... run --top-k 10` | Another top-k (the report records it; compare only runs with the same one). |
| `... run --search-mode dense` | Another search mode than `RAG_SEARCH_MODE` (`hybrid`, `dense`, `sparse`); recorded in the report. The eval collection is always created hybrid, so the modes compare on the same data. |
| `uv run python -m rag_application.evaluation compare A.json B.json` | Side-by-side table, with what got better or worse. |
| `uv run python -m rag_application.evaluation check [REPORT.json]` | Exit code 1 if a quality metric is worse than [eval/baseline.json](../eval/baseline.json) by more than its tolerance. |
| `RUN_EVAL=1 uv run pytest -m eval` | The same run as a test: fails on errors or on a regression against the baseline. |

Reports in `eval/results/` are git-ignored. Only the reviewed baseline is committed.

### 7.3 Baseline (version 0.3.0)

*Historical: measured on the first golden set (60 questions, 5 documents). The current baseline is in [§ 7.8](#78-golden-set-v2-and-its-baseline-050).*

Recorded on 2026-12-17 with `text-embedding-3-large`, `gpt-4o-mini`, chunks of 1000 tokens, top-k 5, judge `gpt-4o`. Two identical runs gave identical quality metrics.

| Metric | Value | Reading |
|---|---|---|
| `retrieval.recall_at_1` | 0.396 | The best passage is from the right page for only 4 questions in 10. |
| `retrieval.mrr` | 0.682 | The right page is usually 1st or 2nd, often 3rd. |
| `retrieval.ndcg_at_k` | 0.763 | |
| `retrieval.recall_at_k` | 1.000 | Saturated: the corpus has 19 chunks, so top 5 almost always includes the right page. |
| `answer.faithfulness` / `relevance` / `correctness` | 1.000 / 1.000 / 1.000 | Saturated on this set: once the right page is retrieved, `gpt-4o-mini` answers correctly. |
| `evidence.located_rate` | 1.000 | |
| `refusal.correct_refusal_rate` / `false_refusal_rate` | 1.000 / 0.000 | |
| `latency_s.retrieval_p50` / `answer_p50` | ~0.2 s / ~1.4 s | Embedding + search outside Inngest; one `gpt-4o-mini` call. |
| `tokens.answer_prompt_mean` | ~1515 | Five 1000-token passages, mostly. |

**What it tells us.** On this corpus the weak point is the **ranking** (`recall_at_1`, `mrr`), which is what hybrid search and reranking address ([optimization-analysis.md § 3](optimization-analysis.md#3-better-vector-search-and-retrieval-quality)). Saturated metrics can't show an improvement, only a regression: to measure answer quality and `recall_at_k`, the golden set has to grow, with more and longer documents (several chunks per page) and harder questions. Grow it before changing the chunking (§ 3.3 of the analysis), whose effects show only with many chunks.

### 7.4 Hybrid search against the baseline (0.4.0)

Measured on 2026-12-17 with `run --no-judge --search-mode hybrid` (same models, chunks and top-k as § 7.3), compared with the baseline by `compare`:

| Metric | Dense (baseline) | Hybrid | Change |
|---|---|---|---|
| `retrieval.recall_at_1` | 0.396 | 0.500 | +0.104 |
| `retrieval.mrr` | 0.682 | 0.758 | +0.075 |
| `retrieval.ndcg_at_k` | 0.763 | 0.820 | +0.058 |
| `retrieval.recall_at_k` | 1.000 | 1.000 | saturated |
| `evidence.located_rate`, refusal rates | 1.000 / 1.000 / 0.000 | 1.000 / 1.000 / 0.000 | none |
| `latency_s.retrieval_p50` / `answer_p50` | 0.191 s / 1.347 s | 0.210 s / 1.373 s | within noise |

MRR by question type: `keyword` 0.731 → 0.870, `fact` 0.651 → 0.711, `multi_doc` 0.611 → 0.778, `multi_page` 1.000 → 1.000. Of the 53 answerable questions, 14 rank the right page higher, 36 are unchanged and 3 rank it lower (`msa-10`, `hx-09`, `ar-01`). `check` reports no regression.

**Limits of this measurement.**
- The run had no judge, so answer quality wasn't scored. It was saturated at 1.000 in the baseline, and the right page is in the top 5 in both runs.
- On this small corpus, BM25 alone (`--search-mode sparse`) ranks even better than hybrid (MRR 0.814 in a local check), because most golden questions reuse the documents' words. Hybrid stays the default: it keeps the dense half for questions phrased differently from the text, which this golden set under-represents. Revisit the choice when the golden set grows (§ 7.3).
- The baseline isn't replaced: a new baseline needs two full runs with the judge (§ 7.5).

### 7.5 Changing the golden set or the corpus

1. Edit [eval/corpus/](../eval/corpus/) (pages separated by a line `--- page break ---`; a page must fit on one A4 page at 10 pt) or [eval/golden_set.json](../eval/golden_set.json).
2. A reference answer holds **only what the question asks for**: the judge treats anything else in it as required and marks answers that leave it out as incomplete.
3. Each snippet must be copied verbatim from the page it names. `validate` and `uv run pytest tests/unit/test_eval_dataset.py` check it, also in the generated PDF.
4. Any change to these files changes the report's `dataset_fingerprint`: earlier reports and the baseline are no longer comparable. Record a new baseline: run twice, check that the two runs agree, review the items with low scores (`items[].judgement.explanation` in the report), then copy the report to `eval/baseline.json` in the same commit.

The same applies to a change of the judge model or of its rubric (bump `JUDGE_RUBRIC_VERSION` in `evaluation/judge.py`).

### 7.6 When a change is accepted

A change to retrieval or answering is merged only if `check` reports no regression and the change improves at least one metric, or saves cost or latency with no regression. Put the `compare` table in the pull request. When the new numbers become the reference, replace `eval/baseline.json` in the same commit.

Two runs of the same code don't give exactly the same ranking: ties in RRF fusion and small variations in the OpenAI embeddings move recall@1 by up to about 0.08 on the current golden set (§ 7.7). Treat smaller differences in recall@1 and MRR as noise, or compare several runs.

### 7.7 Similarity threshold and quantization (0.4.0)

`run --no-judge` after [ADR-0018](adr/0018-quantization-threshold-dedup.md) (int8 quantization with rescoring, threshold 0.20, deduplication), against the hybrid run of § 7.4, and a second run with `--score-threshold 0`:

| Metric | Hybrid (§ 7.4) | Threshold 0.20 | Threshold 0 |
|---|---|---|---|
| recall@1 | 0.500 | 0.557 | 0.575 |
| recall@5 | 1.000 | 1.000 | 1.000 |
| MRR | 0.758 | 0.786 | 0.789 |
| nDCG@5 | 0.820 | 0.841 | — |
| correct / false refusals | 1.000 / 0.000 | 1.000 / 0.000 | — |
| answer prompt tokens (mean) | 1518 | 1415 | — |

- The gains in recall@1 and MRR are noise between runs. The run without the threshold moved them as much, and the threshold only removes passages: it doesn't reorder them.
- What the threshold does: unrelated passages are no longer sent. In 19 of the 60 questions the model received 2–4 passages instead of 5, and every relevant passage was kept. The prompt is 7 % shorter.
- Quantization can't be measured here: Qdrant searches a collection this small without the HNSW index. Offline, int8 without rescoring would change the top-5 order for 11 of the 60 questions, which is why rescoring is on.
- Calibration of the threshold: [ADR-0018](adr/0018-quantization-threshold-dedup.md#calibration-and-measurement).

### 7.8 Golden set v2 and its baseline (0.5.0)

The first golden set was saturated: `recall_at_k` and the three answer scores were 1.000, so no change could show an improvement in them (§ 7.3). Version 2 adds three longer documents (`Annual-Report-2025`, `Information-Security-Policy`, `Fleetsight-Administrator-Guide`: 25 pages) and 68 questions, mostly of the kinds the first set lacked: 16 `paraphrase`, 9 `table`, 7 `multi_doc` and 6 near-miss `unanswerable`. Three 2024 questions now name the year (`ar-07`, `ar-08`, `ar-10`), because the 2025 report answers them differently.

Baseline recorded on 2026-12-19 with the 0.4.0 retrieval (hybrid search, threshold 0.20, deduplication, int8 quantization), `gpt-4o-mini`, top-k 5, judge `gpt-4o`. A second run without the judge agreed (recall@1 0.578, MRR 0.770, identical recall@5 and refusals).

| Metric | Value | Reading |
|---|---|---|
| `retrieval.recall_at_1` / `mrr` / `ndcg_at_k` | 0.570 / 0.767 / 0.814 | Ranking is still the weak point. |
| `retrieval.recall_at_k` | 0.978 | No longer saturated: `par-03` (a paraphrase) finds no relevant page, and `md-04`, `md-07` and `md-08` find only one of their two documents. |
| `answer.faithfulness` / `relevance` / `correctness` | 0.983 / 0.983 / 0.965 | No longer saturated. |
| `refusal.correct_refusal_rate` / `false_refusal_rate` | 0.923 / 0.009 | `un-08` (Gridpulse revenue in 2024) is answered with the 2025 figure; `par-03` is refused because retrieval missed its page. |
| `evidence.located_rate` | 1.000 | |
| By type: recall@5 / correctness | `paraphrase` 0.938 / 0.875, `multi_doc` 0.850 / 0.800, the others 1.000 / 1.000 | The two kinds of question that reranking should help. |

Items with low scores, as reviewed: `par-03` (retrieval misses the page), `un-08` (2025 figure taken for 2024), `md-02` and `fs-16` (the model reasons wrongly from the right passage), `md-07` and `md-08` (one of the two documents missing). `md-04` scores 3 for correctness because its reference answer also gives the percentage (about 60 %), which the question doesn't explicitly ask for: a known strictness of that item, kept so that this baseline stays comparable.

### 7.9 Reranking (0.5.0)

`run --no-judge` with the local cross-encoder of [ADR-0020](adr/0020-local-cross-encoder-reranking.md), against the baseline of § 7.8 (recorded without reranking):

| Metric | Baseline | Reranker, 10 candidates (default) | Reranker, 20 candidates |
|---|---|---|---|
| recall@1 | 0.570 | 0.622 | 0.622 |
| MRR | 0.767 | 0.794 | 0.783 |
| nDCG@5 | 0.814 | 0.840 | 0.823 |
| recall@5 | 0.978 | 0.978 | 0.948 |
| false refusals | 0.009 | 0.017 | 0.035 |
| retrieval latency p50 / p95 | 0.19 / 0.25 s | 1.60 / 2.77 s | 2.49 / 3.96 s |

`check` reports no regression with 10 candidates. The gain is in `keyword`, `fact` and `multi_page` questions; `paraphrase`, `table` and `multi_doc` lose a little MRR. With 20 candidates the reranker prefers 2024 report pages to the right 2025 ones more often. Details and the offline comparison of three models: ADR-0020. The baseline isn't replaced: a judged run with reranking would be needed (§ 7.5).

Compare reranker settings with `--rerank-model`, `--rerank-candidates`, `--rerank-threshold`; `--rerank-model none` measures search alone.

---

## 8. Git workflow

- Branch from `main` for each change; keep commits focused, with an imperative subject line.
- Never commit `.env`, `qdrant_storage/`, `uploads/` or `__pycache__/` (already in `.gitignore`).
- Update docs and CHANGELOG in the same commit as the code.
- `uv run pytest` must pass before committing and merging.
