# Changelog

All notable changes to this project are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- **Large PDFs** (KI-2): ingestion no longer sends all chunks in one OpenAI request and one Qdrant request. Chunks are processed in batches of `EMBED_BATCH_SIZE` (100), one Inngest step `embed-and-upsert-N` per batch, so a failed batch is retried alone ([ADR-0010](docs/adr/0010-batched-ingestion-steps.md)).

### Changed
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
