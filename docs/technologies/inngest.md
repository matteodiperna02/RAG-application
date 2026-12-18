# Inngest: what it is and how this project uses it

This document explains what Inngest does, how the backend in [src/rag_application/backend/main.py](../../src/rag_application/backend/main.py) and the UI client in [src/rag_application/ui/rag_client.py](../../src/rag_application/ui/rag_client.py) use it, and how to run and test it locally. For the overall design, see [architecture.md](../architecture.md); for the event schemas, [interfaces.md](../interfaces.md).

---

## 1. What Inngest is

Inngest is a **workflow engine that runs your code when events happen**.

You don't call your functions directly. Something sends an **event**, which is a named message with some data, for example:

```json
{ "name": "rag/ingest_pdf", "data": { "pdf_path": "/abs/path/uploads/3f2a…/report.pdf", "source_name": "report.pdf", "replace": true } }
```

Inngest receives the event and runs every function that listens for that name. While the function runs, Inngest provides:

| Feature | What it means |
|---|---|
| **Retries** | If a function or a step fails (for example an OpenAI timeout), Inngest runs it again automatically. |
| **Steps** | A function can be split into steps (`ctx.step.run(...)`). Each step's result is saved, so a retry starts from the failed step instead of from the beginning. |
| **Tracing and logs** | Every run is recorded with its input event, each step's output, timings and errors. |
| **Flow control** | Throttling, rate limiting and concurrency limits, set on the function with no extra code. |
| **Dashboard** | A web UI to inspect runs, send events and invoke functions by hand. |

### Why it fits a RAG app

Ingesting a PDF takes several slow steps, and any of them can fail:

1. Read the PDF.
2. Split the text into chunks.
3. Call OpenAI to create embeddings (network call, can time out or hit rate limits).
4. Save the vectors to Qdrant.

With Inngest each of these is a step. If step 3 fails, Inngest retries step 3 only, and the dashboard shows exactly which step failed and why.

---

## 2. Key concepts

| Concept | In this project |
|---|---|
| **Client** | `inngest_client`: your app's connection to Inngest. Identified by `app_id="rag_app"`. |
| **Event** | A named message that triggers functions: `rag/ingest_pdf` and `rag/query_pdf_ai`. Names are conventionally `<area>/<action>`. |
| **Function** | Python code registered with `@inngest_client.create_function(...)`. Runs when its trigger event arrives. |
| **Trigger** | What starts a function: `inngest.TriggerEvent(event="rag/ingest_pdf")`. |
| **Context (`ctx`)** | The object a function receives: `ctx.event` (the event and its `data`), `ctx.step` (to define steps), `ctx.run_id`, `ctx.logger`. |
| **Step** | A unit of work inside a function (`await ctx.step.run("name", fn)`), retried and traced on its own. |
| **AI step** | `await ctx.step.ai.infer("name", adapter=..., body=...)`: an LLM call sent by the Inngest server on your behalf and traced with its prompt, response and token usage. |
| **Serve endpoint** | The HTTP route (`/api/inngest`) that Inngest calls to list and run your functions. |
| **Dev server** | A local copy of Inngest's cloud service (queue, scheduler and dashboard) that you run with `npx inngest-cli dev`. |
| **Sync** | When the dev server calls your serve endpoint to learn which functions exist. |

---

## 3. How the backend uses Inngest

The functions are in [src/rag_application/backend/main.py](../../src/rag_application/backend/main.py); the prompt, `ANSWER_FORMAT` and the answer parsing they use are in [src/rag_application/backend/answer.py](../../src/rag_application/backend/answer.py). All three functions are tested without a dev server through the SDK's mocked runner (`tests/unit/test_functions.py`).

### 3.1 The client

```python
inngest_client = inngest.Inngest(
    app_id=INNGEST_APP_ID,                 # "rag_app", from config.py
    logger=logging.getLogger("uvicorn"),
    is_production=False,
    serializer=inngest.PydanticSerializer(),
)
```

| Argument | Purpose |
|---|---|
| `app_id` | The app's name, shown under **Apps** in the dashboard. The UI client uses the same ID. |
| `logger=logging.getLogger("uvicorn")` | Inngest's log messages are printed in the uvicorn terminal. |
| `is_production=False` | Dev mode: the SDK talks to the local dev server on `:8288` and needs no event or signing key. |
| `serializer=inngest.PydanticSerializer()` | Lets steps return Pydantic models. Inngest stores each step's output as JSON; the serializer converts models to and from JSON, using the `output_type=` given to `step.run`. |

`.env` is loaded by `rag_application.config` when the module is imported.

### 3.2 Function `RAG: Ingest PDF`

```python
@inngest_client.create_function(
    fn_id="RAG: Ingest PDF",
    trigger=inngest.TriggerEvent(event="rag/ingest_pdf"),
    concurrency=[inngest.Concurrency(limit=INGEST_PARALLEL_STEPS)],
    throttle=inngest.Throttle(limit=INGEST_THROTTLE_PER_MINUTE, period=60_000, burst=INGEST_THROTTLE_PER_MINUTE),
    on_failure=discard_failed_ingest,
)
async def rag_ingest_pdf(ctx: inngest.Context):
    ...
    plan = await ctx.step.run("load-and-chunk", _load, output_type=RAGIngestPlan)
    batches = await ctx.group.parallel(
        tuple(
            (lambda n=n, start=start: ctx.step.run(
                f"embed-and-upsert-{n}", _upsert_batch, plan, start, output_type=RAGUpsertResult
            ))
            for n, start in enumerate(range(0, plan.num_chunks, plan.batch_size), start=1)
        )
    )
    activated = await ctx.step.run("activate", _activate, plan, output_type=RAGActivateResult)
    return RAGIngestResult(...).model_dump()
```

| Step | What it does |
|---|---|
| `load-and-chunk` | Reads `pdf_path`, `source_name` and `replace` from `ctx.event.data`, hashes the file (the hash is the document's `doc_id`), extracts the text page by page and splits it into chunks, keeping the page number of each one, and writes them to `chunks/<doc_id>.json` (reused if the same file was parsed before with the same settings). Returns a `RAGIngestPlan` with the counts, the run ID (`ingest_id`) and the start time: the chunk texts of a large PDF would exceed Inngest's limit on step output size. |
| `embed-and-upsert-N` | One step per batch of 100 chunks, all started together with `ctx.group.parallel`. Reads its chunks from `chunks/<doc_id>.json`, embeds them in one OpenAI request and upserts them **inactive** (`active: false`, with `ingest_id`), with IDs from `doc_id`, chunk index and `ingest_id`. |
| `activate` | One Qdrant batch request: the run's points become active, and the active points of the versions they replace (same `doc_id`; with `replace`, same name) are deleted. If a later ingestion of the same document or name is already active, this run's points are deleted instead (`superseded`) ([ADR-0017](../adr/0017-parallel-store-then-switch-ingestion.md)). |

**Concurrency and throttle.** `Concurrency(limit=INGEST_PARALLEL_STEPS)` (4, no key) counts **steps**: at most 4 batches embed at the same time across all ingestions, which also bounds the load on the OpenAI embeddings API. A key such as `event.data.source_name` would also count each run's own batches, so they couldn't run in parallel. Overlapping ingestions of the same name are safe without it: nothing is deleted until `activate`, and the ingestion started last wins. `Throttle` starts at most 20 ingestions per minute.

**Failure.** `on_failure=discard_failed_ingest` registers a second function, `RAG: Ingest PDF-failure`, triggered by `inngest/function.failed` once the run has used up its retries; it deletes the run's inactive points. The document's previous version was never touched, so it stays searchable.

If a batch fails (for example an OpenAI rate limit), Inngest retries **only that batch**: the saved outputs of `load-and-chunk` and of the batches already done are reused. Each step re-runs the function from the top and replays the saved outputs, so a step ID must be stable between runs: `embed-and-upsert-N` depends only on the plan. The chunks come from the chunk store, so a restart of uvicorn or another worker doesn't parse the PDF again; if the chunk file is gone, it is made again from the PDF if the PDF still has the same hash, otherwise the batch fails with a `NonRetriableError`.

### 3.3 Function `RAG: Query PDF`

```python
@inngest_client.create_function(
    fn_id="RAG: Query PDF",
    trigger=inngest.TriggerEvent(event="rag/query_pdf_ai"),
)
async def rag_query_pdf_ai(ctx: inngest.Context):
    found = await ctx.step.run("embed-and-search", lambda: _search(question, top_k), output_type=RAGSearchResult)
    ...
    adapter = ai.openai.Adapter(auth_key=os.getenv("OPENAI_API_KEY"), model=LLM_MODEL)
    res = await ctx.step.ai.infer("llm-answer", adapter=adapter, body={
        "max_tokens": LLM_MAX_TOKENS,
        "temperature": LLM_TEMPERATURE,
        "messages": [...],
        "response_format": ANSWER_FORMAT,
    })
    ...
    return RAGQueryResult(...).model_dump()
```

| Step | What it does |
|---|---|
| `embed-and-search` | Embeds the question and returns the `top_k` nearest chunks (`RAGSearchResult`). |
| `llm-answer` | `step.ai.infer` with the OpenAI adapter (`inngest.experimental.ai`). The dev server makes the chat completion request; the dashboard shows it as an AI step with the full request, response and token usage. `body` is the OpenAI Chat Completions request body, here with a strict JSON schema response format. |

After the AI step, plain Python code (outside any step) parses the JSON and attaches the quotes to the citations. Because it runs outside a step, it is re-executed whenever the function resumes. That is fine here, since it is fast and deterministic.

### 3.4 Serving the functions with FastAPI

```python
app = FastAPI()
inngest.fast_api.serve(app, inngest_client, [rag_ingest_pdf, rag_query_pdf_ai])
```

`serve` adds the route `/api/inngest`, which the dev server uses to:

1. **Sync:** ask which functions exist (`GET`/`PUT /api/inngest`).
2. **Run:** execute a function, one step at a time, for a given event (`POST /api/inngest`).

A function missing from this list is invisible to Inngest.

---

### 3.4 Function `RAG: List documents`

Triggered by `rag/list_documents` (no data) when the UI loads its library. One step, `list-documents`, calls `QdrantStorage().list_documents()` and returns a `RAGDocumentList`; the run output is `{"documents": [{doc_id, source, chunks}, …]}`. It's a step rather than plain code so that the Qdrant read appears in the trace with its timing and output ([ADR-0013](../adr/0013-document-library-and-scoped-questions.md)).

The query function also reads two optional fields, `doc_ids` and `legacy_sources`, and passes them to the search as a Qdrant filter: questions about the documents checked in the library.

## 4. How the UI uses Inngest

The UI is a **client** of Inngest: it doesn't host functions. [src/rag_application/ui/rag_client.py](../../src/rag_application/ui/rag_client.py):

```python
_client = inngest.Inngest(app_id=INNGEST_APP_ID, is_production=False)

def _send(name, data):
    return _client.send_sync(inngest.Event(name=name, data=data))[0]     # returns the event ID

def _wait_for_output(event_id, timeout_s, poll_s=0.2):
    # POST {INNGEST_DEV_URL}/v0/gql (the dev server's GraphQL API) until the run is COMPLETED / FAILED / CANCELLED;
    # on an unexpected error, GET {INNGEST_DEV_URL}/v1/events/{event_id}/runs instead (it lags ~15 s, ADR-0014)
```

`ingest_pdf()` and `ask()` combine the two: send the event, then poll the runs it started until one finishes. See [ADR-0006](../adr/0006-ui-talks-to-backend-through-inngest.md).

---

## 5. How the pieces talk to each other

```
 Streamlit UI                Inngest dev server (:8288)               uvicorn (:8010) /api/inngest
      │  send event                 │                                          │
      │────────────────────────────▶│  find functions for the event           │
      │                             │── POST: run step 1 ────────────────────▶│ load-and-chunk / embed-and-search
      │                             │◀─ step output (stored) ─────────────────│
      │                             │── POST: run step 2 ────────────────────▶│ embed-and-upsert-N / (ai.infer request)
      │                             │   [ai.infer: dev server calls OpenAI]    │
      │                             │◀─ function output ──────────────────────│
      │  POST /v0/gql (GraphQL)     │                                          │
      │────────────────────────────▶│                                          │
      │◀──── status + output ───────│                                          │
```

On start-up, the dev server calls `/api/inngest` to sync and registers the three functions. The backend never polls a queue and never schedules anything itself: the dev server makes every call.

---

## 6. Running it locally

**Terminal 1: backend (port 8010)**

```bash
uv run uvicorn rag_application.backend.main:app --reload --port 8010
```

**Terminal 2: Inngest dev server and dashboard (port 8288)**

```bash
npx inngest-cli@latest dev -u http://127.0.0.1:8010/api/inngest --no-discovery
```

- `npx inngest-cli@latest dev` downloads and starts the latest dev server (needs Node.js).
- `-u` is the app's serve endpoint. **It must end in `/api/inngest`.**
- `--no-discovery` stops the dev server from scanning common ports for apps.

Then open http://localhost:8288.

### 6.1 Checking that everything is connected

| Check | Expected result |
|---|---|
| `curl http://127.0.0.1:8010/api/inngest` | JSON with `"function_count": 3` and `"mode": "dev"` |
| Dashboard → **Apps** | `rag_app` listed as synced, with no error |
| Dashboard → **Functions** | `RAG: Ingest PDF` and `RAG: Query PDF` |

### 6.2 Running the functions by hand

1. Dashboard → **Functions** → `RAG: Ingest PDF` → **Invoke**, with data `{"pdf_path": "/absolute/path/to/file.pdf", "source_name": "file.pdf", "replace": true}`.
2. Dashboard → **Runs**: the run shows the steps `load-and-chunk`, `embed-and-upsert-1` (one more per extra 100 chunks, in parallel) and `activate`, and the output `{"doc_id": "…", "source_name": "file.pdf", "ingested": N, "deleted": M, "superseded": false}`.
3. Invoke `RAG: Query PDF` with `{"question": "...", "top_k": 5}`. The run shows `embed-and-search`, the AI step `llm-answer` (expand it to see the prompt and the model's JSON) and the final output.

### 6.3 Reading a run

| Dashboard element | What it tells you |
|---|---|
| Run status | Queued, Running, Completed, Failed, Cancelled |
| Trigger | The event and its `data` |
| Each step | Input, output, duration, attempts; the error and stack trace if it failed |
| AI step | Model, messages, response, token usage |
| Output | The function's return value: what the UI receives |

---

## 7. Flow control and production

In use: `concurrency` (4 steps) and `throttle` (20 runs per minute) on `RAG: Ingest PDF` (§ 3.2), and `concurrency` (10 runs) on `RAG: Query PDF`; a cron trigger on `RAG: Clean up ingestions`. The SDK supports, as arguments to `create_function`:

| Option | Example | Effect |
|---|---|---|
| `throttle` | `inngest.Throttle(limit=2, period=timedelta(minutes=1))` | At most 2 runs start per minute; the rest wait. |
| `rate_limit` | `inngest.RateLimit(limit=1, period=timedelta(hours=4), key="event.data.source_name")` | At most one run per `source_name` every 4 hours; extra events are dropped. |
| `concurrency` | `[inngest.Concurrency(limit=5)]` | At most 5 steps executing at the same time (a run waiting between steps doesn't count). |
| `retries` | `retries=3` | Retries per step (default 4, so up to 5 attempts). |

Code example: [development.md § 6.2](../development.md#62-add-flow-control).

For production: `is_production=True`, `INNGEST_EVENT_KEY` and `INNGEST_SIGNING_KEY` in the environment, the app served from a public URL and synced with Inngest Cloud, and the UI reading results from the Cloud API instead of the dev server.

---

## 8. Troubleshooting

See [troubleshooting.md § 3](../troubleshooting.md#3-inngest).

---

## 9. References

- Inngest Python SDK: https://www.inngest.com/docs/reference/python
- AI inference (`step.ai.infer`): https://www.inngest.com/docs/features/inngest-functions/steps-workflows/step-ai-orchestration
- Dev server: https://www.inngest.com/docs/dev-server
- Flow control: https://www.inngest.com/docs/guides/flow-control
