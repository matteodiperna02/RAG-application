import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchValue,
    PayloadSchemaType,
    PointStruct,
    VectorParams,
)

from rag_application.config import EMBED_DIM, QDRANT_COLLECTION, QDRANT_URL

# Payload fields used in filters: keyword indexes keep the filtered delete fast on large collections
INDEXED_FIELDS = ("doc_id", "source")


def point_id(doc_id: str, chunk_index: int) -> str:
    """Deterministic Qdrant point ID of chunk `chunk_index` of document `doc_id` (ADR-0004, ADR-0012).

    `doc_id` is the SHA-256 of the PDF's bytes, so re-ingesting the same file overwrites its
    points instead of duplicating them. The formula is pinned by tests/unit/test_point_ids.py.
    """
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{doc_id}:{chunk_index}"))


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

    def search(self, query_vector, top_k: int = 5):
        results = self.client.query_points(
            collection_name=self.collection,
            query=query_vector,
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
