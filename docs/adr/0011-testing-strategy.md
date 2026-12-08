# 0011. Automated tests: pytest, three levels, no network by default

- **Status:** Accepted
- **Date:** 2026-12-08

## Context
Until 0.1.0 the only check was the manual test plan (KI-10). Every change to chunking, retrieval, the prompt or the evidence matching could silently break the pipeline. Before the repository can be the base for other RAG projects (roadmap 0.2.0), it needs a suite that:

- runs with one command and no setup beyond `uv sync`, on a machine without an OpenAI key;
- never spends money or depends on the internet by accident;
- also checks the real Qdrant, whose limits and validation matter (ADR-0010).

Some code couldn't be tested as written: the OpenAI client was created at import time, and the prompt, answer parsing and point IDs were written inline inside the Inngest functions.

## Decision
- **pytest**, with the dev dependency group `pytest`, `pytest-socket`, `pytest-cov`, `httpx`, configured in `pyproject.toml`.
- **Three levels plus one opt-in:**
  - *unit* (`tests/unit/`): no network and no servers, which covers evidence matching, answer parsing, chunking, embeddings batching, point IDs, the UI client's polling, the Pydantic models, and both Inngest functions through the SDK's mocked runner (`inngest.experimental.mocked`);
  - *integration* (`tests/integration/`, marker `integration`): `QdrantStorage` against a real Qdrant, on a temporary `test_<random>` collection with 4-dimensional vectors, deleted afterwards. These tests are skipped, not failed, when Qdrant isn't reachable;
  - *smoke* (`tests/smoke/`): `GET /api/inngest` through FastAPI's in-process `TestClient`;
  - *e2e* (marker `openai`): real embeddings, run only with `RUN_OPENAI_TESTS=1`.
- **Sockets are blocked by default** (`--disable-socket`). Integration tests may connect to localhost only.
- **The developer's `.env` is neutralized:** `tests/conftest.py` sets a fake `OPENAI_API_KEY` and a throwaway `QDRANT_COLLECTION` before any project import.
- **Test PDFs are generated** with PyMuPDF inside the tests (`tests/pdf_factory.py`), not committed as binary files.
- **Code is refactored to be testable, without changing behaviour:**
  - `openai_client()` is created lazily;
  - `backend/answer.py` holds the schema, prompt and parsing;
  - `vector_db.point_id()`;
  - `ui/sources.py` holds the UI's pure helpers.
- **Some tests guard decisions on purpose:** a known point ID (ADR-0004) and an exact prompt snapshot.

## Consequences
- `uv run pytest` runs about 160 tests in about 2 seconds, with 100 % line coverage of the package except `ui/app.py`.
- A missing `OPENAI_API_KEY` no longer stops uvicorn from starting; it fails the first embedding step in the run instead.
- Writing the tests found and fixed two edge cases in answer parsing: a boolean `passage` was read as passage 1, and a non-list `evidence` would have crashed the query function.
- The Streamlit page (`ui/app.py`) is still covered only by the manual test plan.
- There is no CI: the suite runs only when someone runs `uv run pytest` locally. A CI workflow was considered and left out on purpose.
- The mocked Inngest runner is experimental in the SDK. Its tests are isolated in `tests/unit/test_functions.py`, so they can be dropped if a future SDK changes it.
- Leftover `test_*` collections from a killed run are deleted at the start of the next run, so two test sessions must not share a Qdrant at the same time.

## Alternatives considered
- **`unittest`:** it's in the standard library, but it has no fixtures, markers or plugin ecosystem (socket blocking, coverage).
- **`QdrantClient(":memory:")` local mode:** no Docker needed, but it's a separate Python implementation that doesn't apply the server's request validation and limits. Integration tests should exercise the real server.
- **`testcontainers`:** it starts Qdrant automatically, but needs Docker during the tests and slows every run. The developer already runs the container.
- **Recorded OpenAI responses (`vcrpy` cassettes):** these are realistic, but cassettes go stale and can leak keys. A small fake client is enough, because the code only uses `embeddings.create`.
- **Committed fixture PDFs:** these are realistic, but binary and opaque. Generated PDFs show their text inside the test.
