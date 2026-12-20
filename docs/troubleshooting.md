# Troubleshooting

Symptoms, causes and fixes, grouped by the component where the symptom shows up. When a workflow fails, the first place to look is the **Inngest dashboard → Runs** (http://localhost:8288): it shows which step failed and the full error.

---

## 1. Streamlit UI

| Symptom | Cause | Fix |
|---|---|---|
| "Can't reach the Inngest dev server at http://127.0.0.1:8288" | The Inngest dev server isn't running, or runs on another port. | Start it (README § 7, Terminal 2) and reload the page. On another port, set `INNGEST_DEV_URL`. |
| `ModuleNotFoundError: No module named 'rag_application'` | Dependencies not installed, or Streamlit run outside `uv`. | `uv sync`, then `uv run streamlit run src/rag_application/ui/app.py`. |
| Upload rejected as too large | Over 50 MB. | Raise `maxUploadSize` in `.streamlit/config.toml`. |
| "Couldn't get an answer: the run failed…" / "Some files could not be ingested" | The Inngest run failed after its retries. | Open the run in the Inngest dashboard and read the failing step's error; then see the sections below. |
| "no result after 120s (last status: not started)" | The dev server received the event but can't reach the backend. | Check that uvicorn is running and that the app is synced in **Apps**. |
| "no result after …s (last status: Running)" | A slow step: large PDF, or OpenAI slow or rate-limited. | Wait and check the run in the dashboard. The UI gives up but the run keeps going. |
| Ingest finishes with **0 chunks** | The PDF has no text layer (scanned images). | Use a text-based PDF; OCR isn't supported yet. |
| Source shows "(file not found, no preview)" | The PDF isn't in `uploads/<doc_id>/` (ingested from another path or by hand, deleted, replaced by a newer version, or UI started from another folder). For points ingested by 0.1.0, the old `uploads/<name>` was removed when that name was replaced. | Start Streamlit from the project root, or upload the file again through the UI. |
| The same file appears twice under **Sources** (`report.pdf · 3f2a9c` and `report.pdf · old`) | Points ingested by 0.1.0 (no `doc_id`) sit next to the new ones, because the file was re-uploaded with *Replace* off. | Upload it again with *Replace documents with the same name* on, or start clean (delete the `docs` collection and `uploads/`). |
| Two different `report.pdf` are listed under **Sources** | Expected when two different files with the same name were ingested with *Replace* off. The short code is the start of each file's hash. | To keep only one, upload it again with *Replace* on. |
| "Different files with the same name in this upload" | *Replace* is on and the selection has two different files with the same name: the last one would remove the others. | Turn *Replace* off to keep them all, or upload them one at a time. |
| Status "no text found (scanned PDF?) … The previous version was removed." | A PDF without a text layer was ingested with *Replace* on: its earlier version was deleted and nothing new was stored. | Ingest a text-based version of the file. |
| "N highlight(s) couldn't be located in the PDF" | The quote was paraphrased or the page has no text layer. | Expected occasionally; the text that wasn't located is shown under the warning. |
| "Couldn't load the library" in the sidebar | The `RAG: List documents` run failed (often Qdrant is down) or the backend isn't synced. | Check the run in the Inngest dashboard, start Qdrant, then click **↻**. Meanwhile questions search every document. |
| A document is missing from the library | It was ingested after the list was loaded (another tab, the dashboard). | Click **↻**. |
| The chat box is greyed out: "Select at least one document" | Every document is unchecked in the library. | Check at least one, or click **All**. |
| A library entry can't be opened | Its PDF isn't in `uploads/` (ingested from another path, or deleted). | Upload the file again through the UI. |
| An answer lists fewer files than expected, or "No source quoted" | Only the files the model quoted are listed; the others were retrieved as context but not used. | Expected. The full list of retrieved passages is in the `embed-and-search` output of the run in the Inngest dashboard. |

---

## 2. FastAPI backend (uvicorn)

| Symptom | Cause | Fix |
|---|---|---|
| `Error loading ASGI app. Could not import module "rag_application.main"` | Old command from before the refactor. | Use `rag_application.backend.main:app`. |
| `ModuleNotFoundError: main` | Used `main:app`. | Use the full module path above. |
| `curl :8010/api/inngest` can't connect | uvicorn isn't running or crashed at import. | Read the traceback in Terminal 1. |
| `openai.OpenAIError: The api_key client option must be set` in a run's `embed-and-*` step | `OPENAI_API_KEY` missing. The OpenAI client is created at the first embedding, so uvicorn starts without the key and the error shows up in the Inngest run. | Add it to `.env` in the project root and restart uvicorn. |
| `start.sh` stops at "Preparing the reranker model", or a run fails in step `rerank` | The model couldn't be downloaded (no network, Hugging Face unreachable) or `RAG_RERANK_MODEL` names an unknown or non-commercial model. | Check the network and run `uv run python -m rag_application.backend.rerank` to see the error; or set `RAG_RERANK_MODEL=none` in `.env` to answer without reranking. |
| Questions take 1–3 s longer than before 0.5.0 | The reranker runs on the CPU ([ADR-0020](adr/0020-local-cross-encoder-reranking.md)). | Expected. Fewer candidates (`RAG_RERANK_CANDIDATES`) are faster; `RAG_RERANK_MODEL=none` turns it off. |
| `[Errno 48] Address already in use` | Another process uses port 8010. | Stop it (`lsof -i :8010`) or run uvicorn with `--port 8011` and change the Inngest `-u` URL. |

---

## 3. Inngest

| Symptom | Cause | Fix |
|---|---|---|
| **Apps** shows `url_not_found` and 0 functions | Dev server started with `-u http://127.0.0.1:8010` (missing `/api/inngest`). | Restart it with `-u http://127.0.0.1:8010/api/inngest`. |
| A new or renamed function doesn't appear | Not in the `serve(...)` list, or the app wasn't re-synced. | Add it to the list, then **Sync** the app or restart the dev server. |
| Runs stay **Queued** | The backend is down. | Start uvicorn; queued runs start automatically. |
| Step `load-and-chunk` fails with `FileNotFoundError` | `pdf_path` doesn't exist on the backend machine (often a relative path sent by hand). | Send an absolute path. |
| Step `llm-answer` fails with 401 | Invalid or missing key passed to the adapter. | Fix `OPENAI_API_KEY` and restart uvicorn. |
| A step `embed-and-upsert-N` fails with a 429 (rate limit) | Large PDF or many uploads at once exceed the OpenAI tokens-per-minute limit. | Nothing: Inngest retries only that batch, with backoff. If it keeps failing, lower `EMBED_BATCH_SIZE` or ingest fewer files at once. |
| A step `embed-and-upsert-N` fails with `NonRetriableError: … changed during ingestion` | The PDF at `pdf_path` was modified while it was being ingested (for example a file outside `uploads/` sent by hand). | Ingest it again once the file has stopped changing. |
| A document is missing from answers after a failed ingestion | Not expected since 0.4.0: the old version stays until the new one is activated (ADR-0017). If the document was new, nothing of it is searchable. | Check the run's error in Inngest and ingest the file again. |
| Ingest run output has `"superseded": true` | Another upload of the same document or name, started later, finished first and was kept (ADR-0017). | Nothing to do; ingest again if the earlier upload was the one you wanted. |
| A second ingestion of the same name stays **Queued** | Expected: only one ingestion per `source_name` runs at a time. | Nothing: it starts when the first one ends. |
| The UI says *no result after 1800s* for a very large PDF | The run is still going: the UI stops waiting, the run doesn't. | Follow the run in the Inngest dashboard; the chunks are stored when it completes. |
| `npx: command not found` | Node.js not installed. | Install Node.js LTS. |

---

## 4. Qdrant

| Symptom | Cause | Fix |
|---|---|---|
| `ResponseHandlingException` / connection refused on `localhost:6333` | The container isn't running. | `docker start qdrantRagDb`. |
| Warning `collection 'docs' has no BM25 vectors: searching dense only` | The collection was created before hybrid search (0.4.0). Everything works, without the keyword half. | Re-index it once ([development.md § 6.5](development.md#65-re-index-the-collection)). |
| Re-index stops with `point counts differ … Nothing was switched` | Something wrote to the collection during the copy (the backend was running). | Stop the backend (`./stop.sh`, then `docker start qdrantRagDb`) and run it again. The original collection is untouched. |
| `Wrong input: Not existing vector name error: dense` | Code that names the `dense` vector on a collection from before 0.4.0. | Re-index the collection. |
| A search by an exact code (contract number, part number) doesn't find the right chunk | `RAG_SEARCH_MODE=dense`, or a collection not yet re-indexed. | Check the mode in `.env` and the warning above. |
| `Wrong input: Vector dimension error: expected dim: 3072, got 1536` | The embedding model doesn't match the collection. | Use `text-embedding-3-large`, or a new collection ([development.md § 6.3](development.md#63-change-the-embedding-model)). |
| `Unable to parse UUID` | A point ID that isn't an integer or UUID. | Use `point_id(doc_id, i)` from `backend/vector_db.py`. |
| `AttributeError: 'QdrantClient' object has no attribute 'search'` | Code written for an older `qdrant-client`, which had `search`. | Use `query_points(..., query=vector).points` ([qdrant.md § 3.7](technologies/qdrant.md#37-changes-from-earlier-qdrant-client-versions)). |
| Answers say the documents don't contain the answer, for anything | Empty collection (wiped data or new `QDRANT_COLLECTION`). | Check the point count in the Qdrant dashboard; re-ingest. |
| Old content still appears after re-ingesting a shorter version of a file | Leftover chunks beyond the new chunk count ([known-issues.md](known-issues.md)). | Delete the collection and re-ingest. |

---

## 5. Docker

| Symptom | Cause | Fix |
|---|---|---|
| `zsh: command not found: docker` | The CLI isn't on the PATH. | Open Docker Desktop once and a new terminal, or `source ~/.zprofile`, or add `export PATH="$HOME/.docker/bin:$PATH"` to `~/.zshrc`. |
| `Cannot connect to the Docker daemon` | Docker Desktop isn't running. | Open it and wait for the engine to start. |
| `Conflict. The container name "/qdrantRagDb" is already in use` | `docker run` was run a second time. | `docker start qdrantRagDb`, or `docker rm -f qdrantRagDb` first. |
| `Bind for 0.0.0.0:6333 failed: port is already allocated` | Port 6333 is in use. | Stop the other container, or map another port (`-p 6335:6333`) and set `QDRANT_URL=http://localhost:6335`. |
| Data lost after recreating the container | It was created without the volume. | Recreate it with `-v "./qdrant_storage:/qdrant/storage"`. |

More detail on each technology: [Inngest](technologies/inngest.md) · [Qdrant](technologies/qdrant.md) · [Docker](technologies/docker.md) · [Streamlit UI](technologies/streamlit.md).

---

## 6. Tests

| Symptom | Cause | Fix |
|---|---|---|
| `SKIPPED … Qdrant not reachable at http://localhost:6333` | Qdrant isn't running; integration tests are skipped, not failed. | `docker start qdrantRagDb`, or point `QDRANT_TEST_URL` at another Qdrant. |
| `SocketBlockedError: A test tried to use socket…` | A unit test reached the network. Sockets are blocked except for `integration` tests (localhost only). | Fake the call (`fake_openai`, `monkeypatch` on `requests.get`), or mark the test `integration` if it needs a local server. |
| `SKIPPED … calls the real OpenAI API` | Paid tests run only on request. | `RUN_OPENAI_TESTS=1 uv run pytest -m openai`, with a real key in `.env`. |
| `SKIPPED … paid evaluation suite` | The evaluation runs only on request. | `RUN_EVAL=1 uv run pytest -m eval`, or `uv run python -m rag_application.evaluation run` ([development.md § 7](development.md#7-evaluation)). |
| `test_golden_set_is_consistent` fails | A snippet in `eval/golden_set.json` isn't on the page it names, or the corpus changed. | Run `uv run python -m rag_application.evaluation validate` and fix the item it names. |
| The eval test fails with `dataset_fingerprint differs` | The corpus, golden set or judge changed since the baseline. | Record a new baseline ([development.md § 7.5](development.md#75-changing-the-golden-set-or-the-corpus)). |
| `test_user_prompt_snapshot` fails | The prompt in `backend/answer.py` changed. | If the change is intended, update the expected string in the test. |
| `test_point_id_known_value` fails | The point ID formula changed: documents already stored would get new IDs on re-ingestion. | Revert, or plan a migration (delete and re-ingest every document). |
| Leftover `test_*` collections in the Qdrant dashboard | A test run was killed before its cleanup. | They are deleted at the start of the next run that reaches Qdrant; or delete them from the dashboard. |
