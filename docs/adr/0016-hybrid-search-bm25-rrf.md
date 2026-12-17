# 0016. Hybrid search: dense + BM25 in one collection, fused with RRF, behind an alias

- **Status:** Accepted
- **Date:** 2026-12-17

## Context
Search used only the OpenAI embedding of each chunk ([ADR-0002](0002-qdrant-as-vector-store.md), [ADR-0003](0003-openai-models.md)). Dense embeddings capture meaning, but they are weak on exact tokens such as contract numbers, article references, error and part codes, names and amounts, which are frequent in business documents. The 0.3.0 evaluation baseline ([ADR-0015](0015-offline-evaluation-suite.md)) shows that ranking is the weak point: recall@1 is 0.396 and MRR is 0.682.

Changing the schema of the collection needs a migration of the data already stored. It shouldn't need new OpenAI calls, and the app's collection name shouldn't change ([optimization-analysis.md § 3.1](../optimization-analysis.md#31-hybrid-search-dense--sparse-bm25-fused-with-rrf)).

## Decision
- **One collection, two named vectors:** `dense` (the OpenAI embedding, cosine) and `bm25` (sparse, `Modifier.IDF`, so Qdrant computes the inverse document frequency from the collection and keeps it current).
- **Hybrid search in one request:** two `Prefetch` queries (dense and BM25, `HYBRID_PREFETCH` = 50 candidates each, both with the scope filter) fused with Reciprocal Rank Fusion (`FusionQuery(Fusion.RRF)`). `RAG_SEARCH_MODE` selects `hybrid` (default), `dense` or `sparse`, so the evaluation can compare them.
- **BM25 vectors computed locally** by `backend/sparse.py`. A document vector holds the BM25 term-frequency part of each term; a query vector holds 1 per distinct term; Qdrant multiplies them with IDF. Tokens are lowercased words without English stop words, Snowball-stemmed when alphabetic, plus codes kept whole (`msa-2024-0117`, `hxp-20`, `12.3`, `184,000`). Each token is mapped to a 32-bit index by a stable hash (BLAKE2b).
- **`QdrantStorage` owns the sparse half:** `upsert` computes the BM25 vector from `payload["text"]`, and `search` takes the question text. The ingest function, the evaluation and the tests pass the same arguments as before, plus `query_text` for search.
- **Compatibility:** a collection created before this change (one unnamed vector) is detected and keeps working, searched dense only, with a warning telling the user to re-index it. The search also falls back to dense when there's no question text or the question has only stop words.
- **Re-index behind an alias** (`python -m rag_application.backend.reindex`): copies every point into a new physical collection `<name>_vN` with the current schema. It reuses the stored dense vectors (no OpenAI call) and recomputes BM25 from the stored text. It checks the point counts, then points the name at the new collection: an atomic alias switch when the name is already an alias. The first time, the original collection is snapshotted to `qdrant_backups/`, deleted and replaced by the alias. The same tool applies any later change to the BM25 encoder.

## Consequences
- Exact codes and rare terms now count in retrieval, scoped searches keep working, and the query function still makes one embeddings call and one Qdrant call.
- Measured with the evaluation suite against the dense baseline (`run --no-judge --search-mode hybrid`): recall@1 0.396 → 0.500, MRR 0.682 → 0.758, nDCG@5 0.763 → 0.820, no regression; the largest gain is on keyword questions (MRR 0.731 → 0.870). On this small corpus BM25 alone ranks better still (MRR 0.814), because most golden questions reuse the documents' words; hybrid stays the default for questions phrased differently from the text, to be re-checked when the golden set grows ([development.md § 7.4](../development.md#74-hybrid-search-against-the-baseline-040)).
- Existing installations must run the re-index once; until then they search dense only, as before.
- Stemming and stop words are English. Documents in other languages still match on exact words and codes, but plurals and verb forms don't match each other (KI-14). The language is one setting (`BM25_LANGUAGE`) per collection.
- Any change to the encoder or to the BM25 settings needs a re-index: the stored vectors and the query vectors must come from the same encoder. `ENCODER_VERSION` is recorded in evaluation reports.
- During the first re-index of a collection, the name doesn't exist for a few milliseconds (between deleting the collection and creating the alias). Later re-indexes switch atomically. Writes during a re-index are detected by the count check, and nothing is switched.
- Payloads are unchanged, so `interfaces.md` keeps its payload contract. The vector part of the collection's contract changes: `dense` and `bm25` instead of one unnamed vector.

## Alternatives considered
- **`fastembed`'s `Qdrant/bm25` model:** the same output format, but it downloads its files from Hugging Face on first use (no network in unit tests, an extra step in containers), and it brings `onnxruntime`. The local encoder is about 60 lines and only adds `snowballstemmer`.
- **Learned sparse models (SPLADE, BGE-M3 sparse):** better recall than BM25, but they need a model at ingest and at query time (CPU latency or a GPU). They can replace `bm25` later behind the same alias mechanism.
- **Weighted score fusion (e.g. 0.7 dense + 0.3 BM25):** needs calibrated scores and a tuned weight. RRF uses only ranks and works without tuning; Qdrant also offers distribution-based fusion (DBSF), which can be tried with the evaluation suite.
- **A separate keyword engine (Elasticsearch, OpenSearch, Postgres full text):** another system to run and keep in sync, and the fusion would happen in application code.
- **Re-ingesting every PDF into the new collection:** simpler code, but it pays the embeddings again and needs every PDF on disk. Copying the stored vectors needs neither.
- **Keeping the old unnamed vector and adding only a sparse one:** Qdrant can't add a vector to an existing collection's schema, so a new collection was needed anyway.
