# Architecture Decision Records

An ADR records one significant design decision: the context, the decision and its consequences. ADRs are immutable once accepted; a later decision that changes one **supersedes** it with a new ADR.

| ADR | Title | Status | Date |
|---|---|---|---|
| [0001](0001-inngest-for-orchestration.md) | Inngest orchestrates the workflows | Accepted | 2026-12-07 |
| [0002](0002-qdrant-as-vector-store.md) | Qdrant in Docker as the vector store | Accepted | 2026-12-07 |
| [0003](0003-openai-models.md) | OpenAI `text-embedding-3-large` and `gpt-4o-mini` | Accepted | 2026-12-08 |
| [0004](0004-deterministic-point-ids.md) | Deterministic point IDs for idempotent ingestion | Accepted, amended by 0012 | 2026-12-08 |
| [0005](0005-page-aware-chunking.md) | Chunk page by page and store the page number | Accepted | 2026-12-08 |
| [0006](0006-ui-talks-to-backend-through-inngest.md) | The UI talks to the backend only through Inngest | Accepted, amended by 0014 | 2026-12-08 |
| [0007](0007-structured-answer-with-evidence.md) | Structured JSON answer with verbatim evidence | Accepted | 2026-12-08 |
| [0008](0008-evidence-highlighting-in-the-ui.md) | Locate and highlight evidence in the UI with PyMuPDF | Accepted | 2026-12-08 |
| [0009](0009-single-package-src-layout.md) | One `src/` package with `backend` and `ui` subpackages | Accepted | 2026-12-08 |
| [0010](0010-batched-ingestion-steps.md) | Ingest in batches, one Inngest step per batch | Accepted | 2026-12-08 |
| [0011](0011-testing-strategy.md) | Automated tests: pytest, three levels, no network by default | Accepted | 2026-12-08 |
| [0012](0012-content-hash-document-identity.md) | A document is identified by the hash of its bytes | Accepted | 2026-12-13 |
| [0013](0013-document-library-and-scoped-questions.md) | Document library through Inngest, questions scoped by a Qdrant filter | Accepted | 2026-12-13 |
| [0014](0014-poll-runs-through-graphql.md) | Poll run results through the dev server's GraphQL API | Accepted | 2026-12-13 |
| [0015](0015-offline-evaluation-suite.md) | Offline evaluation on a golden set, with page-level relevance and an LLM judge | Accepted | 2026-12-17 |
| [0016](0016-hybrid-search-bm25-rrf.md) | Hybrid search: dense + BM25 in one collection, fused with RRF, behind an alias | Accepted | 2026-12-17 |
| [0017](0017-parallel-store-then-switch-ingestion.md) | Ingestion: stored chunks, parallel batches, store then switch | Accepted | 2026-12-18 |
| [0018](0018-quantization-threshold-dedup.md) | Dense vectors quantized to int8; passages filtered by similarity and deduplicated | Accepted | 2026-12-18 |
| [0019](0019-agpl-license.md) | The project is licensed under the AGPL-3.0 | Accepted | 2026-12-19 |
| [0020](0020-local-cross-encoder-reranking.md) | Reranking with a local cross-encoder (bge-reranker-v2-m3, int8, 10 candidates) | Accepted | 2026-12-20 |

## Template

Copy this into `NNNN-short-title.md`, with the next free number:

```markdown
# NNNN. Title

- **Status:** Proposed | Accepted | Superseded by NNNN
- **Date:** YYYY-MM-DD

## Context
The problem and the forces at play.

## Decision
What we do.

## Consequences
What gets easier, what gets harder, what we accept.

## Alternatives considered
Options rejected, and why.
```
