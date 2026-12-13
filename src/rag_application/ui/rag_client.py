"""Talks to the backend through Inngest: sends events, then waits for the run's output.

No Streamlit code here, so the UI and the transport can change independently.
"""

import time
from pathlib import Path

import inngest
import requests

from rag_application.config import INNGEST_APP_ID, INNGEST_DEV_URL

_client = inngest.Inngest(app_id=INNGEST_APP_ID, is_production=False)

_DONE = ("Completed", "Succeeded", "Success", "Finished")
_FAILED = ("Failed", "Cancelled")


class RunFailed(Exception):
    """The Inngest function run ended in a failed or cancelled state."""


def is_dev_server_up() -> bool:
    try:
        requests.get(INNGEST_DEV_URL, timeout=2)
        return True
    except requests.RequestException:
        return False


def _send(name: str, data: dict) -> str:
    return _client.send_sync(inngest.Event(name=name, data=data))[0]


def _wait_for_output(event_id: str, timeout_s: float, poll_s: float = 0.5) -> dict:
    url = f"{INNGEST_DEV_URL}/v1/events/{event_id}/runs"
    deadline = time.monotonic() + timeout_s
    status = None
    while time.monotonic() < deadline:
        resp = requests.get(url, timeout=5)
        resp.raise_for_status()
        runs = resp.json().get("data", [])
        if runs:
            status = runs[0].get("status")
            if status in _DONE:
                return runs[0].get("output") or {}
            if status in _FAILED:
                raise RunFailed(
                    f"the run {status.lower()}. See the error in the Inngest dashboard: {INNGEST_DEV_URL}"
                )
        time.sleep(poll_s)
    raise TimeoutError(f"no result after {timeout_s:.0f}s (last status: {status or 'not started'})")


def ingest_pdf(path: Path, source_name: str, replace: bool = True, timeout_s: float = 1800) -> dict:
    """Index a PDF. Large PDFs can take several minutes.

    `replace`: also remove the stored documents with the same name (ADR-0012).
    Returns the run output {"doc_id", "source_name", "ingested", "deleted"}; missing counts are 0.
    """
    data = {"pdf_path": str(path.resolve()), "source_name": source_name, "replace": replace}
    out = _wait_for_output(_send("rag/ingest_pdf", data), timeout_s)
    return {"ingested": 0, "deleted": 0, **out}


def ask(question: str, top_k: int, timeout_s: float = 120) -> dict:
    """Return {"answer", "sources", "num_contexts", "citations"} for a question."""
    event_id = _send("rag/query_pdf_ai", {"question": question, "top_k": top_k})
    return _wait_for_output(event_id, timeout_s)
