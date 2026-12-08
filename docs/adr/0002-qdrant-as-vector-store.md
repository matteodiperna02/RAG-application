# 0002. Qdrant in Docker as the vector store

- **Status:** Accepted
- **Date:** 2026-12-07

## Context
Chunks must be stored with their embeddings and searched by similarity, with a payload (text, source, page) returned with each hit. Data must survive restarts.

## Decision
Use Qdrant, run locally from the official `qdrant/qdrant` image as the container `qdrantRagDb`, port 6333, with `./qdrant_storage` mounted as a volume. One collection, `docs`, 3072-dimensional vectors, cosine distance. All access goes through the `QdrantStorage` class.

## Consequences
- No installation besides Docker; the same image can be deployed later or replaced by Qdrant Cloud by changing `QDRANT_URL`.
- Payloads make citations straightforward.
- Docker Desktop must be running.
- The vector size is fixed per collection: changing the embedding model means a new collection and re-ingestion.

## Alternatives considered
- **In-memory or file-based stores (FAISS, Chroma embedded):** no server, but less representative of a production setup and no dashboard.
- **pgvector:** good if Postgres is already in use, which it isn't here.
