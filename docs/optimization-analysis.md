# Optimization analysis

| | |
|---|---|
| **Applies to** | Version 0.3.0; status notes updated through 0.4.0 (2026-12-19) |
| **Date** | 2026-12-17 |
| **Purpose** | What can be optimized in the product, why, how, and in which order |
| **Related** | [architecture.md](architecture.md) · [known-issues.md](known-issues.md) · [future-features.md](future-features.md) · [ADRs](adr/README.md) |

This document reviews the current system against the needs of a hosted SaaS: answer quality, latency, cost, scalability, security and operations. Each item names the problem, where it is in the code, the proposed change, how to implement it, and its trade-offs. A prioritized plan is in [§ 8](#8-prioritized-plan).

Nothing here is decided yet. When an item is scheduled, it moves to the [roadmap](known-issues.md#2-roadmap), and a significant design change gets an ADR.

---

## Contents

1. [Summary](#1-summary)
2. [Measure first: retrieval and answer evaluation](#2-measure-first-retrieval-and-answer-evaluation)
3. [Better vector search and retrieval quality](#3-better-vector-search-and-retrieval-quality)
4. [Ingestion pipeline](#4-ingestion-pipeline)
5. [Query latency and cost](#5-query-latency-and-cost)
6. [Cloud and SaaS architecture](#6-cloud-and-saas-architecture)
7. [Security, compliance and licensing](#7-security-compliance-and-licensing)
8. [Prioritized plan](#8-prioritized-plan)

---

## 1. Summary

The core is solid for a single tenant: idempotent ingestion, page-level citations, verifiable evidence, traced workflows and a fast test suite. The main gaps for a SaaS fall into four groups.

| Area | Current state | Main gap | Highest-value change |
|---|---|---|---|
| **Retrieval quality** | Dense search only, 1000-token chunks, fixed top-k, no evaluation | Exact terms (codes, names, numbers) and long chunks dilute similarity; no way to know whether a change helps | An evaluation set first, then hybrid search (dense + BM25) and a reranker |
| **Latency** | ~2.7 s per question, no streaming; `embed-and-search` alone takes ~1.6 s | Extra Qdrant round-trips on every step; answer arrives all at once | Reuse the Qdrant client; stream the answer |
| **Cost and footprint** | 3072-dim float32 vectors (12 KB each); every query embeds and calls the LLM | Vector RAM grows fast with tenants; repeated questions are paid again | Vector quantization or reduced dimensions; question and answer caching |
| **Cloud readiness** | One host, local file paths in events, dev-mode Inngest, polling through an internal API, no auth, Streamlit UI | Can't run UI and backend apart (KI-5), can't serve several customers, no isolation | Object storage, a public API with auth, tenant-scoped data, Inngest Cloud or self-hosted, a web frontend |

Two findings need attention before any public launch, whatever else is chosen:

- **PyMuPDF is AGPL-licensed** ([§ 7.3](#73-licensing-pymupdf-is-agpl)). Offering the product over a network triggers the AGPL's source-disclosure obligations unless a commercial license is bought or the dependency is replaced. *Decided on 2026-12-19: the project itself is AGPL-3.0 ([ADR-0019](adr/0019-agpl-license.md)).*
- **The UI reads run results through the Inngest dev server's internal GraphQL API** ([ADR-0014](adr/0014-poll-runs-through-graphql.md)), which does not exist in Inngest Cloud. The result path must be redesigned for production ([§ 6.4](#64-getting-results-back-to-the-client)).

---

## 2. Measure first: retrieval and answer evaluation

> **Status: implemented** on 2026-12-17 ([ADR-0015](adr/0015-offline-evaluation-suite.md), how to use it: [development.md § 7](development.md#7-evaluation)). Baseline of 0.3.0: recall@1 0.396, MRR 0.682, nDCG@5 0.763, recall@5 1.000; faithfulness, relevance and correctness 1.000; evidence located 1.000; correct refusals 1.000, false refusals 0.000. Ranking is the weak point. Recall@5 and the answer scores are saturated on the current golden set (60 questions, 19 chunks), so the set has to grow before chunking changes (§ 3.3) can be measured. **Grown on 2026-12-19** (plan item 1.1b): 128 questions over 8 documents, with `paraphrase` and `table` questions and near-miss refusals; new baseline recall@1 0.570, MRR 0.767, recall@5 0.978, correctness 0.965, correct refusals 0.923 ([development.md § 7.8](development.md#78-golden-set-v2-and-its-baseline-050)).

**Problem.** There is no measurement of retrieval or answer quality. Every change in § 3 (chunk size, hybrid search, reranking, embedding dimensions, quantization) can improve one kind of question and degrade another. Without numbers, changes are guesses.

**Proposal.** An offline evaluation suite, run on demand and before each release.

| Layer | Metric | How |
|---|---|---|
| Retrieval | Recall@k, MRR, nDCG@k | For each question, the chunk(s) or page(s) that contain the answer. Compare the ranked results of `QdrantStorage.search` with them. |
| Answer | Faithfulness (every claim supported by the passages), answer relevance, correctness vs. a reference answer | LLM-as-judge with a fixed rubric, or a library such as RAGAS or DeepEval. |
| Evidence | Share of quotes located in the PDF | Already measurable: `find_evidence(...).not_found` in `ui/evidence.py`. |
| Refusal | Share of out-of-scope questions correctly answered with "not in the documents" | A set of questions with no answer in the corpus. |
| Cost and latency | Tokens and seconds per question, p50 / p95 | From the Inngest traces or from the eval run itself. |

**Implementation.**

1. Build a golden set of 50–200 questions over a representative corpus (contracts, manuals, reports), with the expected pages and a reference answer. Generate a first draft with an LLM from the chunks, then review it by hand.
2. Add `tests/eval/` with a marker `eval` (paid, opt-in like `openai`) and a script that writes a report (`eval/results/<date>-<git sha>.json`) so runs can be compared.
3. Use a dedicated Qdrant collection for the eval corpus, so results don't depend on what is in `docs`.
4. Record the baseline of 0.3.0 before changing anything.

**Effort:** 2–4 days. **Dependency for:** every item in § 3.

---

## 3. Better vector search and retrieval quality

Items are ordered by expected impact on answer quality per unit of effort.

### 3.1 Hybrid search: dense + sparse (BM25), fused with RRF

> **Status: implemented** on 2026-12-17 ([ADR-0016](adr/0016-hybrid-search-bm25-rrf.md); re-index: [development.md § 6.5](development.md#65-re-index-the-collection)). Two choices differ from the plan below: BM25 vectors come from a local encoder (`backend/sparse.py`) instead of `fastembed`, which downloads its model at run time; and the re-index copies the stored embeddings instead of re-ingesting, so it costs nothing. **Measured on the golden set:** recall@1 0.396 → 0.500, MRR 0.682 → 0.758, nDCG@5 0.763 → 0.820, no regression ([development.md § 7.4](development.md#74-hybrid-search-against-the-baseline-040)).

**Problem.** Dense embeddings capture meaning but are weak on exact tokens: contract numbers, article references ("art. 12.3"), product codes, names, acronyms, amounts. These are common in business documents. Today `search()` in `backend/vector_db.py` uses only the dense vector.

**Proposal.** Store a sparse BM25 vector next to the dense one and fuse the two result lists with Reciprocal Rank Fusion, in one Qdrant request through the Query API's `prefetch`.

**Implementation.**

1. Create a new collection with **named vectors**: `dense` (the OpenAI embedding) and `bm25` (sparse, with `modifier=Modifier.IDF` so Qdrant computes IDF server-side).
2. Compute sparse vectors with `fastembed`'s `Qdrant/bm25` model (CPU, no API cost) at ingest, in `embed-and-upsert-N`, and for the question in `embed-and-search`.
3. Search:

   ```python
   from qdrant_client import models

   client.query_points(
       collection_name=COLLECTION,
       prefetch=[
           models.Prefetch(query=dense_vec, using="dense", limit=50, filter=scope),
           models.Prefetch(query=models.SparseVector(**bm25_vec), using="bm25", limit=50, filter=scope),
       ],
       query=models.FusionQuery(fusion=models.Fusion.RRF),
       limit=top_k,
       with_payload=True,
   )
   ```

4. Migrate without downtime: create `docs_v2`, re-ingest every document into it (the PDFs are in `uploads/`), then switch a **collection alias** (`docs` → `docs_v2`). The code always queries the alias. The same mechanism serves every later change that needs re-indexing (§ 3.4, § 3.6).

**Trade-offs.** One more model in the backend process (small), a re-index, slightly larger points. Measured gains on keyword-heavy questions are usually large; on purely semantic questions, neutral.

**Effort:** 2–3 days including the migration tooling.

### 3.2 Reranking

> **Status: implemented** on 2026-12-20 ([ADR-0020](adr/0020-local-cross-encoder-reranking.md)): local `bge-reranker-v2-m3` (int8, fastembed, CPU) on 10 candidates, as a step `rerank`. Measured: recall@1 0.570 → 0.622, MRR 0.767 → 0.794, recall@5 unchanged, about +1.4 s per question. The relevance threshold exists (`RAG_RERANK_THRESHOLD`) but is off until calibrated. 20 candidates measured worse than 10.

**Problem.** The top-k from a vector index is ordered by embedding similarity, which is a coarse signal. With `top_k=5`, a relevant chunk ranked 8th never reaches the model.

**Proposal.** Retrieve more candidates (30–50) and reorder them with a cross-encoder reranker, which reads question and passage together, then send the best `top_k` to the LLM.

| Option | Pros | Cons |
|---|---|---|
| Hosted reranker API (e.g. Cohere Rerank, Voyage, Jina) | Best quality, no infrastructure | Another vendor, documents leave to a second processor, per-call cost |
| Open-source cross-encoder (e.g. `bge-reranker-v2-m3`) | Data stays in-house, no per-call cost | Needs a GPU or accepts ~100–300 ms CPU latency for 30 candidates |
| LLM as reranker | No new vendor | Slower and more expensive than a dedicated model |

**Implementation.** A new step `rerank` between `embed-and-search` and `llm-answer`, so it is traced and retried on its own. `search()` gets a `candidates` parameter; `top_k` keeps its meaning (passages sent to the model). Add a relevance threshold on the reranker score so irrelevant passages are dropped even when fewer than `top_k` remain: this also addresses the case behind [ADR-0013](adr/0013-document-library-and-scoped-questions.md) (unrelated documents filling the top-k).

**Effort:** 1–2 days. Usually the single largest quality gain after hybrid search.

### 3.3 Chunking: smaller, structure-aware chunks with a parent window

**Problem.** Chunks are 1000 tokens with 200 overlap (`config.py`), split per page with `SentenceSplitter` ([ADR-0005](adr/0005-page-aware-chunking.md)).

- A 1000-token chunk mixes several topics, so its embedding is an average and matches specific questions weakly.
- The 200-token overlap produces near-duplicate neighbours that can take two of the five top-k places with the same content.
- A paragraph cut by a page break becomes two chunks.
- Headings, tables and lists are flattened by `pypdf` text extraction.

**Proposal: small-to-big retrieval.**

1. Index small chunks (about 200–400 tokens, aligned to sentences and paragraphs) for precise matching.
2. Store with each one a reference to its parent window (the section, or about 1000–1500 tokens around it).
3. Send the parent window to the LLM, deduplicated when two hits share a parent.

**Structure-aware parsing.** Prefix each chunk with its document title and section heading path ("Contract X › 4. Termination › 4.2 Notice") before embedding. For layout-heavy PDFs (tables, columns), evaluate a layout-aware parser (Docling, Unstructured, or a cloud document-analysis service) instead of `PDFReader`.

**Cross-page chunks.** Chunk the whole document and keep, for each chunk, the page range it spans (`page_start`, `page_end`) instead of a single `page`. The evidence viewer already searches several pages.

**Trade-offs.** About 3× more points per document (more vector storage: see § 3.6). Re-index required (alias switch, § 3.1).

**Effort:** 2–4 days, validated with the eval set.

### 3.4 Contextual chunk enrichment

**Problem.** A chunk often lacks the context needed to be found: "The fee is 3 %" doesn't say which contract or which fee.

**Proposal.** At ingest, generate one or two sentences that situate each chunk in its document (with a cheap LLM, given the document and the chunk) and prepend them to the chunk text before embedding and before BM25 indexing. Published results of this technique ("contextual retrieval") show a large reduction in retrieval failures, larger still when combined with hybrid search and reranking.

**Implementation.** A step per batch (`contextualize-N`) before `embed-and-upsert-N`. The document text is the same for every chunk, so use the provider's **prompt caching** to pay for it once per document instead of once per chunk. Store the generated context in the payload (`context`), separate from `text`, so the evidence quotes still refer to the original text.

**Trade-offs.** An LLM call per chunk at ingest (cost and time), mitigated by caching and by a cheap model. Ingestion becomes non-deterministic: store the generated context so re-indexing doesn't regenerate it.

**Effort:** 2 days.

### 3.5 Query understanding

| Technique | Solves | Cost |
|---|---|---|
| **Query rewriting with chat history** | Follow-ups such as "and the second one?" (KI-6): rewrite into a standalone question before retrieval | One small LLM call per follow-up |
| **Multi-query** | Vague or broad questions: 2–3 reformulations, results merged with RRF | One LLM call + N searches |
| **HyDE** (hypothetical answer embedded instead of the question) | Questions phrased very differently from the documents | One LLM call |
| **Metadata extraction** | "In the 2024 report…": turn it into a payload filter (`year`, `doc_type`) | Needs that metadata at ingest |
| **Similarity threshold / dynamic k** | Passages unrelated to the question still sent to the model | None; needs calibration on the eval set |
| **MMR or deduplication** | Near-duplicate passages from overlapping chunks | Negligible |

> **Status: similarity threshold and deduplication implemented** on 2026-12-18 ([ADR-0018](adr/0018-quantization-threshold-dedup.md)). The threshold (cosine 0.20) keeps every relevant passage of the golden set and drops 60 % of the others. It doesn't detect out-of-scope questions, whose best passages score up to 0.54. Deduplication skips passages with ≥ 0.8 word overlap.

Recommended order: query rewriting (it is also the conversation feature), then threshold and deduplication, then multi-query if the eval shows recall problems on broad questions.

### 3.6 Vector storage: dimensions and quantization

**Problem.** `text-embedding-3-large` produces 3072 float32 values: **12 KB per vector**, before the HNSW graph. For a SaaS the RAM needed grows with every tenant.

| Chunks stored | Float32, 3072 dims | Float32, 1024 dims | Int8 scalar quantization, 3072 dims | Binary quantization, 3072 dims |
|---|---|---|---|---|
| 100 000 | 1.2 GB | 0.4 GB | 0.3 GB | 0.04 GB |
| 1 000 000 | 12.3 GB | 4.1 GB | 3.1 GB | 0.4 GB |
| 10 000 000 | 123 GB | 41 GB | 31 GB | 3.8 GB |

(Raw vector size only; the HNSW index and payloads add to it. With quantization, the original vectors stay on disk for rescoring.)

**Options, which can be combined:**

1. **Reduce dimensions.** OpenAI's `text-embedding-3` models accept a `dimensions` parameter (Matryoshka representation): 1024 or 1536 dimensions keep most of the quality at a third or a half of the size. One parameter in `embed_texts` and `EMBED_DIM`.
2. **Scalar quantization (int8)** in Qdrant: 4× less RAM, negligible quality loss, keep originals `on_disk=True`.
3. **Binary quantization** in Qdrant: 32× less RAM. Works well with high-dimensional OpenAI embeddings when combined with **oversampling and rescoring** (`QuantizationSearchParams(rescore=True, oversampling=2.0–3.0)`).
4. **`text-embedding-3-small`** (1536 dims): several times cheaper per token at ingest, lower quality; decide with the eval set.

> **Status: scalar quantization implemented** on 2026-12-18 ([ADR-0018](adr/0018-quantization-threshold-dedup.md)): int8, originals on disk, rescoring with 2× oversampling; `reindex --quantize` updates an existing collection in place. Reduced dimensions and binary quantization are still open (plan item 3.4).

**Recommendation.** Keep `text-embedding-3-large`, add scalar quantization now (no re-index needed: it is a collection config update), and evaluate 1024 dimensions + binary quantization with rescoring at the next re-index.

**Also:** a different embedding provider (Voyage, Cohere, open-source models such as BGE-M3, which also produces sparse vectors) is a valid option once the eval set exists. The choice should be driven by recall on the golden set and by data-processing terms, not by benchmarks on public datasets.

### 3.7 Index tuning for multi-tenancy

When the collection holds many tenants (§ 6.3), mark the tenant field as a tenant index (`KeywordIndexParams(type="keyword", is_tenant=True)`) and configure HNSW with `payload_m` and `m=0` for the global graph, so Qdrant builds per-tenant graphs. Filtered searches then stay fast and exact even for small tenants.

---

## 4. Ingestion pipeline

> **Status: § 4.1, § 4.2 and § 4.3 implemented** on 2026-12-18 ([ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md)). Two choices differ from the plan below. First, the chunk store is a local folder (`chunks/<doc_id>.json`) behind three functions, ready to be moved to object storage with § 6.2. Second, overlapping ingestions of the same name aren't serialized: Inngest concurrency counts steps, so a per-name key would serialize a run's own batches. The ingestion started last wins instead. Flow control (§ 6.5, KI-8) and the shared Qdrant client (§ 5.1) were done at the same time. § 4.4 and § 4.5 are still open.

### 4.1 Parallel batches

**Problem.** `embed-and-upsert-N` steps run one after the other (`backend/main.py`), so a 600-page PDF waits for 6 sequential OpenAI calls.

**Proposal.** Run batches in parallel with the SDK's parallel step support (`ctx.group.parallel`), bounded by a concurrency limit per tenant and a global throttle on the embeddings API ([ADR-0010](adr/0010-batched-ingestion-steps.md) already lists this). Ingestion time becomes roughly that of the slowest batch.

### 4.2 Don't depend on an in-process parse cache

**Problem.** Batches read chunks from `load_and_chunk_pdf_cached`, an `lru_cache(maxsize=4)` in the backend process. In a cloud deployment with several replicas, each step can land on a different instance, so the PDF would be re-parsed for almost every batch. Each batch also re-hashes the whole file (`file_sha256`).

**Proposal.** In `load-and-chunk`, write the chunks (text, pages, headings) as one JSON or Parquet object to object storage (`chunks/<doc_id>.json`), and have each batch read its slice. The hash check becomes a check of the object's key. This also makes re-indexing (§ 3.1) possible without re-parsing PDFs.

### 4.3 Store then switch, instead of delete then store

**Problem.** KI-12: with *Replace* on, `delete-old` removes the old version before the new one is stored, so the document is missing or partial during re-ingestion, and stays partial if a later batch fails. Acceptable for one local user; not for a team.

**Proposal.** The alternative already described in [ADR-0012](adr/0012-content-hash-document-identity.md): store the new points tagged with `ingest_id` and `active=false`, then, in a final `activate` step, flip `active` on the new points and delete the old ones. Searches filter on `active=true`. A failed run leaves inactive points, removed by an `on_failure` handler or a periodic sweep.

### 4.4 OCR and more formats

KI-3: scanned PDFs produce 0 chunks. Detect pages without a text layer and send only those to OCR: OCRmyPDF/Tesseract (self-hosted, free), a cloud document-analysis service (better on tables and handwriting), or a vision-capable LLM for complex layouts. Then DOCX, PPTX, HTML and e-mail, which business customers will expect.

### 4.5 Bulk ingestion cost

For large initial imports (a customer onboarding thousands of documents), OpenAI's Batch API halves embedding cost in exchange for asynchronous completion (within 24 h). Offer it as a "bulk import" mode, not for interactive uploads.

---

## 5. Query latency and cost

The demo trace ([demo.md § 2.4](demo.md#24-run-trace)) shows **2.7 s** end to end: `embed-and-search` 1.6 s, `llm-answer` 0.9 s, plus polling.

### 5.1 Reuse the Qdrant client (quick win)

> **Status: implemented** on 2026-12-18 with [ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md): one `QdrantStorage` per backend process (`main.storage()`). Collection and index creation still happen on first use, once per process.

**Problem.** Every step creates `QdrantStorage()`, whose constructor creates a new HTTP client, calls `collection_exists`, then `get_collection` to check the payload indexes ([vector_db.py](../src/rag_application/backend/vector_db.py)). That is 2–3 extra round-trips and a new connection on every question and every batch.

**Proposal.** Create the client once per process (module-level or FastAPI lifespan), and move collection and index creation to startup or to a migration command. Expected saving: tens to hundreds of milliseconds per step, more with a remote Qdrant over TLS.

**Effort:** a few hours; covered by the existing integration tests.

### 5.2 Stream the answer

**Problem.** The UI waits for the whole run and shows the answer at once. Perceived latency is the full LLM time; with longer answers or larger models, several seconds of blank screen.

**Proposal.** Stream tokens to the client. Two ways:

- **Keep Inngest on the query path** and publish partial output through Inngest Realtime (publish/subscribe from inside the function). Traces and retries stay, but streaming has to be built around `step.ai.infer` (which returns the full response), for example by calling the model inside a `step.run` with streaming and publishing chunks.
- **Move the query path out of Inngest** to a direct streaming endpoint (Server-Sent Events) in FastAPI, with LLM tracing from an observability tool (§ 6.8), and keep Inngest for ingestion and other background work. This supersedes [ADR-0006](adr/0006-ui-talks-to-backend-through-inngest.md) for queries only.

**Recommendation.** The second: interactive Q&A is a request/response workload that needs low latency and streaming, while durable execution matters most for long, multi-step ingestion. The structured JSON answer ([ADR-0007](adr/0007-structured-answer-with-evidence.md)) can still be streamed: stream the `answer` field as it is generated and parse `evidence` at the end, or emit evidence after the answer as a second event.

### 5.3 Caching

| Cache | Key | Saves |
|---|---|---|
| Question embedding | Normalized question text + embedding model | One embeddings call for repeated questions (FAQ-like usage) |
| Full answer | Normalized question + scope (`doc_ids`) + collection version + prompt version | The LLM call. Invalidate when a document in scope changes |
| Semantic answer cache | Question embedding similarity above a high threshold | More hits, but a risk of serving a subtly different question's answer; use only with a strict threshold and per tenant |
| Provider prompt caching | Static prefix (system prompt and instructions) | Input tokens; keep the static part at the start of the prompt and the passages and question after it |

A Redis instance (managed) holds the first two; keys always include the tenant.

### 5.4 Model selection and routing

- Keep model names in configuration and evaluate newer cost-efficient models on the eval set as they ship; the answer format needs strict structured output support.
- Route by difficulty: a small model for simple lookups, a larger one for multi-document synthesis or when the small model returns no evidence.
- Put the LLM behind a thin provider interface (or a gateway such as LiteLLM) so models from other providers can be tested and used as fallback during an outage. This also lets a customer choose a provider or region for data-processing reasons.

### 5.5 Cost visibility

Record, per run and per tenant: embedding tokens, LLM input and output tokens, reranker calls, pages ingested. This is the basis for pricing plans, quotas and margin control (§ 6.7).

---

## 6. Cloud and SaaS architecture

### 6.1 Target architecture

```
                    ┌────────────────────────┐
  Browser ─────────▶│ Web app (Next.js/React)│  login (OIDC), upload, chat, PDF viewer (PDF.js)
                    └───────────┬────────────┘
                                │ HTTPS + JWT
                    ┌───────────▼────────────┐       ┌──────────────────────────┐
                    │ Public API (FastAPI)   │──────▶│ Postgres (managed)       │ tenants, users, documents,
                    │ auth, tenant scoping,  │       │                          │ ingestion status, chats, usage
                    │ quotas, SSE streaming  │       └──────────────────────────┘
                    └──┬──────────┬──────────┘
       presigned URLs  │          │ send events (server-side key)
                       ▼          ▼
        ┌───────────────────┐  ┌────────────────────────┐   HTTPS (signed)  ┌────────────────────────┐
        │ Object storage    │  │ Inngest Cloud          │──────────────────▶│ Worker (FastAPI +      │
        │ S3 / GCS / R2     │  │ (or self-hosted)       │◀──────────────────│ Inngest functions)     │
        │ PDFs, parsed      │  └────────────────────────┘   step results    │ ingest, OCR, re-index  │
        │ chunks            │◀──────────────────────────────────────────────│                        │
        └───────────────────┘                                               └──────┬────────┬────────┘
                                                                                   │        │
                                                     ┌─────────────────────────────▼─┐  ┌───▼──────────────┐
                                                     │ Qdrant Cloud (managed)        │  │ LLM / embedding  │
                                                     │ tenant-indexed collection     │  │ providers        │
                                                     └───────────────────────────────┘  └──────────────────┘
```

API and worker are the same codebase, deployed as two services so they scale independently (queries vs. ingestion). Both run as containers on a managed platform: Cloud Run, AWS ECS Fargate or App Runner, Azure Container Apps, Fly.io, or Kubernetes once the team needs it. Serverless containers fit well: Inngest invokes the worker over HTTPS, so the worker needs no long-running queue consumer.

### 6.2 Files: object storage instead of a local path (KI-5)

- The browser uploads directly to object storage with a **presigned URL** issued by the API (no 50 MB file through the app server).
- The event carries the object key (`tenants/<tenant_id>/docs/<doc_id>/<name>.pdf`), not a filesystem path. The worker streams it from storage.
- The PDF viewer gets a short-lived presigned GET URL.
- Enable server-side encryption, versioning and lifecycle rules (delete parsed chunks when a document is deleted).

### 6.3 Multi-tenancy

**Data isolation model.**

| Model | When |
|---|---|
| **One shared collection, `tenant_id` in every payload, tenant index** (§ 3.7) | Default. Cheapest, scales to many small tenants. Qdrant's recommended approach |
| One collection per tenant | A handful of large tenants with different embedding settings. Doesn't scale to thousands of tenants |
| Dedicated cluster per tenant | Enterprise plan, contractual isolation or data residency |

**Enforcement.** The tenant filter must never depend on the caller remembering it. `QdrantStorage` (and every other data accessor) takes the tenant at construction and ANDs `tenant_id` into every search, count, scroll and delete. The tenant comes from the verified JWT in the API, is put in the event by the API, and is checked by the worker. Add tests that try to read across tenants.

**Metadata in Postgres.** The library is currently built by scrolling every point in Qdrant (`list_documents`), which grows with the number of chunks and needs a run per page load. In a SaaS, Postgres is the source of truth for documents (name, `doc_id`, status, pages, chunks, uploader, timestamps), ingestion progress, chat history (KI-6), users and usage. Qdrant holds only what search needs.

**Fairness.** Inngest concurrency and throttling keyed by `event.data.tenant_id`, so one tenant's bulk import can't starve the others (noisy neighbour), and plan limits (documents, pages per month, questions per day) enforced in the API and in Inngest rate limits.

### 6.4 Getting results back to the client

The UI's polling of the dev server's GraphQL API ([ADR-0014](adr/0014-poll-runs-through-graphql.md)) is a development-only mechanism. In production:

- **Questions:** a streaming API response (§ 5.2).
- **Ingestion:** the worker writes status and progress to Postgres in each step (`queued`, `parsing`, `embedding 3/6`, `ready`, `failed`), and the web app receives updates by SSE/WebSocket or by polling the public API. Inngest Realtime is an alternative for live progress.
- The client never talks to Inngest directly, and never holds an event key.

### 6.5 Orchestration in production

- `is_production=True`, `INNGEST_EVENT_KEY` and `INNGEST_SIGNING_KEY` from a secret manager; the serve endpoint verifies signatures.
- **Inngest Cloud** (managed, usage-based pricing) or **self-hosted Inngest** (open source, backed by Postgres and Redis) when data residency or cost requires it.
- Configure flow control (KI-8): throttle on embeddings, per-tenant concurrency on ingestion, rate limits per plan.
- Use `on_failure` handlers to mark documents as failed in Postgres and clean up partial data (§ 4.3).

### 6.6 Frontend

Streamlit is effective for the current single-user UI, but it is a poor fit for a multi-tenant product: one server-side session and WebSocket per user, the whole script re-runs on each interaction, limited control over routing, authentication, branding and accessibility, and horizontal scaling needs sticky sessions.

**Proposal.** A web app (for example Next.js or another React stack) for customers, talking to the public API. The PDF viewer moves to the browser (PDF.js), with highlights drawn from coordinates returned by the API. Keep Streamlit, if useful, as an internal admin and debugging tool.

**Evidence location.** Today `ui/evidence.py` finds quotes by fuzzy matching against PyMuPDF words each time a source is opened ([ADR-0008](adr/0008-evidence-highlighting-in-the-ui.md)). For the web app, store the word boxes of each chunk at ingest (or locate quotes in the backend right after the answer) and return the highlight rectangles with the answer. The browser then only draws them.

### 6.7 Product infrastructure

| Need | Approach |
|---|---|
| Authentication | Managed identity provider with OIDC (e.g. Auth0, Clerk, Cognito, WorkOS); SSO/SAML for enterprise plans |
| Organizations and roles | Workspaces with roles (owner, admin, member, viewer); document-level permissions later, enforced as Qdrant payload filters |
| Billing | Subscription plans with usage metering (pages ingested, questions, storage) through a billing provider such as Stripe |
| Quotas | Checked in the API before sending an event; enforced again in Inngest rate limits |
| Public API and webhooks | API keys per workspace for integrations; webhooks on `document.ready` / `document.failed` |
| Connectors | Import from Google Drive, SharePoint, Dropbox, Confluence: scheduled Inngest functions that sync changes |

### 6.8 Operations

| Area | Current | Target |
|---|---|---|
| CI/CD | Tests on every push and pull request (GitHub Actions with a Qdrant service); no image builds or deploys | CI running `pytest` with a Qdrant service container on every pull request; image builds; deploy to staging on merge, to production on tag |
| Environments | One machine | dev, staging, production; separate Qdrant collections or clusters and Inngest environments |
| Infrastructure | `start.sh` | Infrastructure as code (Terraform or Pulumi); `docker compose` for local development replacing manual steps |
| Logs and errors | uvicorn logs, Inngest dashboard | Structured JSON logs with `tenant_id`, `run_id`, `doc_id`; error tracking (e.g. Sentry); OpenTelemetry traces across API, worker, Qdrant and providers |
| LLM observability | Inngest `step.ai` trace | An LLM observability tool (e.g. Langfuse, LangSmith, Helicone) for prompts, costs per tenant, eval scores on production samples |
| Backups | None | Qdrant snapshots on a schedule, Postgres point-in-time recovery, object storage versioning; tested restore |
| Migrations | Manual (delete the collection and re-ingest) | Collection aliases for re-indexing (§ 3.1); schema migrations for Postgres (Alembic) |
| Health | Inngest dev-server check in the UI | Readiness and liveness endpoints; uptime monitoring; alerts on run failure rate and latency |

---

## 7. Security, compliance and licensing

### 7.1 Data protection

- Encryption in transit (TLS everywhere, including Qdrant with an API key; `QdrantClient` needs the `api_key` argument, not supported today) and at rest (object storage, Postgres, Qdrant Cloud).
- **Data residency:** offer an EU region (GDPR) with EU-hosted storage, vector database and, where available, model endpoints.
- **Processors:** sign data processing agreements with the model providers; check retention settings (zero data retention where available). Document text is sent to them ([ADR-0003](adr/0003-openai-models.md)).
- **Deletion:** deleting a document (KI-7) or a workspace removes the PDF, the parsed chunks, the Qdrant points, cached answers and chat references; Inngest step outputs also contain document text (search results), so set run-history retention accordingly.
- Audit log of uploads, deletions, permission changes and exports.

### 7.2 Application security

- Validate uploads: real PDF magic bytes, size and page limits, malware scan of the file, a parser time limit (malformed or hostile PDFs can hang or exhaust memory); parse in the worker, never in the API.
- **Prompt injection:** document text is untrusted input to the LLM. The impact today is limited (the model only answers and quotes), but keep it that way: no tools or actions driven by document content, and keep instructions in the system role.
- Rate limiting at the edge (WAF or API gateway) and per API key.
- Secrets in a secret manager, never in images or `.env` files in production.

### 7.3 Licensing: PyMuPDF is AGPL

> **Status: decided** on 2026-12-19 ([ADR-0019](adr/0019-agpl-license.md)): the project is licensed under the AGPL-3.0 (option 4 below, not in the original list). The UI links to the source (`RAG_SOURCE_URL`), and `tests/unit/test_dependency_licenses.py` checks the license of every dependency in CI, instead of `pip-licenses`.

`pymupdf` is distributed under the **AGPL-3.0** (with a commercial license available from its publisher). The AGPL extends its obligations to software offered to users **over a network**, so a SaaS using it must either release its own source under the AGPL or buy the commercial license. It is used today in `ui/evidence.py` and in the test PDF factory.

Options:

1. Buy the commercial license.
2. Replace it with permissively licensed libraries: `pypdfium2` (Apache-2.0/BSD) gives text with character boxes and page rendering; `pdfplumber` (MIT) gives word boxes; PDF.js (Apache-2.0) renders in the browser.
3. Keep it only in tests and internal tools that are not offered to users.
4. License the project itself under the AGPL-3.0 and offer its source to every user.

Decide before the first external customer. A license review of the whole dependency tree (for example with `pip-licenses`) belongs in CI.

---

## 8. Prioritized plan

Effort is for one developer familiar with the codebase. Impact: **H** high, **M** medium, **L** low.

### Phase 0: quick wins (about 1 week)

| # | Item | Section | Impact | Effort |
|---|---|---|---|---|
| 0.1 | ✅ Reuse the Qdrant client (done 2026-12-18) | § 5.1 | M (latency) | Hours |
| 0.2 | ✅ Scalar quantization on the collection (done 2026-12-18, [ADR-0018](adr/0018-quantization-threshold-dedup.md)) | § 3.6 | M (cost) | Hours |
| 0.3 | ✅ Flow control: throttle embeddings, concurrency on queries (KI-8) (done 2026-12-18) | § 6.5 | M (stability) | Hours |
| 0.4 | ✅ Deduplicate passages; similarity threshold (done 2026-12-18, [ADR-0018](adr/0018-quantization-threshold-dedup.md)) | § 3.5 | M (quality) | 1 day |
| 0.5 | ✅ CI running the test suite with a Qdrant service (done 2026-12-18, `.github/workflows/tests.yml`) | § 6.8 | M (safety) | 1 day |
| 0.6 | ✅ Licensing decision on PyMuPDF: the project is AGPL-3.0 (done 2026-12-19, [ADR-0019](adr/0019-agpl-license.md)) | § 7.3 | H (legal) | Decision |

### Phase 1: retrieval quality (2–3 weeks)

| # | Item | Section | Impact | Effort |
|---|---|---|---|---|
| 1.1 | ✅ Evaluation set and baseline (done 2026-12-17) | § 2 | H (enables the rest) | 2–4 days |
| 1.1b | ✅ Grow the golden set: more and longer documents, harder questions, so saturated metrics can move (done 2026-12-19: 128 questions, 8 documents) | § 2 | H | 2–3 days |
| 1.2 | ✅ Collection aliases and re-index tooling (with 1.3) | § 3.1 | M | 1 day |
| 1.3 | ✅ Hybrid search (dense + BM25, RRF), implemented 2026-12-17; MRR 0.682 → 0.758 | § 3.1 | H | 2–3 days |
| 1.4 | ✅ Reranking with a relevance threshold (done 2026-12-20, [ADR-0020](adr/0020-local-cross-encoder-reranking.md); threshold not yet calibrated) | § 3.2 | H | 1–2 days |
| 1.5 | Small-to-big chunking with headings | § 3.3 | H | 2–4 days |
| 1.6 | Contextual chunk enrichment | § 3.4 | M–H | 2 days |
| 1.7 | Query rewriting with chat history (KI-6) | § 3.5 | M | 2 days |

Each item is merged only if the eval shows an improvement (or no regression with a cost or latency gain).

### Phase 2: SaaS foundation (6–10 weeks)

| # | Item | Section | Impact | Effort |
|---|---|---|---|---|
| 2.1 | Object storage and presigned uploads (KI-5) | § 6.2 | H (blocker) | 1 week |
| 2.2 | Postgres for documents, status, chats, usage | § 6.3 | H (blocker) | 1–2 weeks |
| 2.3 | Authentication, workspaces, tenant-scoped data access with cross-tenant tests | § 6.3, § 6.7 | H (blocker) | 2 weeks |
| 2.4 | Public API; streaming answers; ingestion status without dev-server polling | § 5.2, § 6.4 | H (blocker) | 1–2 weeks |
| 2.5 | Inngest in production mode; ✅ store-then-switch ingestion (KI-12, done 2026-12-18); delete documents (KI-7) | § 4.3, § 6.5 | H | 1 week |
| 2.6 | Web frontend with browser PDF viewer and server-side evidence boxes | § 6.6 | H | 3–4 weeks (in parallel) |
| 2.7 | Containers, IaC, staging and production, observability, backups | § 6.8 | H | 1–2 weeks |
| 2.8 | Security baseline: upload validation, secret manager, encryption, DPAs | § 7 | H | 1 week |

### Phase 3: scale and growth

| # | Item | Section |
|---|---|---|
| 3.1 | ✅ Parallel ingestion batches, stored chunks (done 2026-12-18; object storage with 2.1) | § 4.1, § 4.2 |
| 3.2 | OCR and more file formats (KI-3) | § 4.4 |
| 3.3 | Answer and embedding caches | § 5.3 |
| 3.4 | Reduced dimensions and binary quantization with rescoring | § 3.6 |
| 3.5 | Model routing and provider fallback | § 5.4 |
| 3.6 | Billing, quotas, API keys, webhooks, connectors | § 6.7 |
| 3.7 | EU region, SSO, audit log, dedicated clusters for enterprise | § 6.3, § 7.1 |
| 3.8 | Voice questions ([FF-1](future-features.md#ff-1-voice-questions)) | — |
