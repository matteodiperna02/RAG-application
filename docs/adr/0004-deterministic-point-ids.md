# 0004. Deterministic point IDs for idempotent ingestion

- **Status:** Accepted
- **Date:** 2026-12-08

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
