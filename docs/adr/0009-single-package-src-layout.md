# 0009. One `src/` package with `backend` and `ui` subpackages

- **Status:** Accepted
- **Date:** 2026-12-08

## Context
The backend lived in `src/rag_application/` and the UI in a top-level `frontend/` folder outside the package, importing its siblings as top-level modules (`import evidence`), which worked only when Streamlit put that folder on `sys.path`. Settings such as the Qdrant URL, the model names and the Inngest app ID were hard-coded in several files, and the `rag-application` console script pointed to a function that didn't exist.

## Decision
- Keep the `src/` layout with a single installable package `rag_application`.
- Split it into `backend/` (run by uvicorn) and `ui/` (run by Streamlit). They don't import each other.
- Add `config.py` as the single place for settings, with environment overrides for machine-specific values.
- Use absolute imports everywhere.
- Remove the broken console script.

Commands: `uv run uvicorn rag_application.backend.main:app --reload` and `uv run streamlit run src/rag_application/ui/app.py`.

## Consequences
- Every module is importable and testable the same way (`from rag_application.ui import evidence`).
- The boundary between server and client code is visible in the tree.
- Settings are documented and changed in one place.
- The start commands changed; old commands fail with a clear import error.

## Alternatives considered
- Two separate packages or projects (backend and UI): cleaner for separate deployment, but more overhead than a single-host deployment needs.
- Keeping `frontend/` at the top level and adding it to `sys.path`: fragile and not testable.
