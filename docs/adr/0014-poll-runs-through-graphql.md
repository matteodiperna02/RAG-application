# 0014. Poll run results through the dev server's GraphQL API

- **Status:** Accepted
- **Date:** 2026-12-13

## Context
The UI waits for each run by polling ([ADR-0006](0006-ui-talks-to-backend-through-inngest.md)). A manual test showed that reloading the page took about 15 seconds. Measured on the local stack:

| Step | Time |
|---|---|
| `rag/list_documents` run, from start to end | 0.26 s |
| Same run as seen by `GET /v1/events/{id}/runs` (REST) | ~14.5 s after the event was sent |
| Same run as seen by the dev server's GraphQL API (`POST /v0/gql`, the one its dashboard uses) | 0.43 s |

The REST endpoint lists a run only well after it ended. The delay was added to every UI action: loading the library, every question and every ingestion.

## Decision
`ui/rag_client.py` polls the GraphQL API first, every 0.2 s:

```graphql
query($id: ID!) { event(query: {eventId: $id}) { functionRuns { status output } } }
```

- "no rows" errors (the event isn't stored yet) and an empty `functionRuns` mean "keep waiting".
- `output` is a JSON string and is parsed. Statuses are compared case-insensitively: `COMPLETED` is done; `FAILED`, `CANCELLED` and `SKIPPED` raise `RunFailed`.
- Any other error (connection, HTTP error, unexpected GraphQL error such as a changed schema) switches that wait to the REST endpoint, which keeps working as before, only slower.

## Consequences
- Page load, questions and ingestions return as soon as the run ends: the library loads in about 0.4 s instead of 15 s.
- The GraphQL API is the dev server's internal API, not a documented contract: a new `inngest-cli` version could change it. The REST fallback and `tests/unit/test_rag_client.py` (both paths) limit the risk.
- Production (Inngest Cloud) still needs its own way to read results, as already noted in ADR-0006.

## Alternatives considered
- **Keep REST and poll more often:** the delay is on the server side; polling faster doesn't help.
- **Cache the library across sessions:** hides the delay for one call only; questions and ingestions stay slow.
- **Have the backend return results directly (a REST endpoint, or `step.invoke` and a callback):** goes against ADR-0006.
