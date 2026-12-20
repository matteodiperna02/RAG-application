"""Shared fixtures. Sets a safe environment BEFORE any rag_application module is imported.

- Unit tests never reach the network: sockets are blocked by pytest-socket (see pyproject.toml).
- Tests marked `integration` may connect to localhost only, and are skipped if Qdrant is down.
- Tests marked `openai` are deselected unless RUN_OPENAI_TESTS=1.
- Tests marked `eval` (the paid evaluation suite) are deselected unless RUN_EVAL=1.
"""

import os

# Never use the developer's .env: load_dotenv() doesn't override variables that are already set.
# The real key is kept aside only for the opt-in paid tests (tests/e2e).
_PAID_TESTS = os.environ.get("RUN_OPENAI_TESTS") == "1" or os.environ.get("RUN_EVAL") == "1"


def _real_openai_key() -> str | None:
    """From the environment, or else from .env (read here, never loaded into the environment)."""
    from pathlib import Path

    from dotenv import dotenv_values

    env_file = Path(__file__).resolve().parents[1] / ".env"
    return os.environ.get("OPENAI_API_KEY") or (dotenv_values(env_file).get("OPENAI_API_KEY") if env_file.exists() else None)


_REAL_OPENAI_KEY = _real_openai_key() if _PAID_TESTS else None
os.environ["OPENAI_API_KEY"] = "sk-test-not-a-real-key"
os.environ["QDRANT_COLLECTION"] = "test_should_not_be_used"
# No reranker model in unit tests (it would be downloaded): tests that need reranking pass a fake scorer
os.environ["RAG_RERANK_MODEL"] = "none"
os.environ.setdefault("QDRANT_TEST_URL", "http://localhost:6333")

import socket  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from urllib.parse import urlparse  # noqa: E402

import pytest  # noqa: E402

from pdf_factory import make_pdf, make_pdf_with_lines  # noqa: E402
from rag_application.backend import data_loader  # noqa: E402

LOCAL_HOSTS = ["127.0.0.1", "localhost", "::1"]
TEST_COLLECTION_PREFIX = "test_"

# --- Text of the generated PDFs -------------------------------------------------------------
PAGE_1 = (
    "Graph theory studies graphs made of vertices and edges. "
    "A tree is a connected graph without cycles. "
    "Every tree with n vertices has exactly n minus one edges."
)
PAGE_2 = (
    "A path is a sequence of edges joining a sequence of distinct vertices. "
    "The length of a path is the number of edges it contains."
)
PAGE_3 = (
    "A proper colouring assigns colours to vertices so that adjacent vertices differ. "
    "The chromatic number is the smallest number of colours needed."
)


# --- Markers --------------------------------------------------------------------------------
def pytest_collection_modifyitems(config, items):
    run_openai = os.environ.get("RUN_OPENAI_TESTS") == "1"
    skip_openai = pytest.mark.skip(reason="calls the real OpenAI API; set RUN_OPENAI_TESTS=1 to run it")
    run_eval = os.environ.get("RUN_EVAL") == "1"
    skip_eval = pytest.mark.skip(reason="paid evaluation suite; set RUN_EVAL=1 to run it")
    for item in items:
        if item.get_closest_marker("integration"):
            # pytest-socket: allow connections, but only to this machine
            item.add_marker(pytest.mark.allow_hosts(LOCAL_HOSTS))
        if item.get_closest_marker("openai"):
            if run_openai:
                item.add_marker(pytest.mark.enable_socket)
            else:
                item.add_marker(skip_openai)
        if item.get_closest_marker("eval"):
            item.add_marker(pytest.mark.enable_socket if run_eval else skip_eval)


# --- Isolation ------------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def clear_caches():
    """Process-wide caches would leak state between tests."""
    from rag_application.backend import main

    data_loader.openai_client.cache_clear()
    main.storage.cache_clear()
    yield
    data_loader.openai_client.cache_clear()
    main.storage.cache_clear()


@pytest.fixture(autouse=True)
def chunks_dir(tmp_path):
    """Each test gets its own, empty chunk store (backend/chunk_store.py), never the project's chunks/.

    Restored by hand rather than with monkeypatch: an autouse monkeypatch would be undone after
    `clear_caches`, which must run after the fake OpenAI client is removed."""
    from rag_application.backend import chunk_store

    original, chunk_store.CHUNKS_DIR = chunk_store.CHUNKS_DIR, tmp_path / "chunks"
    yield chunk_store.CHUNKS_DIR
    chunk_store.CHUNKS_DIR = original


@pytest.fixture(autouse=True)
def no_score_threshold():
    """The tests' 4-dimensional fake vectors aren't calibrated like real embeddings: the similarity
    threshold (ADR-0018) is off unless a test passes `score_threshold` itself."""
    from rag_application.backend import vector_db

    original, vector_db.SCORE_THRESHOLD = vector_db.SCORE_THRESHOLD, 0.0
    yield
    vector_db.SCORE_THRESHOLD = original


@pytest.fixture
def real_openai_key(monkeypatch):
    """The developer's key, for tests marked `openai` only."""
    if not _REAL_OPENAI_KEY:
        pytest.skip("RUN_OPENAI_TESTS=1 (or RUN_EVAL=1) and a real OPENAI_API_KEY are needed")
    monkeypatch.setenv("OPENAI_API_KEY", _REAL_OPENAI_KEY)
    return _REAL_OPENAI_KEY


@pytest.fixture
def uploads_dir(tmp_path):
    d = tmp_path / "uploads"
    d.mkdir()
    return d


# --- Fake OpenAI ------------------------------------------------------------------------------
class FakeEmbeddings:
    """Stands in for `OpenAI().embeddings`: records each call, returns predictable vectors.

    The vector of a text is [len(text), position in the request, 0, 0].
    """

    def __init__(self):
        self.calls: list[dict] = []

    def create(self, *, model, input):
        self.calls.append({"model": model, "input": list(input)})
        data = [SimpleNamespace(embedding=[float(len(t)), float(i), 0.0, 0.0]) for i, t in enumerate(input)]
        return SimpleNamespace(data=data)


@pytest.fixture
def fake_openai(monkeypatch):
    fake = SimpleNamespace(embeddings=FakeEmbeddings())
    monkeypatch.setattr(data_loader, "openai_client", lambda: fake)
    return fake


# --- PDFs -----------------------------------------------------------------------------------
@pytest.fixture
def simple_pdf(tmp_path):
    return make_pdf(tmp_path / "simple.pdf", [PAGE_1, PAGE_2, PAGE_3])


@pytest.fixture
def pdf_with_blank_page(tmp_path):
    return make_pdf(tmp_path / "blank.pdf", [PAGE_1, None, PAGE_3])


@pytest.fixture
def empty_pdf(tmp_path):
    return make_pdf(tmp_path / "empty.pdf", [None, None])


@pytest.fixture
def long_pdf(tmp_path):
    sentences = [f"Sentence number {n} talks about vertex {n} and its {n % 7} neighbours." for n in range(1, 41)]
    return make_pdf(tmp_path / "long.pdf", [" ".join(sentences)], fontsize=9)


@pytest.fixture
def hyphenated_pdf(tmp_path):
    return make_pdf_with_lines(
        tmp_path / "hyphen.pdf",
        [
            "Large documents become man-",
            "ageable when they are split into chunks.",
            "This is a well-known fact about retrieval.",
        ],
    )


# --- Qdrant ---------------------------------------------------------------------------------
@pytest.fixture(scope="session")
def qdrant_url():
    """URL of a running Qdrant, or skip. Removes test collections left behind by a crashed run."""
    url = os.environ["QDRANT_TEST_URL"]
    parsed = urlparse(url)
    try:
        with socket.create_connection((parsed.hostname, parsed.port or 6333), timeout=1):
            pass
    except OSError:
        pytest.skip(f"Qdrant not reachable at {url}; start it with: docker start qdrantRagDb")

    from qdrant_client import QdrantClient

    client = QdrantClient(url=url, timeout=5)
    for c in client.get_collections().collections:
        if c.name.startswith(TEST_COLLECTION_PREFIX):
            client.delete_collection(c.name)
    client.close()
    return url
