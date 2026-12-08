# 0001. Inngest orchestrates the workflows

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
Ingestion and querying chain several slow, failure-prone operations: PDF parsing, OpenAI calls (timeouts, rate limits), Qdrant writes. A plain FastAPI endpoint would need hand-written retries, logging and tracing, and a failure would restart the whole pipeline. The project's goal, following the reference video, is a RAG app with production concerns: observability, retries, throttling, rate limiting.

## Decision
Each workflow is an Inngest function triggered by an event (`rag/ingest_pdf`, `rag/query_pdf_ai`), served by FastAPI at `/api/inngest`. Each unit of work is a named step; the LLM call uses `step.ai.infer` so its prompt, response and usage are traced.

## Consequences
- Per-step retries and memoized results: a failed embedding call doesn't re-parse the PDF.
- Full run history and traces in the dashboard, without extra code.
- Flow control (throttle, rate limit, concurrency) becomes configuration.
- One more process to run locally (the dev server, via Node.js), and in production a dependency on Inngest Cloud or a self-hosted server.
- Step outputs must be serializable (Pydantic models with `PydanticSerializer`) and are stored by Inngest.
- The caller doesn't get a direct HTTP response: it must poll for the run output ([ADR-0006](0006-ui-talks-to-backend-through-inngest.md)).

## Alternatives considered
- **Plain FastAPI endpoints:** simplest, but retries and tracing would be hand-made.
- **Celery / RQ with Redis:** mature task queues, but no built-in step memoization, LLM tracing or dashboard of comparable depth.
