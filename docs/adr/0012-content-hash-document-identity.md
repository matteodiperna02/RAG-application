# 0012. A document is identified by the hash of its bytes

- **Status:** Accepted, amended by [0017](0017-parallel-store-then-switch-ingestion.md)

> **Amended by [ADR-0017](0017-parallel-store-then-switch-ingestion.md) (2026-12-18):** `delete-old` is replaced by `activate`: new points are stored inactive and the old version is deleted only when they are switched in (KI-12). Point IDs include the ingestion ID, and ingestions of the same name are no longer queued one at a time: the one started last wins.
- **Date:** 2026-12-13

## Context
In 0.1.0 a document's identity was its file name. The UI sent it as `source_id`, and point IDs were `uuid5("<source_id>:<i>")` ([ADR-0004](0004-deterministic-point-ids.md)). This caused two problems:

- **KI-1:** re-ingesting a version of a file with fewer chunks overwrote chunks `0..n-1` but never removed the old chunks `n..m-1`, so outdated passages could still be retrieved.
- **KI-4:** two different files with the same name shared the same IDs, and the same `uploads/<name>` file, so they silently overwrote each other.

The roadmap for 0.2.0 asked for both "re-ingesting a shorter version leaves no stale chunks" and "two files with the same name coexist". From the system's point of view these are the same situation: a different file with the same name. Only the user knows whether it's a new version or a different document.

## Decision
- **`doc_id` = SHA-256 of the file's bytes** (64 hex characters), computed by the backend in `load-and-chunk`. Point ID = `uuid5("<doc_id>:<i>")`: the formula of ADR-0004 is unchanged, only its input changes. The payload gets `doc_id` and `chunk_index`; the file name stays in `source`, as the display name.
- **Same bytes = same document.** Uploading identical content under another name updates the name; nothing is duplicated, and re-ingestion stays idempotent.
- **A `replace` flag on the event, on by default.** On: ingesting `report.pdf` also removes every other document named `report.pdf` (a new version). Off: documents with the same name coexist. The UI shows it as the checkbox *Replace documents with the same name*.
- **Delete before store.** A new step, `delete-old`, runs between `load-and-chunk` and the first `embed-and-upsert-N`. One filtered delete removes the points with the same `doc_id`, plus, with `replace`, the points with the same `source` (this includes points from 0.1.0, which have no `doc_id`). The step is memoized, so batch retries don't run it again, and the delete is idempotent if Inngest retries the step itself.
- **One ingestion at a time per name:** Inngest concurrency `limit=1`, `key="event.data.source_name"`. Otherwise one run's `delete-old` could remove the points another run with the same name has just stored.
- **Keyword payload indexes** on `doc_id` and `source`, created by `QdrantStorage()` when missing, so the filtered delete stays fast.
- **Uploads on disk: `uploads/<doc_id>/<file name>`.** The UI hashes the bytes to choose the folder. The backend hashes the file again on its own and never takes a `doc_id` from the event.
- **The event field is now `source_name`.** `source_id` is still accepted as an alias. Without either, the default is the PDF's file name, not its full path.
- **No migration script.** Points from 0.1.0 stay searchable (`doc_id = None`) and their preview still opens `uploads/<name>`. Re-uploading a file with `replace` on removes them.

## Consequences
- KI-1 and KI-4 are resolved. `tests/integration/test_document_identity.py` reproduces both on a real Qdrant collection.
- A changed chunk size no longer leaves extra chunks behind either, because every earlier point of the document is deleted first.
- With `replace` on, a document is missing from search while it's being re-ingested, for a few seconds per batch. A re-ingestion that fails after `delete-old` leaves it partly indexed until it's ingested again. Both are acceptable for a single-user local app and are listed in known-issues.md.
- Every document ingested by 0.1.0 gets new point IDs when it's re-ingested. With `replace` on the old points are removed; with it off, the old and new copies coexist and their passages are duplicated.
- Ingesting a PDF without text, with `replace` on, removes the previous version: "the current version has no text". The UI warns about it.
- The ingest run output gains `doc_id`, `source_name` and `deleted` next to `ingested`.

## Alternatives considered
- **Random UUID per upload:** re-uploading the same file would duplicate it.
- **File name plus modification time:** not stable across machines and copies.
- **Hash of the extracted text:** a change in the PDF parser would change every ID, and two different files can extract to the same text.
- **Always replace by name:** KI-4 would stay unsolved. **Never replace:** every new version would add to the old one, so KI-1 would just move elsewhere.
- **Ask the user per file:** needs a list of stored documents in the UI (KI-7, a later version).
- **Store then sweep** (upsert the new points tagged with the run, then delete the other tags): no window where the document is missing, but it needs a run tag in every payload and a failure handler to remove half-stored versions. Worth reconsidering for a production deployment.
- **A migration script for 0.1.0 data:** more code than the problem is worth for the small amount of data stored by 0.1.0; deleting the collection and re-ingesting is simpler.
