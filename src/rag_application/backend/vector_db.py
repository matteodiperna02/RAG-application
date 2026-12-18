import logging
import math
import re
import uuid

from qdrant_client import QdrantClient
from qdrant_client.models import (
    CollectionInfo,
    DeleteOperation,
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    Fusion,
    FusionQuery,
    IsEmptyCondition,
    MatchAny,
    MatchValue,
    Modifier,
    PayloadField,
    PayloadSchemaType,
    PointStruct,
    Prefetch,
    QuantizationSearchParams,
    Range,
    ScalarQuantization,
    ScalarQuantizationConfig,
    ScalarType,
    SearchParams,
    SetPayload,
    SetPayloadOperation,
    SparseVectorParams,
    VectorParams,
    VectorParamsDiff,
)

from rag_application.backend.sparse import encode_document, encode_query
from rag_application.config import (
    DEDUP_JACCARD,
    DENSE_VECTOR,
    EMBED_DIM,
    HYBRID_PREFETCH,
    QDRANT_COLLECTION,
    QDRANT_URL,
    QUANTIZATION_OVERSAMPLING,
    SCORE_THRESHOLD,
    SEARCH_MODE,
    SEARCH_MODES,
    SPARSE_VECTOR,
)

log = logging.getLogger(__name__)

# Payload fields used in filters, with their index type: indexes keep filtered searches, counts and
# deletes fast on large collections
INDEXED_FIELDS = {
    "doc_id": PayloadSchemaType.KEYWORD,
    "source": PayloadSchemaType.KEYWORD,
    "ingest_id": PayloadSchemaType.KEYWORD,  # ADR-0017
    "active": PayloadSchemaType.BOOL,
    "ingested_at": PayloadSchemaType.FLOAT,
}
SCROLL_PAGE = 1000  # points read per request by list_documents

# Points of an ingestion that isn't activated yet (ADR-0017). Points without the field (stored before
# 0.4.0, or by the evaluation) are visible: the condition is "not inactive", not "active".
INACTIVE = FieldCondition(key="active", match=MatchValue(value=False))


def point_id(doc_id: str, chunk_index: int, ingest_id: str | None = None) -> str:
    """Deterministic Qdrant point ID of chunk `chunk_index` of document `doc_id` (ADR-0004, ADR-0012, ADR-0017).

    `doc_id` is the SHA-256 of the PDF's bytes. The ingest function passes `ingest_id` (its run ID), so
    a new ingestion of the same file stores new points next to the old ones until it's activated, and a
    retried step overwrites its own points. Without `ingest_id`, the formula of 0.2.0 (pinned by
    tests/unit/test_point_ids.py), still used by the evaluation suite.
    """
    key = f"{doc_id}:{chunk_index}" if ingest_id is None else f"{doc_id}:{chunk_index}:{ingest_id}"
    return str(uuid.uuid5(uuid.NAMESPACE_URL, key))


def chunk_payload(
    doc_id: str,
    source: str,
    chunk_index: int,
    page: int | None,
    text: str,
    ingest_id: str | None = None,
    ingested_at: float | None = None,
) -> dict:
    """The payload stored with each chunk (docs/interfaces.md § 4).

    With `ingest_id`, the chunk belongs to an ingestion that isn't activated yet: `active` is False and
    searches skip it until `QdrantStorage.activate` (ADR-0017). `ingested_at`: when that ingestion started,
    in seconds since the epoch.
    """
    payload = {"doc_id": doc_id, "source": source, "chunk_index": chunk_index, "page": page, "text": text}
    if ingest_id is not None:
        payload.update(ingest_id=ingest_id, ingested_at=ingested_at, active=False)
    return payload


def visible(query_filter: Filter | None = None) -> Filter:
    """`query_filter` (everything if None) without the points of ingestions not activated yet."""
    return Filter(must=[query_filter] if query_filter else None, must_not=[INACTIVE])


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


# int8 scalar quantization of the dense vectors, kept in RAM; the originals stay on disk for rescoring (ADR-0018)
QUANTIZATION = ScalarQuantization(scalar=ScalarQuantizationConfig(type=ScalarType.INT8, quantile=0.99, always_ram=True))
# Rescoring is what keeps the ranking exact: the quantized scores only choose the candidates
DENSE_SEARCH_PARAMS = SearchParams(
    quantization=QuantizationSearchParams(rescore=True, oversampling=QUANTIZATION_OVERSAMPLING)
)


def create_hybrid_collection(client: QdrantClient, name: str, dim: int) -> None:
    """A collection with a dense vector (cosine, int8-quantized, originals on disk) and a BM25 sparse vector
    (IDF computed by Qdrant), plus the payload indexes. The schema of every collection created since
    hybrid search (ADR-0016) and quantization (ADR-0018)."""
    client.create_collection(
        collection_name=name,
        vectors_config={DENSE_VECTOR: VectorParams(size=dim, distance=Distance.COSINE, on_disk=True)},
        sparse_vectors_config={SPARSE_VECTOR: SparseVectorParams(modifier=Modifier.IDF)},
        quantization_config=QUANTIZATION,
    )
    ensure_indexes(client, name)


def is_quantized(info: CollectionInfo) -> bool:
    return info.config.quantization_config is not None


def ensure_quantization(client: QdrantClient, name: str) -> bool:
    """Quantize an existing collection in place (no re-index): int8 copies in RAM, originals moved to disk.
    Qdrant builds the quantized vectors in the background; searches keep working meanwhile.
    Returns False if it was already quantized."""
    info = client.get_collection(name)
    if is_quantized(info):
        return False
    named = isinstance(info.config.params.vectors, dict)
    client.update_collection(
        collection_name=name,
        vectors_config={DENSE_VECTOR: VectorParamsDiff(on_disk=True)} if named else None,
        quantization_config=QUANTIZATION,
    )
    return True


_WORD = re.compile(r"\w+")


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def is_duplicate(words: set[str], kept: list[set[str]], threshold: float = DEDUP_JACCARD) -> bool:
    """True if `words` overlaps a kept passage by at least `threshold` (Jaccard): the same text stored
    twice, for example one file uploaded under two names with Replace off (KI-13)."""
    return any(words and len(words & k) / len(words | k) >= threshold for k in kept)


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def ensure_indexes(client: QdrantClient, name: str, info: CollectionInfo | None = None) -> None:
    existing = (info or client.get_collection(name)).payload_schema or {}
    for field, schema in INDEXED_FIELDS.items():
        if field not in existing:
            client.create_payload_index(name, field, schema, wait=True)


def is_hybrid(info: CollectionInfo) -> bool:
    """True for the hybrid schema; False for a collection from before it (one unnamed dense vector)."""
    vectors = info.config.params.vectors
    sparse = info.config.params.sparse_vectors or {}
    return isinstance(vectors, dict) and DENSE_VECTOR in vectors and SPARSE_VECTOR in sparse


class QdrantStorage:
    """Access to one collection, or to an alias of one (the name doesn't change when it's re-indexed)."""

    def __init__(self, url=QDRANT_URL, collection=QDRANT_COLLECTION, dim=EMBED_DIM):
        self.client = QdrantClient(url=url, timeout=30)
        self.collection = collection
        if not self.client.collection_exists(self.collection):
            create_hybrid_collection(self.client, self.collection, dim)
        info = self.client.get_collection(self.collection)
        # Collections created before hybrid search have no sparse vectors: they keep working, dense only
        self.hybrid = is_hybrid(info)
        ensure_indexes(self.client, self.collection, info)  # collections created by 0.1.0 get them too

    def _vector(self, dense: list[float], text: str):
        if not self.hybrid:
            return dense
        return {DENSE_VECTOR: dense, SPARSE_VECTOR: encode_document(text)}

    def upsert(self, ids, vectors, payloads):
        """Store points. In a hybrid collection the BM25 vector is computed here, from payload["text"]."""
        points = [
            PointStruct(id=ids[i], vector=self._vector(vectors[i], payloads[i].get("text") or ""), payload=payloads[i])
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

    def activate(self, doc_id: str, source: str, replace: bool, ingest_id: str, ingested_at: float) -> dict:
        """Make the points of ingestion `ingest_id` searchable and remove what they replace (ADR-0017).

        Removed: the active points of the same document and, with `replace`, of every document named
        `source` (`stale_points_filter`), stored by another ingestion that started before this one.
        Points of ingestions still in progress are left alone. If a newer ingestion of the same document
        or name is already active, this one is superseded: its own points are removed instead, so the
        ingestion started last wins whatever order they finish in. The check runs again after the
        switch, for an ingestion activated at the same time.

        Returns {"deleted": points removed, "superseded": bool}.
        """
        mine = FieldCondition(key="ingest_id", match=MatchValue(value=ingest_id))
        stale = stale_points_filter(doc_id, source, replace)
        newer = FieldCondition(key="ingested_at", range=Range(gt=ingested_at))
        newer_active = Filter(must=[stale, newer], must_not=[mine, INACTIVE])

        def drop_mine() -> dict:
            self.delete(Filter(must=[mine]))
            return {"deleted": 0, "superseded": True}

        if self.count(newer_active):
            return drop_mine()
        # Older versions: points of other ingestions, already active, that didn't start after this one.
        # Points without `ingested_at` (stored before 0.4.0) don't match `newer`, so they are removed too.
        older = Filter(must=[stale], must_not=[mine, INACTIVE, newer])
        deleted = self.count(older)
        self.client.batch_update_points(
            self.collection,
            update_operations=[
                SetPayloadOperation(set_payload=SetPayload(payload={"active": True}, filter=Filter(must=[mine]))),
                DeleteOperation(delete=FilterSelector(filter=older)),
            ],
            wait=True,
        )
        if self.count(newer_active):
            return drop_mine()
        return {"deleted": deleted, "superseded": False}

    def discard_ingest(self, ingest_id: str) -> int:
        """Remove the points of ingestion `ingest_id` that were never activated (after a failed run)."""
        return self.delete(
            Filter(must=[FieldCondition(key="ingest_id", match=MatchValue(value=ingest_id)), INACTIVE])
        )

    def discard_stale_ingests(self, started_before: float) -> int:
        """Remove the points of every ingestion started before `started_before` and never activated."""
        return self.delete(
            Filter(must=[INACTIVE, FieldCondition(key="ingested_at", range=Range(lt=started_before))])
        )

    def list_documents(self) -> list[dict]:
        """One entry per stored document: {"doc_id", "source", "chunks"}, sorted by name, then doc_id.

        Documents ingested by 0.1.0 have no doc_id: they're grouped by name, with doc_id None.
        Reads only the payload fields doc_id and source, SCROLL_PAGE points per request.
        """
        counts: dict[tuple[str | None, str], int] = {}
        offset = None
        while True:
            points, offset = self.client.scroll(
                self.collection,
                scroll_filter=visible(),
                limit=SCROLL_PAGE,
                offset=offset,
                with_payload=["doc_id", "source"],
                with_vectors=False,
            )
            for p in points:
                payload = p.payload or {}
                key = (payload.get("doc_id"), payload.get("source", ""))
                counts[key] = counts.get(key, 0) + 1
            if offset is None:
                break
        docs = [{"doc_id": d, "source": s, "chunks": n} for (d, s), n in counts.items()]
        return sorted(docs, key=lambda d: (d["source"].lower(), d["doc_id"] or ""))

    def effective_mode(self, mode: str | None = None, query_text: str | None = None) -> str:
        """The search a call will actually run: dense when the collection has no sparse vectors,
        when there's no question text, or when the question has no searchable term (only stop words)."""
        mode = mode or SEARCH_MODE
        if mode not in SEARCH_MODES:
            raise ValueError(f"search mode must be one of {SEARCH_MODES}, not {mode!r}")
        if mode == "dense" or query_text is None or not encode_query(query_text).indices:
            return "dense"
        if not self.hybrid:
            log.warning(
                "collection %r has no BM25 vectors: searching dense only. "
                "Re-index it: python -m rag_application.backend.reindex", self.collection
            )
            return "dense"
        return mode

    def search(
        self,
        query_vector,
        top_k: int = 5,
        query_filter: Filter | None = None,
        query_text: str | None = None,
        mode: str | None = None,
        score_threshold: float | None = None,
    ):
        """The top_k chunks for the question, among the points matching `query_filter` (all if None).

        `mode` (default `SEARCH_MODE`): "hybrid" fuses the dense and BM25 results with Reciprocal Rank
        Fusion; "dense" or "sparse" use one of them. BM25 needs `query_text`; see `effective_mode`.

        Then (ADR-0018), in rank order: passages whose embedding has a cosine similarity with the question
        below `score_threshold` (default `SCORE_THRESHOLD`; 0 = off) are dropped, and so are duplicates of a
        better-ranked passage (`is_duplicate`). Twice `top_k` candidates are fetched so that up to `top_k`
        remain; fewer, or none, when the documents have nothing close to the question.
        """
        mode = self.effective_mode(mode, query_text)
        threshold = SCORE_THRESHOLD if score_threshold is None else score_threshold
        query_filter = visible(query_filter)  # never the points of an ingestion in progress (ADR-0017)
        candidates = 2 * top_k
        if not self.hybrid:
            query = {"query": query_vector, "search_params": DENSE_SEARCH_PARAMS}  # one unnamed vector
            vector_name = None
        elif mode == "dense":
            query = {"query": query_vector, "using": DENSE_VECTOR, "search_params": DENSE_SEARCH_PARAMS}
            vector_name = DENSE_VECTOR
        elif mode == "sparse":
            query = {"query": encode_query(query_text), "using": SPARSE_VECTOR}
            vector_name = DENSE_VECTOR
        else:
            depth = max(HYBRID_PREFETCH, candidates)
            query = {
                "prefetch": [
                    Prefetch(
                        query=query_vector, using=DENSE_VECTOR, limit=depth, filter=query_filter, params=DENSE_SEARCH_PARAMS
                    ),
                    Prefetch(query=encode_query(query_text), using=SPARSE_VECTOR, limit=depth, filter=query_filter),
                ],
                "query": FusionQuery(fusion=Fusion.RRF),
            }
            vector_name = DENSE_VECTOR
        # The dense vectors come back only when the threshold needs them: RRF and BM25 scores aren't similarities
        with_vectors = ([vector_name] if vector_name else True) if threshold > 0 else False
        results = self.client.query_points(
            collection_name=self.collection,
            query_filter=query_filter,
            with_payload=True,
            with_vectors=with_vectors,
            limit=candidates,
            **query,
        ).points

        contexts = []
        sources = set()
        citations = []
        kept_words: list[set[str]] = []

        for r in results:
            if len(citations) == top_k:
                break
            payload = getattr(r, "payload", None) or {}
            text = payload.get("text", "")
            source = payload.get("source", "")
            if not text:
                continue
            if threshold > 0:
                vector = r.vector.get(vector_name) if isinstance(r.vector, dict) else r.vector
                if vector is not None and cosine(query_vector, vector) < threshold:
                    continue
            words = _words(text)
            if is_duplicate(words, kept_words):
                continue
            kept_words.append(words)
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
