# 0004. Deterministic point IDs for idempotent ingestion

- **Status:** Accepted, input amended by [0012](0012-content-hash-document-identity.md) and [0017](0017-parallel-store-then-switch-ingestion.md)

> **Amended by [ADR-0017](0017-parallel-store-then-switch-ingestion.md) (2026-12-18):** ingested points use `uuid5("<doc_id>:<i>:<ingest_id>")`, so a new version can be stored next to the old one until it's switched in. IDs stay deterministic within a run, so a retried step overwrites its own points.
- **Date:** 2026-12-08

> **Amended by [ADR-0012](0012-content-hash-document-identity.md) (2026-12-13):** the formula is unchanged, but its input is now the document's `doc_id` (the SHA-256 of the PDF), not the file name. Ingestion deletes a document's earlier points before storing new ones, so the KI-1 and KI-4 consequences below are resolved.

## Context
Users re-upload the same file, and Inngest may retry the upsert step. Random IDs would create duplicate chunks, which would then crowd the top-k results.

## Decision
Point ID = `str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source_id}:{chunk_index}"))`, computed by `point_id()` in `backend/vector_db.py`. The UI uses the file name as `source_id`. `tests/unit/test_point_ids.py` pins a known ID, so the formula can't change by accident.

## Consequences
- Re-ingesting and retrying are idempotent: points are overwritten, not duplicated.
- Two different files with the same name share IDs and overwrite each other (KI-4).
- If a new version has fewer chunks, the old extra chunks remain (KI-1). Deleting by `source` before upserting would fix it.

## Alternatives considered
- Random UUIDs: duplicates on every re-upload.
- Content hash as ID: deduplicates identical chunks across files, but loses the link to a specific source and position.
