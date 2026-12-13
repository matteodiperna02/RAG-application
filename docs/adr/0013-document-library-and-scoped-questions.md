# 0013. Document library through Inngest, questions scoped by a Qdrant filter

- **Status:** Accepted
- **Date:** 2026-12-13

## Context
A manual test of 0.2.0 showed two problems:

- Search always ran on the whole collection and returned exactly `top_k` chunks. When the relevant document had few close chunks, chunks of an unrelated document filled the rest. The UI then listed that document as a source, marked *"retrieved, not quoted"*.
- The sidebar listed only the files ingested in the current browser session (KI-7). The user couldn't see what was stored, open it, or choose what to ask about.

The UI talks to the backend only through Inngest ([ADR-0006](0006-ui-talks-to-backend-through-inngest.md)) and doesn't import `qdrant_client`.

## Decision
- **The library comes from a third Inngest function**, `RAG: List documents` (event `rag/list_documents`, one step `list-documents`). It scrolls the collection reading only the payload fields `doc_id` and `source`, and returns one entry per document with its chunk count. Documents from 0.1.0 (no `doc_id`) are grouped by name. The UI loads the list once per session, after each ingestion and on **Refresh**, and keeps it in `session_state`.
- **Questions can be limited to some documents.** The query event takes optional `doc_ids` and `legacy_sources`. `search` turns them into a Qdrant filter (`MatchAny` on `doc_id`; for 0.1.0 documents, `source` plus "no `doc_id`") in the same `query_points` call, so `top_k` returns the best chunks **of the selected documents**. Without either field, every document is searched, as before.
- **In the sidebar** every document has a checkbox (selected for questions, all by default, new documents selected) and its name opens the document in the preview drawer. With none selected, the chat input is disabled. When every document is selected, the UI sends no filter.
- **Only quoted documents are shown as sources.** A document that was retrieved but not quoted was context, not evidence: it's no longer listed under an answer. The caption still counts the passages retrieved, and the run output in the dashboard is unchanged.

## Consequences
- The user sees and opens every stored document, and can ask about one or a few of them. Unrelated documents can't take places in the top-k unless they're selected.
- Opening the page costs about one second for the library run, and each load is a run in the Inngest dashboard.
- Listing reads every point's payload: fine for a local app (about 100 bytes per chunk); a dedicated documents collection would be faster for very large ones.
- The list can be out of date if documents are ingested from elsewhere; **Refresh** reloads it.
- Deleting documents from the UI is still missing (the rest of KI-7); it fits on the same list.

## Alternatives considered
- **The UI reads Qdrant directly:** faster, but breaks ADR-0006 and puts Qdrant's client and URL in the UI.
- **Scan `uploads/` or keep a manifest file in the UI:** not the truth: files can be saved but not ingested, ingested from elsewhere, or removed, and there are no chunk counts.
- **Qdrant's facet API:** counts per `doc_id` without names, and nothing for 0.1.0 points.
- **Filter results after the search:** top-k would come back nearly empty for the selected documents.
- **A similarity threshold:** needs calibration on real questions; scoping by document solves the reported case. Possible later.
- **Drop unquoted citations in the backend:** changes the output contract and loses context useful for debugging.
- **`st.multiselect` or `st.dataframe` selection in the sidebar:** compact, but a second widget would still be needed to open a document.
