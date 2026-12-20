# 0020. Reranking with a local cross-encoder (bge-reranker-v2-m3, int8, 10 candidates)

- **Status:** Accepted
- **Date:** 2026-12-20

## Context
After hybrid search ([ADR-0016](0016-hybrid-search-bm25-rrf.md)), ranking was still the weak point on golden set v2 ([development.md § 7.8](../development.md#78-golden-set-v2-and-its-baseline-050)): the right page came first for 57 % of the questions (recall@1 0.570, MRR 0.767). Search compares the question and each passage through separate vectors. A cross-encoder reads the question and the passage together and ranks them better, but it is too slow to run on the whole collection, so it reorders a short list of candidates ([optimization analysis § 3.2](../optimization-analysis.md#32-reranking), plan item 1.4).

The user chose a **local** model instead of a hosted reranker API, so that documents don't go to another processor and there is no per-call cost.

## Decision
- **Library:** fastembed's `TextCrossEncoder` (Apache-2.0), which runs ONNX models on the CPU without PyTorch. The model is downloaded once into `RAG_MODELS_DIR` (`models/`, git-ignored): `start.sh` does it before starting the backend, and the backend loads it in a background thread at startup.
- **Model:** `BAAI/bge-reranker-v2-m3-int8` (Apache-2.0, 0.57 GB, multilingual, long context). Relevance is the sigmoid of its logit, from 0 to 1, stored on each citation as `rerank_score`.
- **Pipeline:** search returns `RAG_RERANK_CANDIDATES` (**10**) passages, after the cosine threshold and deduplication of [ADR-0018](0018-quantization-threshold-dedup.md). The reranker keeps the best `top_k`, in a new Inngest step `rerank` between `embed-and-search` and `llm-answer`. An optional threshold `RAG_RERANK_THRESHOLD` drops passages below a relevance; it is off (0), because it isn't calibrated yet.
- **Licensing guard:** `rerank.check_model` refuses models unknown to fastembed and models whose license forbids commercial use, because the project is offered as a service ([ADR-0019](0019-agpl-license.md)). For example, fastembed offers `jina-reranker-v2-base-multilingual`, which is CC-BY-NC.
- **Off switch:** `RAG_RERANK_MODEL=none` restores search-only ranking. The evaluation takes `--rerank-model`, `--rerank-candidates` and `--rerank-threshold`, and records them in the report.

## Alternatives considered

Measured offline, at no cost, by letting each model rerank all 43 pages for the 115 answerable golden questions. Search played no part in this comparison. Hybrid search on the same set scores recall@1 0.570, MRR 0.767, recall@5 0.978.

| Model | License | recall@1 | MRR | recall@5 | Time for 43 pages |
|---|---|---|---|---|---|
| `Xenova/ms-marco-MiniLM-L-12-v2` | Apache-2.0 | 0.578 | 0.755 | 0.917 | 0.8 s |
| `jinaai/jina-reranker-v1-turbo-en` | Apache-2.0 | 0.565 | 0.750 | 0.909 | 0.5 s |
| **`BAAI/bge-reranker-v2-m3-int8`** | Apache-2.0 | **0.626** | **0.791** | 0.935 | 5.6 s |

The two small models alone ranked worse than hybrid search, so only bge-reranker-v2-m3 was measured in the real pipeline. Hosted rerankers were excluded by the choice above. An LLM as reranker would be slower and paid per call.

## Measurement
`evaluation run --no-judge` on golden set v2, against the baseline of § 7.8, which was recorded without reranking:

| Metric | Baseline | 10 candidates | 20 candidates |
|---|---|---|---|
| recall@1 | 0.570 | **0.622** | 0.622 |
| MRR | 0.767 | **0.794** | 0.783 |
| nDCG@5 | 0.814 | **0.840** | 0.823 |
| recall@5 | 0.978 | **0.978** | 0.948 |
| False refusals | 0.009 | 0.017 | 0.035 |
| Retrieval latency p50 / p95 | 0.19 / 0.25 s | 1.60 / 2.77 s | 2.49 / 3.96 s |

- **With 10 candidates**, 25 questions rank the right page higher and 16 lower. `check` reports no regression. MRR by type: `keyword` 0.833 → 0.962, `fact` 0.735 → 0.771, `multi_page` 0.917 → 1.000. Three types lose a little: `paraphrase` 0.778 → 0.747, `table` 0.815 → 0.781 and `multi_doc` 0.728 → 0.675. On the other hand, `md-04` and `md-08` now retrieve both of their documents. One answerable question is newly refused (`ar25-12`): its page drops out of the top 5.
- **With 20 candidates** it is worse. More candidates give the reranker more chances to prefer a 2024 annual report page to the right 2025 one (`ar25-01`, `ar25-02`, `ar25-07` and `ar25-12` drop out of the top 5).
- Recall@1 varies by up to ~0.08 between runs of the same code (§ 7.6). The MRR and nDCG gains are consistent with the offline comparison.

## Consequences
- Better first-ranked passages, mostly for codes, names and exact facts. Each question costs about **+1.4 s** on a laptop CPU, which takes a question from about 1.6 s to about 3 s end to end.
- The backend needs about 0.6 GB of disk and about 1 GB of RAM for the model. The first start downloads it. Without network access, run `python -m rag_application.backend.rerank` once where the network is available, or copy `models/`.
- The reranker doesn't solve the confusion between documents with the same structure and different years. That needs metadata filters (optimization-analysis § 3.5).
- `eval/baseline.json` stays the search-only baseline until a judged run with reranking replaces it. `check` compares against it without regressions.
- The candidates count and the threshold should be measured again when the golden set or the chunking changes (§ 3.3 of the analysis).
