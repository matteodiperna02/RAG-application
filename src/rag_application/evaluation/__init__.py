"""Offline evaluation of retrieval and answers (docs/development.md § 7, ADR-0015).

Runs the product's own chunking, embeddings, search, prompt and answer parsing on a fixed corpus
and golden set, and writes a report that can be compared with earlier runs:

    uv run python -m rag_application.evaluation run
    uv run python -m rag_application.evaluation compare eval/baseline.json eval/results/<file>.json

Not imported by `backend` or `ui`; it may import both.
"""
