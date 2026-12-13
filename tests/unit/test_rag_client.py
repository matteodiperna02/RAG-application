"""Sending events and polling run results (ui/rag_client.py), with HTTP and sleep faked."""

from pathlib import Path

import pytest
import requests

from rag_application.config import INNGEST_DEV_URL
from rag_application.ui import rag_client


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def script(monkeypatch, *runs_sequence):
    """Make requests.get return, call after call, {"data": runs}; the last item repeats."""
    seen = []

    def fake_get(url, timeout):
        seen.append(url)
        runs = runs_sequence[min(len(seen), len(runs_sequence)) - 1]
        return FakeResponse({"data": runs})

    monkeypatch.setattr(rag_client.requests, "get", fake_get)
    monkeypatch.setattr(rag_client.time, "sleep", lambda s: None)
    return seen


def test_wait_returns_output_when_completed(monkeypatch):
    seen = script(monkeypatch, [], [{"status": "Running"}], [{"status": "Completed", "output": {"ingested": 3}}])
    assert rag_client._wait_for_output("evt-1", timeout_s=5) == {"ingested": 3}
    assert len(seen) == 3
    assert seen[0] == f"{INNGEST_DEV_URL}/v1/events/evt-1/runs"


@pytest.mark.parametrize("status", rag_client._DONE)
def test_wait_accepts_all_done_statuses(monkeypatch, status):
    script(monkeypatch, [{"status": status, "output": {"ok": True}}])
    assert rag_client._wait_for_output("e", timeout_s=5) == {"ok": True}


@pytest.mark.parametrize("status", rag_client._FAILED)
def test_wait_raises_run_failed(monkeypatch, status):
    script(monkeypatch, [{"status": status}])
    with pytest.raises(rag_client.RunFailed, match=INNGEST_DEV_URL) as exc:
        rag_client._wait_for_output("e", timeout_s=5)
    assert status.lower() in str(exc.value)


def test_wait_times_out_with_last_status(monkeypatch):
    script(monkeypatch, [{"status": "Running"}])
    with pytest.raises(TimeoutError, match="Running"):
        rag_client._wait_for_output("e", timeout_s=0.01)


def test_wait_times_out_not_started(monkeypatch):
    script(monkeypatch, [])
    with pytest.raises(TimeoutError, match="not started"):
        rag_client._wait_for_output("e", timeout_s=0.01)


def test_wait_completed_without_output(monkeypatch):
    script(monkeypatch, [{"status": "Completed", "output": None}])
    assert rag_client._wait_for_output("e", timeout_s=5) == {}


def test_wait_reads_first_run_only(monkeypatch):
    script(monkeypatch, [{"status": "Completed", "output": {"n": 1}}, {"status": "Failed"}])
    assert rag_client._wait_for_output("e", timeout_s=5) == {"n": 1}


def test_wait_propagates_http_errors(monkeypatch):
    class Bad(FakeResponse):
        def raise_for_status(self):
            raise requests.HTTPError("500")

    monkeypatch.setattr(rag_client.requests, "get", lambda url, timeout: Bad({}))
    with pytest.raises(requests.HTTPError):
        rag_client._wait_for_output("e", timeout_s=5)


@pytest.fixture
def sent(monkeypatch):
    """Capture _send calls and answer every wait with a fixed output."""
    calls = []
    output = {}

    def fake_send(name, data):
        calls.append((name, data))
        return "evt-42"

    def fake_wait(event_id, timeout_s):
        assert event_id == "evt-42"
        calls.append(("wait", timeout_s))
        return output

    monkeypatch.setattr(rag_client, "_send", fake_send)
    monkeypatch.setattr(rag_client, "_wait_for_output", fake_wait)
    return calls, output


def test_ingest_pdf_sends_absolute_path(sent, tmp_path, monkeypatch):
    calls, output = sent
    output.update(doc_id="ab" * 32, source_name="doc.pdf", ingested=12, deleted=3)
    monkeypatch.chdir(tmp_path)
    assert rag_client.ingest_pdf(Path("doc.pdf"), source_name="doc.pdf") == output
    name, data = calls[0]
    assert name == "rag/ingest_pdf"
    assert data == {"pdf_path": str((tmp_path / "doc.pdf").resolve()), "source_name": "doc.pdf", "replace": True}
    assert calls[1] == ("wait", 1800)


def test_ingest_pdf_sends_replace_false(sent, tmp_path):
    calls, _ = sent
    rag_client.ingest_pdf(tmp_path / "x.pdf", source_name="x.pdf", replace=False)
    assert calls[0][1]["replace"] is False


def test_ingest_pdf_missing_counts_are_zero(sent, tmp_path):
    out = rag_client.ingest_pdf(tmp_path / "x.pdf", source_name="x.pdf")
    assert out["ingested"] == 0 and out["deleted"] == 0


def test_ask_sends_question_and_top_k(sent):
    calls, output = sent
    output.update(answer="A tree.", sources=[], num_contexts=0, citations=[])
    assert rag_client.ask("What is a tree?", top_k=3) == output
    assert calls[0] == ("rag/query_pdf_ai", {"question": "What is a tree?", "top_k": 3})
    assert calls[1] == ("wait", 120)


def test_send_uses_inngest_client(monkeypatch):
    events = []
    monkeypatch.setattr(rag_client._client, "send_sync", lambda e: events.append(e) or ["id-1"])
    assert rag_client._send("rag/x", {"a": 1}) == "id-1"
    assert events[0].name == "rag/x" and events[0].data == {"a": 1}


def test_is_dev_server_up_false_on_error(monkeypatch):
    def boom(url, timeout):
        raise requests.ConnectionError("refused")

    monkeypatch.setattr(rag_client.requests, "get", boom)
    assert rag_client.is_dev_server_up() is False


def test_is_dev_server_up_true(monkeypatch):
    monkeypatch.setattr(rag_client.requests, "get", lambda url, timeout: FakeResponse({}))
    assert rag_client.is_dev_server_up() is True
