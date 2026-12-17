import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    IsEmptyCondition,
    MatchAny,
    MatchValue,
    PayloadField,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)

from rag_application.config import EMBED_DIM, QDRANT_COLLECTION, QDRANT_URL

# Payload fields used in filters: keyword indexes keep the filtered delete fast on large collections
INDEXED_FIELDS = ("doc_id", "source")
SCROLL_PAGE = 1000  # points read per request by list_documents


def point_id(doc_id: str, chunk_index: int) -> str:
    """Deterministic Qdrant point ID of chunk `chunk_index` of document `doc_id` (ADR-0004, ADR-0012).

    `doc_id` is the SHA-256 of the PDF's bytes, so re-ingesting the same file overwrites its
    points instead of duplicating them. The formula is pinned by tests/unit/test_point_ids.py.
    """
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{doc_id}:{chunk_index}"))


def chunk_payload(doc_id: str, source: str, chunk_index: int, page: int | None, text: str) -> dict:
    """The payload stored with each chunk (docs/interfaces.md § 4)."""
    return {"doc_id": doc_id, "source": source, "chunk_index": chunk_index, "page": page, "text": text}


def stale_points_filter(doc_id: str, source: str, replace: bool) -> Filter:
    """Points to remove before storing document `doc_id`, named `source` (ADR-0012).

    Always: the earlier points of the same document, whatever name they were stored under.
    With `replace`: also every other document with the same name, including points stored by
    0.1.0, which have a `source` but no `doc_id`.
    """
    same_doc = FieldCondition(key="doc_id", match=MatchValue(value=doc_id))
    if not replace:
        return Filter(must=[same_doc])
    same_name = FieldCondition(key="source", match=MatchValue(value=source))
    return Filter(should=[same_doc, same_name])


def scope_filter(doc_ids: list[str] | None = None, legacy_sources: list[str] | None = None) -> Filter | None:
    """Limit a search to some documents (ADR-0013); None when both lists are empty: search everything.

    `doc_ids`: documents ingested since 0.2.0. `legacy_sources`: names of documents ingested by 0.1.0,
    matched only on points without `doc_id`, so a newer document with the same name isn't included.
    """
    conditions = []
    if doc_ids:
        conditions.append(FieldCondition(key="doc_id", match=MatchAny(any=list(doc_ids))))
    if legacy_sources:
        conditions.append(
            Filter(
                must=[
                    FieldCondition(key="source", match=MatchAny(any=list(legacy_sources))),
                    IsEmptyCondition(is_empty=PayloadField(key="doc_id")),
                ]
            )
        )
    return Filter(should=conditions) if conditions else None


class QdrantStorage:
    def __init__(self, url=QDRANT_URL, collection=QDRANT_COLLECTION, dim=EMBED_DIM):
        self.client = QdrantClient(url=url, timeout=30)
        self.collection = collection
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        # Checked on every instance, so collections created by 0.1.0 get the indexes too
        existing = self.client.get_collection(self.collection).payload_schema or {}
        for field in INDEXED_FIELDS:
            if field not in existing:
                self.client.create_payload_index(self.collection, field, PayloadSchemaType.KEYWORD, wait=True)

    def upsert(self, ids, vectors, payloads):
        points = [
            PointStruct(id=ids[i], vector=vectors[i], payload=payloads[i])
            for i in range(len(ids))
        ]
        self.client.upsert(self.collection, points=points)

    def count(self, query_filter: Filter | None = None) -> int:
        """Number of points, all of them or those matching the filter."""
        return self.client.count(self.collection, count_filter=query_filter, exact=True).count

    def delete(self, query_filter: Filter) -> int:
        """Delete the points matching the filter and return how many there were."""
        n = self.count(query_filter)
        if n:
            self.client.delete(self.collection, points_selector=FilterSelector(filter=query_filter), wait=True)
        return n

    def list_documents(self) -> list[dict]:
        """One entry per stored document: {"doc_id", "source", "chunks"}, sorted by name, then doc_id.

        Documents ingested by 0.1.0 have no doc_id: they're grouped by name, with doc_id None.
        Reads only the payload fields doc_id and source, SCROLL_PAGE points per request.
        """
        counts: dict[tuple[str | None, str], int] = {}
        offset = None
        while True:
            points, offset = self.client.scroll(
                self.collection, limit=SCROLL_PAGE, offset=offset, with_payload=["doc_id", "source"], with_vectors=False
            )
            for p in points:
                payload = p.payload or {}
                key = (payload.get("doc_id"), payload.get("source", ""))
                counts[key] = counts.get(key, 0) + 1
            if offset is None:
                break
        docs = [{"doc_id": d, "source": s, "chunks": n} for (d, s), n in counts.items()]
        return sorted(docs, key=lambda d: (d["source"].lower(), d["doc_id"] or ""))

    def search(self, query_vector, top_k: int = 5, query_filter: Filter | None = None):
        """The top_k chunks most similar to the vector, among the points matching `query_filter` (all if None)."""
        results = self.client.query_points(
            collection_name=self.collection,
            query=query_vector,
            query_filter=query_filter,
            with_payload=True,
            limit=top_k,
        ).points

        contexts = []
        sources = set()
        citations = []

        for r in results:
            payload = getattr(r, "payload", None) or {}
            text = payload.get("text", "")
            source = payload.get("source", "")
            if text:
                contexts.append(text)
                sources.add(source)
                citations.append(
                    {
                        "doc_id": payload.get("doc_id"),  # None for points stored by 0.1.0
                        "source": source,
                        "page": payload.get("page"),
                        "text": text,
                    }
                )

        return {"contexts": contexts, "sources": sorted(sources), "citations": citations}
