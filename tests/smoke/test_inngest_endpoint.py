"""Smoke test: the FastAPI app starts and serves every Inngest function at /api/inngest.

Runs in-process through TestClient: no uvicorn, Inngest dev server, Qdrant or OpenAI key needed.
"""

import pytest
from fastapi.testclient import TestClient

from rag_application.backend.main import (
    app,
    inngest_client,
    rag_cleanup_ingestions,
    rag_ingest_pdf,
    rag_list_documents,
    rag_query_pdf_ai,
)
from rag_application.config import CLEANUP_CRON, INNGEST_APP_ID


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_inngest_endpoint_lists_all_functions(client):
    r = client.get("/api/inngest")
    assert r.status_code == 200
    body = r.json()
    assert body["function_count"] == 4
    assert body["mode"] == "dev"
    assert body["has_signing_key"] is False  # KI-9: still dev-only


def test_functions_are_registered_with_expected_ids_and_triggers():
    """The event contract documented in docs/interfaces.md."""
    assert inngest_client.app_id == INNGEST_APP_ID
    triggers = {
        fn.id: [getattr(t, "event", None) or t.cron for t in fn.get_config("http://test/api/inngest").main.triggers]
        for fn in (rag_ingest_pdf, rag_query_pdf_ai, rag_list_documents, rag_cleanup_ingestions)
    }
    assert triggers == {
        f"{INNGEST_APP_ID}-RAG: Ingest PDF": ["rag/ingest_pdf"],
        f"{INNGEST_APP_ID}-RAG: Query PDF": ["rag/query_pdf_ai"],
        f"{INNGEST_APP_ID}-RAG: List documents": ["rag/list_documents"],
        f"{INNGEST_APP_ID}-RAG: Clean up ingestions": [CLEANUP_CRON],
    }


def test_unknown_route_404(client):
    assert client.get("/api/other").status_code == 404
