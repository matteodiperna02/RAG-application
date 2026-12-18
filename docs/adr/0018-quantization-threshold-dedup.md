# 0018. Dense vectors quantized to int8; passages filtered by similarity and deduplicated

- **Status:** Accepted
- **Date:** 2026-12-18

## Context
Two quick wins from the [optimization analysis](../optimization-analysis.md#8-prioritized-plan):

- **0.2, cost ([§ 3.6](../optimization-analysis.md#36-vector-storage-dimensions-and-quantization)).** Each `text-embedding-3-large` vector takes 12 KB as float32, so the RAM Qdrant needs grows quickly with the number of documents and, later, of tenants.
- **0.4, quality ([§ 3.5](../optimization-analysis.md#35-query-understanding)).** The model always receives `top_k` passages, even when some have nothing to do with the question. This is the case behind [ADR-0013](0013-document-library-and-scoped-questions.md): unrelated documents filling the top-k. The same text stored twice can also take two of the five places, for example one file uploaded under two names with *Replace* off (KI-13).

## Decision
- **int8 scalar quantization** of the `dense` vector (`quantile=0.99`, `always_ram=True`), with the float32 originals `on_disk`. Every search rescores its candidates with the originals (`rescore=True`, `oversampling=QUANTIZATION_OVERSAMPLING` = 2.0). This applies to dense-only search and to the dense prefetch of hybrid search. New collections are created this way. An existing collection is updated in place, without a copy, by `python -m rag_application.backend.reindex --quantize`.
- **Similarity threshold.** `search` drops passages whose embedding has a cosine similarity with the question below `SCORE_THRESHOLD` (0.20, `RAG_SCORE_THRESHOLD`; 0 turns it off), even if fewer than `top_k` passages remain. The rule applies in every search mode and to passages found by BM25 too: RRF and BM25 scores aren't similarities, so the dense vectors of the candidates are returned with them and the cosine is computed in the backend.
- **Deduplication.** In rank order, a passage whose set of words overlaps a better-ranked kept passage by at least `DEDUP_JACCARD` (0.8, Jaccard) is skipped. Consecutive chunks share only `CHUNK_OVERLAP` of `CHUNK_SIZE` tokens, far below 0.8, so neighbours are not affected.
- `search` fetches `2 × top_k` candidates, so that up to `top_k` remain after both filters.
- When no passage remains, the prompt says "(none: nothing in the documents is close to the question)", and the model answers that the documents don't contain the answer.

## Calibration and measurement
On the golden set (18 chunks, 60 questions), embedded once and analysed offline:

| Threshold | Relevant passages kept | Irrelevant passages dropped | Questions losing their only relevant passage |
|---|---|---|---|
| 0.15 | 100 % | 44 % | 0 |
| **0.20** | **100 %** | **60 %** | **0** |
| 0.25 | 98.3 % | 73 % | 1 |
| 0.30 | 89.8 % | 84 % | 5 |

Relevant passages score between 0.23 and 0.63. The best passage for an out-of-scope question scores between 0.28 and 0.54, so the threshold can't detect out-of-scope questions on its own: refusal stays the model's job.

`run --no-judge` with the change, against the hybrid run of 0.4.0 (details in [development.md § 7.7](../development.md#77-similarity-threshold-and-quantization-040)): no regression in `check`. Recall@5 stays at 1.000, refusals are correct at 1.000 and false refusals stay at 0.000, and the answer prompt is 7 % shorter (1518 → 1415 tokens). Recall@1 and MRR moved, from 0.500 to 0.557 and from 0.758 to 0.786. But a second run with the threshold off moved them as much (0.575, 0.789), so these changes are noise between runs, not an effect of this decision. The noise comes from ties in RRF and from small variations in the OpenAI embeddings.

Quantization can't be measured on this corpus, because Qdrant searches collections this small without the HNSW index. Offline, int8 without rescoring would change the top-5 order for 11 of the 60 questions and the top-1 for 1 of them. That is why rescoring is required. An integration test checks that quantized search returns the exact top-k.

## Consequences
- Dense vectors take 4 times less RAM (about 3 KB per chunk instead of 12 KB); the originals stay on disk, and the quantized vectors are built in the background.
- The model receives fewer passages that don't concern the question: fewer tokens, and fewer unrelated documents shown as sources.
- A question with nothing close in the documents gets no passages, and the model says so.
- Each search returns `2 × top_k` dense vectors with the payloads, about 120 KB for `top_k = 5`. This is negligible next to the embedding request.
- The threshold depends on the embedding model. It must be calibrated again whenever `EMBED_MODEL` or `EMBED_DIM` changes, and when the golden set grows.
- Differences of about 0.08 in recall@1 between two runs are noise. Comparisons of ranking changes need several runs, or a larger golden set (plan item 1.1b).

## Alternatives considered
- **Binary quantization:** 32 times less RAM, but more loss, and it needs more oversampling. It is planned together with reduced dimensions at the next re-index (plan item 3.4).
- **A threshold in Qdrant (`score_threshold` on the dense prefetch):** no vectors would be returned, but it would filter only the dense half; passages found by BM25 alone would still pass.
- **MMR (Qdrant's diversity query):** it needs a dense query, so it doesn't apply to RRF fusion. It also penalizes related passages from the same section, which multi-page questions need.
- **A dynamic threshold (relative to the best score):** it reacts to the question, but on this corpus a fixed threshold already keeps every relevant passage. To be revisited with a larger golden set.
