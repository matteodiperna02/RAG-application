# 0003. OpenAI `text-embedding-3-large` and `gpt-4o-mini`

- **Status:** Accepted
- **Date:** 2026-12-08

## Context
The app needs an embedding model for chunks and questions, and a chat model that follows "answer only from context" instructions and supports structured outputs ([ADR-0007](0007-structured-answer-with-evidence.md)).

## Decision
- Embeddings: `text-embedding-3-large` (3072 dimensions), through the `openai` SDK.
- Answers: `gpt-4o-mini`, `temperature=0.2`, `max_tokens=1024`, through Inngest's OpenAI adapter.
- Model names live in `config.py`.

## Consequences
- High-quality retrieval; `gpt-4o-mini` keeps per-question cost low.
- Dependency on one external provider and an API key with billing.
- Document text is sent to OpenAI: not suitable for confidential documents without an agreement in place.

## Alternatives considered
- `text-embedding-3-small` (1536 dims): cheaper, slightly lower quality.
- Local models (e.g. via Ollama): no data leaves the machine, but more setup and weaker structured outputs.
