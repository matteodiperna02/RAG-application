# Changelog

All notable changes to this project are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.5.0] - 2026-12-20

### Added
- **License: AGPL-3.0-or-later** ([ADR-0019](docs/adr/0019-agpl-license.md)): `LICENSE` with the full text, `license` and `license-files` in `pyproject.toml`. This covers the use of PyMuPDF (AGPL) in a hosted service. Solves KI-15 and closes plan item 0.6.
- The sidebar footer links to the source code (*Source code · AGPL-3.0*); new setting `RAG_SOURCE_URL`.
- `tests/unit/test_dependency_licenses.py`: fails if an installed package has a license incompatible with the AGPL, or declares none and hasn't been reviewed.
- **Reranking with a local cross-encoder** ([ADR-0020](docs/adr/0020-local-cross-encoder-reranking.md), plan item 1.4): search returns `RAG_RERANK_CANDIDATES` (10) passages and `BAAI/bge-reranker-v2-m3-int8`, run on the CPU by fastembed, keeps the best `top_k`, in a new Inngest step `rerank`. On golden set v2: recall@1 0.570 → 0.622, MRR 0.767 → 0.794, nDCG@5 0.814 → 0.840, recall@5 unchanged, about +1.4 s per question; `check` reports no regression. 20 candidates measured worse.
- `backend/rerank.py`: model loaded once per process (in the background at backend startup), relevance 0–1 as `rerank_score` on every citation, optional `RAG_RERANK_THRESHOLD` (off), refuses unknown models and models whose license forbids commercial use; `python -m rag_application.backend.rerank` downloads the model, and `start.sh` runs it. Settings `RAG_RERANK_MODEL` (`none` turns reranking off), `RAG_RERANK_CANDIDATES`, `RAG_RERANK_THRESHOLD`, `RAG_MODELS_DIR` (`models/`, git-ignored).
- Evaluation: `run --rerank-model`, `--rerank-candidates`, `--rerank-threshold`; reports record the reranker and its latency.
- New dependency `fastembed` (Apache-2.0); `py-rust-stemmers` (MIT, no license metadata) added to the reviewed licenses.
- [Plans for 1.0.0](docs/plans/1.0.0-reusable-rag-api.md): the RAG as a reusable API, in four versions (0.6.0 core service, 0.7.0 public API, 0.8.0 deployment and clients, 1.0.0 hardening).
- **Golden set version 2** (plan item 1.1b, [docs/development.md § 7.8](docs/development.md#78-golden-set-v2-and-its-baseline-050)): three new corpus documents (`Annual-Report-2025`, `Information-Security-Policy`, `Fleetsight-Administrator-Guide`) and 68 new questions, 128 in all; new item types `paraphrase` and `table`.

### Changed
- `eval/baseline.json` replaced by a baseline on golden set version 2 with the 0.4.0 retrieval: recall@1 0.570, MRR 0.767, recall@5 0.978, correctness 0.965, correct refusals 0.923. Reports made on the first golden set are no longer comparable with it (different `dataset_fingerprint`).
- Golden set: questions `ar-07`, `ar-08` and `ar-10` name the year 2024, which the 2025 report made necessary.
- `RAGCitation` has a new field `rerank_score` (`None` without reranking); citations are ordered by it when reranking is on.

## [0.4.0] - 2026-12-19

### Added
- **Similarity threshold and deduplication** ([ADR-0018](docs/adr/0018-quantization-threshold-dedup.md)): passages with a cosine similarity to the question below `SCORE_THRESHOLD` (0.20, `RAG_SCORE_THRESHOLD`) aren't sent to the model, and neither are duplicates of a better-ranked passage (≥ 0.8 word overlap). On the golden set every relevant passage is kept, 60 % of the others are dropped, and the answer prompt is 7 % shorter, with no regression.
- **int8 quantization** of the dense vectors, originals on disk, rescoring with 2× oversampling: 4× less RAM. New collections are quantized; `reindex --quantize` updates an existing one in place.
- Evaluation: `run --score-threshold`; reports record the threshold, deduplication and quantization settings.
- **Store-then-switch ingestion** ([ADR-0017](docs/adr/0017-parallel-store-then-switch-ingestion.md)): new points are stored with `ingest_id`, `ingested_at` and `active: false`, and a final step `activate` makes them searchable and deletes the version they replace in one Qdrant batch request. Searches, scoped searches and the library skip inactive points. If two ingestions of the same document or name overlap, the one started last is kept (`superseded` in the output of the other). Solves KI-12.
- **Parallel ingestion batches:** the `embed-and-upsert-N` steps run together (`ctx.group.parallel`), at most `INGEST_PARALLEL_STEPS` (4) at a time across all ingestions.
- `backend/chunk_store.py`: `load-and-chunk` writes the chunks to `chunks/<doc_id>.json` (`RAG_CHUNKS_DIR`); batches read their slice from it instead of an in-process cache, and a re-ingestion of the same file skips parsing.
- **Flow control** (KI-8): ingestions throttled to `INGEST_THROTTLE_PER_MINUTE` (20) per minute, questions limited to `QUERY_CONCURRENCY` (10) at a time.
- **CI:** `.github/workflows/tests.yml` runs `pytest` on every push and pull request, with a Qdrant service container for the integration tests.
- Failure handler `RAG: Ingest PDF-failure` (removes a failed run's inactive points) and daily cron function `RAG: Clean up ingestions` (removes inactive points older than `STALE_INGEST_HOURS`).
- **Hybrid search** ([ADR-0016](docs/adr/0016-hybrid-search-bm25-rrf.md)): each chunk is stored with a BM25 sparse vector (`bm25`, IDF computed by Qdrant) next to its embedding (`dense`). Questions are searched both ways and the rankings are fused with Reciprocal Rank Fusion, in one Qdrant request that keeps the scope filter. `RAG_SEARCH_MODE` selects `hybrid` (default), `dense` or `sparse`. On the golden set, against the dense baseline: recall@1 0.396 → 0.500, MRR 0.682 → 0.758, nDCG@5 0.763 → 0.820, no regression ([docs/development.md § 7.4](docs/development.md#74-hybrid-search-against-the-baseline-040)).
- `backend/sparse.py`: local BM25 encoder (English stop words, Snowball stemming, codes such as `MSA-2024-0117` kept whole); new dependency `snowballstemmer`.
- `python -m rag_application.backend.reindex`: copies a collection into `<name>_vN` with the current schema, reusing the stored embeddings (no OpenAI calls), checks the point counts and points the alias `<name>` at it; the first time it saves a snapshot to `qdrant_backups/`.
- Evaluation: `run --search-mode`; reports record the search mode and the BM25 settings.
- **Offline evaluation** ([ADR-0015](docs/adr/0015-offline-evaluation-suite.md), [docs/development.md § 7](docs/development.md#7-evaluation)): package `rag_application.evaluation` with a CLI (`run`, `compare`, `check`, `validate`); a fictitious five-document corpus and a 60-question golden set in `eval/`; metrics for retrieval (recall@1, recall@k, MRR, nDCG by page), answers (faithfulness, relevance, correctness from an LLM judge), evidence location, refusals, latency and tokens; JSON reports in `eval/results/` (git-ignored) and the 0.3.0 baseline in `eval/baseline.json`.
- Pytest marker `eval` (paid, enabled by `RUN_EVAL=1`); settings `RAG_EVAL_COLLECTION`, `RAG_EVAL_JUDGE_MODEL`, `EVAL_TOP_K`.
- [docs/optimization-analysis.md](docs/optimization-analysis.md): what can be optimized (retrieval quality, ingestion, latency, cost, cloud and multi-tenant architecture, security, licensing) and how, with a prioritized plan.

### Changed
- **UI/UX** (guidelines of the UI/UX Pro Max skill, now in `.claude/skills/ui-ux-pro-max/`): header with a scope chip (*Searching K of N documents*, amber when nothing can be searched); empty state with numbered steps and three suggested questions (`st.pills`); sources shown as outlined chips with a PDF icon; Material icons replace emoji (page, drawer, toast); the backend-offline screen has a **Try again** button; **Clear chat** asks for confirmation; `:focus-visible` rings on the custom-styled buttons, small text at ≥ 0.8 rem with higher opacity, and transitions and blur turned off under `prefers-reduced-motion`.
- **Ingest steps:** `load-and-chunk`, `embed-and-upsert-1…N` (parallel), `activate`. The `delete-old` step and `RAGDeleteResult` are removed; `RAGActivateResult` and `RAGCleanupResult` are new; `RAGIngestPlan` gains `ingest_id` and `ingested_at`; the run output gains `superseded`.
- **Point IDs** of ingested chunks are `uuid5("<doc_id>:<i>:<ingest_id>")`; the evaluation keeps `uuid5("<doc_id>:<i>")`. New payload indexes: `ingest_id`, `active`, `ingested_at` (created at start on existing collections).
- The ingest function no longer limits concurrency per `source_name`: concurrency counts steps, so that key would have serialized a run's own batches.
- **One `QdrantStorage` per backend process** (`main.storage()`), instead of a new client and two or three collection checks in every step. Restart the backend after a re-index that changes the schema.
- `load_and_chunk_pdf_cached` is removed; batches no longer hash the PDF again.
- **Backend port 8000 → 8010**, so the app can run next to other projects that use 8000. `start.sh`, `stop.sh`, the UI's start hint and the docs use `--port 8010` and `-u http://127.0.0.1:8010/api/inngest`. If you start the backend by hand, add `--port 8010` to the uvicorn command.
- **Collection schema:** new collections have two named vectors, `dense` and `bm25`. Collections from earlier versions keep working, searched dense only, until re-indexed. `QdrantStorage.upsert` computes the BM25 vector from the payload text; `QdrantStorage.search` takes `query_text` and `mode`.
- `backend/answer.llm_request_body()` and `backend/vector_db.chunk_payload()` hold the LLM request and the chunk payload, previously written inline in the Inngest functions, so the evaluation uses exactly the same ones. Behaviour is unchanged.
- Documentation describes the product as a SaaS whose current release is the single-tenant core; references to the external tutorial and its transcript (`docs/reference/transcription.md`, removed) are gone, and examples no longer use personal paths.

### Fixed
- Paid tests (`RUN_OPENAI_TESTS=1`, `RUN_EVAL=1`) were skipped when the key was only in `.env`, contrary to their documentation: `tests/conftest.py` now reads it from `.env` too, without loading `.env` into the environment.

## [0.3.0] - 2026-12-13

### Added
- **Document library** in the sidebar: every document stored in Qdrant, from all sessions, with its chunk count. Click a name to read the document in the preview drawer; uncheck documents to leave them out of questions (**All** / **None**, **↻** to reload). Replaces the "Ingested this session" list. Part of KI-7 ([ADR-0013](docs/adr/0013-document-library-and-scoped-questions.md)).
- **Questions about selected documents:** optional `doc_ids` and `legacy_sources` on `rag/query_pdf_ai`, applied as a Qdrant filter inside the search, so `top_k` comes from the selected documents.
- `start.sh`: starts Qdrant, backend, Inngest and UI with one command, with prerequisite checks, logs in `logs/` and a clean stop on `Ctrl+C`.
- Inngest function `RAG: List documents` (event `rag/list_documents`, step `list-documents`); `QdrantStorage.list_documents()`; `vector_db.scope_filter()`; `search(..., query_filter)`; models `RAGDocument`, `RAGDocumentList`; `rag_client.list_documents()`; `ui/library.py`; `sources.quoted_groups()`.

### Changed
- **Sources list only the documents the model quoted.** Documents that were retrieved but not quoted are no longer listed under an answer (no more *"retrieved, not quoted"*); the caption still counts the passages retrieved, and the run output is unchanged.
- Demo screenshots ([docs/demo.md](docs/demo.md)) retaken with 0.3.0 in the light theme, with new ones for ingestion, scoped questions and the library preview; the Inngest dashboard screenshots are unchanged.
- `/api/inngest` reports 3 functions.
- **Sidebar redesign:** a brand header and three collapsible sections, **Add documents**, **Library** and **Retrieval** (was "Settings"), styled as cards; library rows with icons, chunk-count badges and a search box from 6 documents; a footer with the backend status and **Clear chat**. The sidebar has a fixed width (340 px): it can be collapsed but no longer resized. *Replace documents with the same name* is a toggle. Long file names in the library are cut with an ellipsis.
- **Light and dark theme** with an indigo accent in `.streamlit/config.toml` (`[theme.light]`, `[theme.dark]`): choose Light, Dark or System (default) in the ⋮ menu at the top right. The sidebar styles use semi-transparent colours, so they work with both.

### Fixed
- **Slow page loads and answers:** the UI read run results from the dev server's REST API, which lists a run only ~15 s after it ends, so every page load (library), question and ingestion waited ~15 s more than needed. Results are now read from the dev server's GraphQL API every 0.2 s, with the REST API as fallback: the library loads in ~0.4 s instead of ~15 s ([ADR-0014](docs/adr/0014-poll-runs-through-graphql.md)).

## [0.2.0] - 2026-12-13

A stable core for the product's later features: automated tests (KI-10), batched ingestion for large PDFs (KI-2) and reliable document identity (KI-1, KI-4).

### Fixed
- A boolean `passage` in the model's evidence (`true`) was read as passage 1; it is now ignored.
- An `evidence` value that isn't a list, or an evidence entry that isn't an object, no longer makes the query function fail; it is ignored.
- **Large PDFs** (KI-2): ingestion no longer sends all chunks in one OpenAI request and one Qdrant request. Chunks are processed in batches of `EMBED_BATCH_SIZE` (100), one Inngest step `embed-and-upsert-N` per batch, so a failed batch is retried alone ([ADR-0010](docs/adr/0010-batched-ingestion-steps.md)).
- **Stale chunks after re-ingestion** (KI-1): a new step `delete-old` removes a document's earlier points before the new ones are stored, so a shorter version (or a smaller `CHUNK_SIZE`) leaves no outdated passages ([ADR-0012](docs/adr/0012-content-hash-document-identity.md)).
- **Same-name files overwriting each other** (KI-4): a document is identified by the SHA-256 of its bytes (`doc_id`), not by its name. Two different `report.pdf` can coexist, both in Qdrant and in `uploads/`, and are listed apart under **Sources**.

### Changed
- `backend/answer.py` (new) holds `ANSWER_FORMAT`, the system prompt, `build_user_prompt`, `parse_answer` and `attach_quotes`, moved out of `backend/main.py` without changing the prompt.
- `backend/vector_db.py` has `point_id(...)`, used by the ingest function; a test pins the formula.
- **Point IDs come from the content hash:** `point_id(doc_id, i)` instead of the file name. Documents ingested by 0.1.0 get new IDs when they're re-ingested; with *Replace* on, their old points are removed. To start clean, delete the `docs` collection in the Qdrant dashboard and `uploads/`, then re-ingest your PDFs.
- **Event `rag/ingest_pdf`:** the display name is `source_name` (`source_id` is still accepted as an alias); without either it defaults to the PDF's file name instead of its full path. New optional field `replace` (default `true`).
- **Ingest run output** is now `{"doc_id", "source_name", "ingested", "deleted"}` (`ingested` is unchanged). `rag_client.ingest_pdf(path, source_name, replace)` returns this dict instead of the chunk count.
- **Uploads layout:** `uploads/<doc_id>/<file name>` instead of `uploads/<file name>`. Previews of old points still open the old path.
- `sources` in the query output is sorted; each citation has `doc_id` (`None` for 0.1.0 points).
- `RAGIngestPlan` has `doc_id`, `source_name` and `replace` instead of `source_id` and `file_hash`.
- The OpenAI client in `backend/data_loader.py` is created on first use (`openai_client()`). Importing the backend no longer needs `OPENAI_API_KEY`; a missing key now fails the first embedding step in Inngest instead of uvicorn's start.
- `find_source_file` and `evidence_snippets` moved from `ui/app.py` to `ui/sources.py` (no Streamlit code), so they can be tested.
- [docs/interfaces.md](docs/interfaces.md): the UI waits up to 1800 s for an ingestion (was wrongly listed as 300 s).
- **PDF preview:** clicking a source opens a resizable drawer on the right instead of a full-screen dialog, with the app behind it blurred. The **Evidence** view shows one evidence at a time with previous/next buttons and a list (no tabs, no *Show the full page*); the **Whole document** view is page by page (rendered with PyMuPDF), not a scrolling `st.pdf` viewer. A toolbar holds the navigation, a zoom from 100 % to 275 % and a download icon. The drawer fits the viewport; only the image area scrolls.
- `evidence.find_evidence` no longer renders images: `EvidencePage` holds the matched word `boxes` (instead of `zoom_pngs` and `page_png`), and `render_crop` / `render_page` render at any scale. `ZOOM_SCALE` is removed.
- The ingest step `embed-and-upsert` is replaced by `embed-and-upsert-1` … `embed-and-upsert-N`; `load-and-chunk` returns a `RAGIngestPlan` (counts and file hash) instead of the chunk texts. The run output `{"ingested": N}` is unchanged.
- The UI waits up to 30 minutes for an ingestion (was 5).
- **Project layout:** single package `src/rag_application/` with `backend/` and `ui/` subpackages; the `frontend/` folder is gone ([ADR-0009](docs/adr/0009-single-package-src-layout.md)). New start commands:
  - `uv run uvicorn rag_application.backend.main:app --reload`
  - `uv run streamlit run src/rag_application/ui/app.py`
- Settings centralized in `src/rag_application/config.py`, with optional overrides `QDRANT_URL`, `QDRANT_COLLECTION`, `INNGEST_DEV_URL` and `RAG_UPLOADS_DIR`. Default values are unchanged.
- The query function builds its output with `RAGQueryResult`; the output format is unchanged.
- Documentation rewritten: architecture, interfaces, configuration, development guide, troubleshooting, known issues, ADRs, Streamlit UI guide.

### Removed
- The `rag-application` console script, which crashed on start.
- Unused `datetime` import in the backend.

### Added
- **Replace documents with the same name** checkbox in the sidebar (on by default). Off: a file named like a stored document is added next to it. An upload with two different files of the same name is refused while it's on.
- Ingest step `delete-old`; Inngest concurrency `limit=1` per `source_name`; payload fields `doc_id` and `chunk_index`; keyword payload indexes on `doc_id` and `source`; `QdrantStorage.count()` and `.delete()`; `vector_db.stale_points_filter()`; `ui/uploads.py`; `ui/sources.group_citations()`; models `RAGDeleteResult` and `RAGIngestResult`.
- `tests/integration/test_document_identity.py`: KI-1 and KI-4 reproduced end to end on a real Qdrant collection.
- **Automated tests** (KI-10, roadmap 0.2.0 item 1): `uv run pytest` runs about 210 tests in a few seconds ([docs/development.md § 4](docs/development.md#4-tests), [ADR-0011](docs/adr/0011-testing-strategy.md)).
  - Unit tests, which run with sockets blocked: evidence matching, answer parsing and prompt, chunking, embeddings batching, point IDs, the UI client's polling, Pydantic models, UI source helpers, and both Inngest functions through the SDK's mocked runner.
  - Integration tests for `QdrantStorage` on a temporary Qdrant collection; skipped when Qdrant isn't running.
  - A smoke test of `/api/inngest`.
  - An opt-in paid end-to-end test (`RUN_OPENAI_TESTS=1 uv run pytest -m openai`).
  - Baseline coverage: 100 % of the package except `ui/app.py`.
- Dev dependency group: `pytest`, `pytest-socket`, `pytest-cov`, `httpx`; pytest and coverage settings in `pyproject.toml`.
- Test-only environment variables `QDRANT_TEST_URL` and `RUN_OPENAI_TESTS` ([docs/configuration.md](docs/configuration.md)).
- Implementation plans: [docs/plans/0.2.0-automated-tests.md](docs/plans/0.2.0-automated-tests.md), [docs/plans/0.2.0-document-identity.md](docs/plans/0.2.0-document-identity.md).
- Demo walkthrough with screenshots ([docs/demo.md](docs/demo.md)), shown in the README.
- README: current version and the roadmap to `0.2.0` (tests, batched embeddings, reliable document identity).
- `.env.example` template; the setup step now copies it to `.env`.
- [docs/future-features.md](docs/future-features.md): ideas for later implementations, starting with voice questions.

## [0.1.0] - 2026-12-08

### Added
- Streamlit UI: multi-file PDF upload, chat, adjustable top-k, source list with pages, evidence preview with highlighted, zoomed quotes and an embedded PDF viewer.
- Page number stored with every chunk.
- Structured LLM answer (JSON schema) with verbatim evidence quotes attached to their passages.
- Query workflow `rag/query_pdf_ai`: question embedding, Qdrant search, `gpt-4o-mini` through `step.ai.infer`.
- Ingest workflow `rag/ingest_pdf`: PDF loading and chunking with LlamaIndex, OpenAI embeddings, Qdrant upsert with deterministic IDs.
- `QdrantStorage` class on a Qdrant Docker container.
- FastAPI app serving Inngest functions; Inngest dev server setup.
- uv project with dependencies.
