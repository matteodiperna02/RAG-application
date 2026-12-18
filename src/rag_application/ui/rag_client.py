"""Talks to the backend through Inngest: sends events, then waits for the run's output.

No Streamlit code here, so the UI and the transport can change independently.
"""

import json
import time
from pathlib import Path

import inngest
import requests

from rag_application.config import INNGEST_APP_ID, INNGEST_DEV_URL

_client = inngest.Inngest(app_id=INNGEST_APP_ID, is_production=False)

# Run statuses, compared case-insensitively: the REST API says "Completed", GraphQL "COMPLETED"
_DONE = {"completed", "succeeded", "success", "finished"}
_FAILED = {"failed", "cancelled", "skipped"}
POLL_S = 0.2  # seconds between two status checks

# The dev server's GraphQL API (the one its dashboard uses) shows a run as soon as it ends. Its REST API
# GET /v1/events/{id}/runs lists it only ~15 s later, which added that delay to every question, ingestion
# and page load. GraphQL is tried first; the REST API is the fallback when GraphQL isn't available.
_GQL_RUNS = "query($id: ID!) { event(query: {eventId: $id}) { functionRuns { status output } } }"


class RunFailed(Exception):
    """The Inngest function run ended in a failed or cancelled state."""


class _GraphQLUnavailable(Exception):
    """The dev server's GraphQL API answered with an unexpected error: use the REST API instead."""


def is_dev_server_up() -> bool:
    try:
        requests.get(INNGEST_DEV_URL, timeout=2)
        return True
    except requests.RequestException:
        return False


def _send(name: str, data: dict) -> str:
    return _client.send_sync(inngest.Event(name=name, data=data))[0]


def _run_via_graphql(event_id: str) -> tuple[str | None, dict | None]:
    """(status, output) of the event's first run, or (None, None) while there's no run yet."""
    resp = requests.post(
        f"{INNGEST_DEV_URL}/v0/gql", json={"query": _GQL_RUNS, "variables": {"id": event_id}}, timeout=5
    )
    resp.raise_for_status()
    body = resp.json()
    if body.get("errors"):
        if any("no rows" in str(e.get("message", "")) for e in body["errors"]):
            return None, None  # the event isn't stored yet
        raise _GraphQLUnavailable(body["errors"][0].get("message"))
    runs = ((body.get("data") or {}).get("event") or {}).get("functionRuns") or []
    if not runs:
        return None, None
    output = runs[0].get("output")
    return runs[0].get("status"), json.loads(output) if isinstance(output, str) else output


def _run_via_rest(event_id: str) -> tuple[str | None, dict | None]:
    resp = requests.get(f"{INNGEST_DEV_URL}/v1/events/{event_id}/runs", timeout=5)
    resp.raise_for_status()
    runs = resp.json().get("data", [])
    return (runs[0].get("status"), runs[0].get("output")) if runs else (None, None)


def _wait_for_output(event_id: str, timeout_s: float, poll_s: float = POLL_S) -> dict:
    deadline = time.monotonic() + timeout_s
    status, use_graphql = None, True
    while time.monotonic() < deadline:
        if use_graphql:
            try:
                status, output = _run_via_graphql(event_id)
            except (requests.RequestException, ValueError, _GraphQLUnavailable):
                use_graphql = False
                continue
        else:
            status, output = _run_via_rest(event_id)
        if status and status.lower() in _DONE:
            return output or {}
        if status and status.lower() in _FAILED:
            raise RunFailed(f"the run {status.lower()}. See the error in the Inngest dashboard: {INNGEST_DEV_URL}")
        time.sleep(poll_s)
    raise TimeoutError(f"no result after {timeout_s:.0f}s (last status: {status or 'not started'})")


def ingest_pdf(path: Path, source_name: str, replace: bool = True, timeout_s: float = 1800) -> dict:
    """Index a PDF. Large PDFs can take several minutes.

    `replace`: also remove the stored documents with the same name (ADR-0012).
    Returns the run output {"doc_id", "source_name", "ingested", "deleted", "superseded"}; missing counts
    are 0 and `superseded` False (outputs of backends before 0.4.0).
    """
    data = {"pdf_path": str(path.resolve()), "source_name": source_name, "replace": replace}
    out = _wait_for_output(_send("rag/ingest_pdf", data), timeout_s)
    return {"ingested": 0, "deleted": 0, "superseded": False, **out}


def ask(
    question: str,
    top_k: int,
    doc_ids: list[str] | None = None,
    legacy_sources: list[str] | None = None,
    timeout_s: float = 120,
) -> dict:
    """Return {"answer", "sources", "num_contexts", "citations"} for a question.

    `doc_ids` / `legacy_sources` limit the search to those documents; without them every document is searched.
    """
    data = {"question": question, "top_k": top_k}
    if doc_ids:
        data["doc_ids"] = list(doc_ids)
    if legacy_sources:
        data["legacy_sources"] = list(legacy_sources)
    return _wait_for_output(_send("rag/query_pdf_ai", data), timeout_s)


def list_documents(timeout_s: float = 60) -> list[dict]:
    """Every stored document: [{"doc_id", "source", "chunks"}], doc_id None for documents from 0.1.0."""
    return _wait_for_output(_send("rag/list_documents", {}), timeout_s).get("documents", [])
