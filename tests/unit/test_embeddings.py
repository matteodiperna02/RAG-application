"""embed_texts batching and the lazy OpenAI client (backend/data_loader.py)."""

import importlib

from rag_application.backend import data_loader
from rag_application.config import EMBED_BATCH_SIZE, EMBED_MODEL


def test_embed_texts_preserves_order(fake_openai):
    texts = ["a" * n for n in range(1, 8)]
    vectors = data_loader.embed_texts(texts, batch_size=3)
    assert [len(c["input"]) for c in fake_openai.embeddings.calls] == [3, 3, 1]
    assert [v[0] for v in vectors] == [float(len(t)) for t in texts]  # first value encodes the text


def test_embed_texts_uses_configured_model(fake_openai):
    data_loader.embed_texts(["x", "y", "z"], batch_size=2)
    assert {c["model"] for c in fake_openai.embeddings.calls} == {EMBED_MODEL}


def test_embed_texts_default_batch_size(fake_openai):
    assert EMBED_BATCH_SIZE == 100
    vectors = data_loader.embed_texts([f"t{i}" for i in range(250)])
    assert [len(c["input"]) for c in fake_openai.embeddings.calls] == [100, 100, 50]
    assert len(vectors) == 250


def test_embed_texts_empty_input(fake_openai):
    assert data_loader.embed_texts([]) == []
    assert fake_openai.embeddings.calls == []


def test_openai_client_is_lazy(monkeypatch):
    """Importing the backend must not need OPENAI_API_KEY (the client is built on first use)."""
    monkeypatch.delenv("OPENAI_API_KEY")
    try:
        importlib.reload(data_loader)
    finally:
        monkeypatch.undo()
        importlib.reload(data_loader)


def test_openai_client_is_cached():
    assert data_loader.openai_client() is data_loader.openai_client()
