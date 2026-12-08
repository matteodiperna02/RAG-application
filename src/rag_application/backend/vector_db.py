import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import VectorParams, Distance, PointStruct

from rag_application.config import EMBED_DIM, QDRANT_COLLECTION, QDRANT_URL


def point_id(source_id: str, chunk_index: int) -> str:
    """Deterministic Qdrant point ID of chunk `chunk_index` of a document (ADR-0004).

    Re-ingesting a document overwrites its points instead of duplicating them. Changing this
    formula duplicates every document already stored: tests/unit/test_point_ids.py pins it.
    """
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source_id}:{chunk_index}"))


class QdrantStorage:
    def __init__(self, url=QDRANT_URL, collection=QDRANT_COLLECTION, dim=EMBED_DIM):
        self.client = QdrantClient(url=url, timeout=30)
        self.collection = collection
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )

    def upsert(self, ids, vectors, payloads):
        points = [
            PointStruct(id=ids[i], vector=vectors[i], payload=payloads[i])
            for i in range(len(ids))
        ]
        self.client.upsert(self.collection, points=points)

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
                citations.append({"source": source, "page": payload.get("page"), "text": text})

        return {"contexts": contexts, "sources": list(sources), "citations": citations}
