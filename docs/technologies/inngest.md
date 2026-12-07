# Inngest: what it is and how this project uses it

This document explains what Inngest does, how the code in [src/rag_application/main.py](../src/rag_application/main.py) uses it, and how to run and test it locally. For the overall application design, see [architecture.md](architecture.md).

---

## 1. What Inngest is

Inngest is a **workflow engine that runs your code when events happen**.

You don't call your functions directly. Something sends an **event**, which is a named message with some data, for example:

```json
{ "name": "rag/ingest_pdf", "data": { "pdf_path": "docs/report.pdf" } }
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
| **Event** | A named message that triggers functions, such as `rag/ingest_pdf`. Names are conventionally `<area>/<action>`. |
| **Function** | Python code registered with `@inngest_client.create_function(...)`. Runs when its trigger event arrives. |
| **Trigger** | What starts a function: `inngest.TriggerEvent(event="rag/ingest_pdf")`. |
| **Context (`ctx`)** | The object a function receives: `ctx.event` (the event and its `data`), `ctx.step` (to define steps), `ctx.run_id`, `ctx.logger`. |
| **Step** | A unit of work inside a function (`await ctx.step.run("name", fn)`), retried and traced on its own. |
| **Serve endpoint** | The HTTP route (`/api/inngest`) that Inngest calls to list and run your functions. |
| **Dev server** | A local copy of Inngest's cloud service (queue, scheduler and dashboard) that you run with `npx inngest-cli dev`. |
| **Sync** | When the dev server calls your serve endpoint to learn which functions exist. |

---

## 3. The code, line by line

Current contents of [src/rag_application/main.py](../src/rag_application/main.py):

### 3.1 The client

```python
load_dotenv()

inngest_client = inngest.Inngest(
    app_id="rag_app",
    logger=logging.getLogger("uvicorn"),
    is_production=False,
    serializer=inngest.PydanticSerializer(),
)
```

| Argument | Purpose |
|---|---|
| `app_id="rag_app"` | Your app's name. It appears in the dashboard under **Apps**. |
| `logger=logging.getLogger("uvicorn")` | Inngest's log messages are printed in the uvicorn terminal. |
| `is_production=False` | Dev mode: the SDK talks to the local dev server on `:8288` and does not require an event key or signing key. In production this becomes `True` and keys are set in the environment. |
| `serializer=inngest.PydanticSerializer()` | Lets steps return Pydantic models. Inngest saves each step's output as JSON, and this serializer converts the models to and from JSON. |

`load_dotenv()` loads the variables in `.env` (such as `OPENAI_API_KEY`) before the client is created.

### 3.2 The function

```python
@inngest_client.create_function(
    fn_id="RAG: Ingest PDF",
    trigger=inngest.TriggerEvent(event="rag/ingest_pdf"),
)
async def rag_ingest_pdf(ctx: inngest.Context):
    return {"hello": "world"}
```

- `fn_id` is the function's name in the dashboard.
- `trigger` says the function runs every time a `rag/ingest_pdf` event arrives.
- `ctx` gives access to the event (`ctx.event.data`, where the PDF path will go) and to steps (`ctx.step`).
- For now the body is a placeholder that returns `{"hello": "world"}`, so you can check the whole chain works before adding the real logic.

### 3.3 Serving the functions with FastAPI

```python
app = FastAPI()

inngest.fast_api.serve(app, inngest_client, [rag_ingest_pdf])
```

`serve` adds the route `/api/inngest` to the FastAPI app. The Inngest dev server uses that route to:

1. **Sync**: ask which functions exist (`GET`/`PUT /api/inngest`).
2. **Run**: tell your app to run a function for a given event (`POST /api/inngest`).

Every function you want Inngest to know about must be in the list passed to `serve`.

---

## 4. How the pieces talk to each other

Two processes run side by side:

```
 Terminal 1: uvicorn (:8000)              Terminal 2: Inngest dev server (:8288)
 your Python code                         event queue + scheduler + dashboard

 /api/inngest  <------- 1. "which functions do you have?" (sync) ---
               <------- 3. "run rag_ingest_pdf with this event" ----
               -------- 4. result {"hello": "world"} ------------->   shown under Runs

                                           ^
                                           | 2. event "rag/ingest_pdf"
                                           |    (dashboard, Streamlit UI, or client.send)
```

1. On start-up, the dev server calls `http://127.0.0.1:8000/api/inngest` and registers `RAG: Ingest PDF`.
2. An event `rag/ingest_pdf` reaches the dev server. Later it will come from the Streamlit UI; for now you send it from the dashboard.
3. The dev server finds the functions listening for that event and makes an HTTP call to your app to run them.
4. Your function runs inside uvicorn and returns its result, which the dev server stores and shows in the dashboard.

Your code never polls a queue and never schedules anything itself: the dev server makes these calls.

---

## 5. Running it locally

Run each command in its own terminal, from the project root.

**Terminal 1: FastAPI app on port 8000**

```bash
uv run uvicorn rag_application.main:app --reload
```

- `rag_application.main:app` means "the `app` object in the `rag_application.main` module". `uv sync` installs the package from `src/`, so the path starts at `rag_application`.
- `--reload` restarts the server when a file changes.

**Terminal 2: Inngest dev server and dashboard on port 8288**

```bash
npx inngest-cli@latest dev -u http://127.0.0.1:8000/api/inngest --no-discovery
```

- `npx inngest-cli@latest dev` downloads and starts the latest Inngest dev server (needs Node.js).
- `-u` is the URL of your app's serve endpoint. **It must end in `/api/inngest`.**
- `--no-discovery` stops the dev server from scanning common ports for apps, so it only uses the URL given with `-u`.

Then open http://localhost:8288.

### 5.1 Checking that everything is connected

| Check | Expected result |
|---|---|
| `curl http://127.0.0.1:8000/api/inngest` | JSON containing `"function_count": 1` and `"mode": "dev"` |
| Dashboard → **Apps** | `rag_app` listed as synced, with no error |
| Dashboard → **Functions** | `RAG: Ingest PDF` listed |

### 5.2 Running the function by hand

1. Dashboard → **Functions** → `RAG: Ingest PDF` → **Invoke**. Alternatively, send an event named `rag/ingest_pdf` from the **Events** tab.
2. Dashboard → **Runs**: a new run appears with the output `{"hello": "world"}`.
3. The uvicorn terminal shows the `POST /api/inngest` request the dev server made.

---

## 6. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Dashboard opens, but **Apps** shows `url_not_found` and 0 functions | The dev server was started with `-u http://127.0.0.1:8000` (missing `/api/inngest`). | Restart it with `-u http://127.0.0.1:8000/api/inngest`. |
| `curl :8000/api/inngest` fails to connect | uvicorn is not running, or it crashed on import. | Check Terminal 1 for a traceback and restart it. |
| A new function doesn't appear in the dashboard | It was not added to the list in `inngest.fast_api.serve(...)`, or the app was not re-synced. | Add it to the list. `--reload` restarts uvicorn; then click **Sync** on the app in the dashboard (or restart the dev server). |
| `ModuleNotFoundError: main` when starting uvicorn | Used `main:app` instead of the package path. | Use `rag_application.main:app`. |

---

## 7. What comes next in this project

The placeholder function will become the real ingest pipeline, and a second function will handle questions (see [architecture.md § 3](architecture.md#3-components-planned-modules)):

- **`rag/ingest_pdf`**: steps for *load and chunk* (LlamaIndex) and *embed and upsert* (OpenAI + Qdrant), each wrapped in `ctx.step.run(...)` so they are retried and traced separately.
- **`rag/query_pdf_ai`**: embed the question, search Qdrant, then ask `gpt-4o-mini` through `ctx.step.ai.infer(...)` so the LLM call is traced in the dashboard.
- **Flow control** on the ingest function: `throttle` (at most 2 runs per minute) and `rate_limit` (the same PDF at most once every 4 hours).
- **Streamlit UI** sends events with `inngest_client.send(inngest.Event(...))` instead of the dashboard.
- **Production**: `is_production=True` plus `INNGEST_EVENT_KEY` and `INNGEST_SIGNING_KEY` in the environment.

---

## 8. References

- Inngest Python SDK: https://www.inngest.com/docs/reference/python
- Inngest dev server: https://www.inngest.com/docs/dev-server
- Reference video transcript: [transcription.md](transcription.md)
