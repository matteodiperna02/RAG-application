# 0006. The UI talks to the backend only through Inngest

- **Status:** Accepted, polling amended by [0014](0014-poll-runs-through-graphql.md)
- **Date:** 2026-12-08

> **Amended by [ADR-0014](0014-poll-runs-through-graphql.md) (2026-12-13):** results are now polled through the dev server's GraphQL API every 0.2 s, with the REST endpoint below as fallback, because the REST endpoint lists a run only ~15 s after it ends.

## Context
The workflows are Inngest functions ([ADR-0001](0001-inngest-for-orchestration.md)). The UI needs their results synchronously, from the user's point of view.

## Decision
The UI sends events with the Inngest Python SDK (`send_sync`) and polls `GET {INNGEST_DEV_URL}/v1/events/{event_id}/runs` every 0.5 s until the run completes, fails or times out. This transport lives in `ui/rag_client.py`, which has no Streamlit code. The FastAPI app exposes no other endpoint.

## Consequences
- Every UI action is a traced, retried run, visible in the dashboard.
- One interface for the UI, the dashboard and any future client.
- Polling adds up to 0.5 s of latency and depends on the dev server's REST API, which differs in production (Inngest Cloud API with a key).
- The ingest event carries a local path, so UI and backend must share a filesystem (KI-5).

## Alternatives considered
- A REST endpoint per workflow that runs the logic directly: simpler, but loses Inngest's guarantees for UI traffic.
- A REST endpoint that sends the event and waits: hides polling from the UI, but adds an endpoint and a second wait loop.
