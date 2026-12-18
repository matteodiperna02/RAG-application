"""Re-indexing into the hybrid schema behind an alias (backend/reindex.py), on a real Qdrant. No OpenAI."""

import uuid

import pytest
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from conftest import TEST_COLLECTION_PREFIX
from rag_application.backend import reindex
from rag_application.backend.vector_db import QdrantStorage, point_id
from rag_application.config import DENSE_VECTOR, SPARSE_VECTOR

pytestmark = pytest.mark.integration

E1, E2 = [1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]
TEXTS = ["contract MSA-2024-0117 renewal notice", "annual subscription fee", "legacy point without doc_id"]


@pytest.fixture
def client(qdrant_url):
    c = QdrantClient(url=qdrant_url, timeout=30)
    yield c
    c.close()


@pytest.fixture
def name(client):
    """A collection name; every collection and alias derived from it is removed afterwards."""
    n = f"{TEST_COLLECTION_PREFIX}{uuid.uuid4().hex[:10]}"
    yield n
    for c in client.get_collections().collections:
        if c.name == n or c.name.startswith(f"{n}_v"):
            client.delete_collection(c.name)


def make_legacy(client, name):
    """A collection as created before hybrid search, with three points (one from 0.1.0, no doc_id)."""
    client.create_collection(name, vectors_config=VectorParams(size=4, distance=Distance.COSINE))
    client.upsert(
        name,
        points=[
            PointStruct(id=point_id("d1", 0), vector=E1, payload={"doc_id": "d1", "source": "a.pdf", "chunk_index": 0, "page": 1, "text": TEXTS[0]}),
            PointStruct(id=point_id("d2", 0), vector=E2, payload={"doc_id": "d2", "source": "b.pdf", "chunk_index": 0, "page": 2, "text": TEXTS[1]}),
            PointStruct(id=point_id("old.pdf", 0), vector=E1, payload={"source": "old.pdf", "page": 1, "text": TEXTS[2]}),
        ],
        wait=True,
    )


def test_legacy_collection_becomes_an_alias_of_a_hybrid_copy(client, name, qdrant_url, tmp_path):
    make_legacy(client, name)
    summary = reindex.reindex(client, name, url=qdrant_url, dim=4, backup_dir=tmp_path)

    assert summary["target"] == f"{name}_v2" and summary["points"] == 3
    assert reindex.alias_target(client, name) == f"{name}_v2"
    assert (tmp_path / summary["backup"].split("/")[-1]).stat().st_size > 0  # snapshot saved locally
    assert client.list_snapshots(f"{name}_v2") == []

    # same IDs, payloads and dense vectors; BM25 added
    (p,) = client.retrieve(name, [point_id("d1", 0)], with_vectors=True, with_payload=True)
    assert p.vector[DENSE_VECTOR] == E1 and len(p.vector[SPARSE_VECTOR].indices) > 0
    assert p.payload["text"] == TEXTS[0]

    # the app's storage sees a hybrid collection under the same name, and keyword search works
    storage = QdrantStorage(url=qdrant_url, collection=name, dim=4)
    assert storage.hybrid
    found = storage.search(E2, top_k=1, query_text="MSA-2024-0117", mode="sparse")
    assert found["citations"][0]["source"] == "a.pdf"
    assert storage.count() == 3 and {d["source"] for d in storage.list_documents()} == {"a.pdf", "b.pdf", "old.pdf"}
    storage.client.close()


def test_reindexing_an_alias_switches_it_and_deletes_the_old_version(client, name, qdrant_url, tmp_path):
    make_legacy(client, name)
    reindex.reindex(client, name, url=qdrant_url, dim=4, backup_dir=tmp_path)
    summary = reindex.reindex(client, name, url=qdrant_url, dim=4, backup_dir=tmp_path)
    assert summary == {"name": name, "source": f"{name}_v2", "target": f"{name}_v3", "points": 3, "backup": None, "deleted": f"{name}_v2"}
    assert reindex.alias_target(client, name) == f"{name}_v3"
    assert not client.collection_exists(f"{name}_v2")


def test_keep_old_keeps_the_previous_version(client, name, qdrant_url, tmp_path):
    make_legacy(client, name)
    reindex.reindex(client, name, url=qdrant_url, dim=4, backup_dir=tmp_path)
    reindex.reindex(client, name, url=qdrant_url, dim=4, keep_old=True)
    assert client.collection_exists(f"{name}_v2") and reindex.alias_target(client, name) == f"{name}_v3"


def test_a_count_mismatch_switches_nothing(client, name, qdrant_url, monkeypatch):
    make_legacy(client, name)
    monkeypatch.setattr(reindex, "copy_points", lambda c, s, t, progress=None: 2)
    with pytest.raises(RuntimeError, match="Nothing was switched"):
        reindex.reindex(client, name, url=qdrant_url, dim=4, backup=False)
    assert reindex.alias_target(client, name) is None
    assert client.count(name, exact=True).count == 3  # the original is untouched
    assert not client.collection_exists(f"{name}_v2")  # the partial copy is gone


def test_missing_collection_is_an_error(client, name):
    with pytest.raises(ValueError, match="doesn't exist"):
        reindex.reindex(client, name)


def test_cli_dry_run_changes_nothing(client, name, qdrant_url, capsys):
    make_legacy(client, name)
    assert reindex.main(["--collection", name, "--url", qdrant_url, "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "dense only (created before hybrid search), not quantized, 3 points" in out and f"{name}_v2" in out
    assert reindex.alias_target(client, name) is None


def test_cli_reindex(client, name, qdrant_url, capsys):
    make_legacy(client, name)
    assert reindex.main(["--collection", name, "--url", qdrant_url, "--no-backup"]) == 0
    assert f"alias of {name}_v2, hybrid (dense + BM25), int8-quantized, 3 points" in capsys.readouterr().out


def test_quantize_only_updates_a_legacy_collection_in_place(client, name, capsys):
    make_legacy(client, name)
    assert reindex.main(["--collection", name, "--quantize"]) == 0
    assert client.get_collection(name).config.quantization_config.scalar.type == "int8"
    assert reindex.alias_target(client, name) is None  # nothing copied or switched
    assert client.count(name, exact=True).count == 3
    assert "int8-quantized" in capsys.readouterr().out
    assert reindex.main(["--collection", name, "--quantize"]) == 0
    assert "Already quantized" in capsys.readouterr().out
