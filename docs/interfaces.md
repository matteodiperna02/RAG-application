# Interfaces

Contracts between the parts of the system: the Inngest events that start each workflow, the output of each run, the data stored in Qdrant and the Pydantic models exchanged between steps. Changing any of these is a breaking change for the UI or for data already stored.

---

## 1. Inngest app

| Property | Value |
|---|---|
| App ID | `rag_app` (`config.INNGEST_APP_ID`) |
| Serve endpoint | `http://127.0.0.1:8000/api/inngest` |
| Mode | dev (`is_production=False`): no event key or signing key |
| Serializer | `inngest.PydanticSerializer()`: steps may return Pydantic models |

| Function ID (dashboard name) | Python function | Trigger event |
|---|---|---|
| `RAG: Ingest PDF` | `rag_ingest_pdf` | `rag/ingest_pdf` |
| `RAG: Query PDF` | `rag_query_pdf_ai` | `rag/query_pdf_ai` |

---

## 2. Event `rag/ingest_pdf`

Indexes one PDF.

### 2.1 Event data

| Field | Type | Required | Description |
|---|---|---|---|
| `pdf_path` | string | yes | Path to the PDF **on the machine running the backend**. The UI sends an absolute path inside `uploads/`. |
| `source_id` | string | no | Identifier stored with each chunk and shown as the source. Defaults to `pdf_path`. The UI sends the file name. |

```json
{
  "name": "rag/ingest_pdf",
  "data": { "pdf_path": "/Users/me/RAG-application/uploads/report.pdf", "source_id": "report.pdf" }
}
```

### 2.2 Steps

| Step ID | Output type |
|---|---|
| `load-and-chunk` | `RAGIngestPlan` |
| `embed-and-upsert-1` … `embed-and-upsert-N` | `RAGUpsertResult`, one step per batch of `EMBED_BATCH_SIZE` (100) chunks |

### 2.3 Run output

```json
{ "ingested": 42 }
```

| Field | Type | Description |
|---|---|---|
| `ingested` | integer | Number of chunks written to Qdrant, summed over all batches. `0` if the PDF has no extractable text (no batch step runs). |

---

## 3. Event `rag/query_pdf_ai`

Answers one question from the indexed documents. Each question is independent: there's no chat history.

### 3.1 Event data

| Field | Type | Required | Description |
|---|---|---|---|
| `question` | string | yes | The user's question. |
| `top_k` | integer | no | Number of passages to retrieve. Default `5`; the UI allows 1–20. |

```json
{ "name": "rag/query_pdf_ai", "data": { "question": "What is a bipartite graph?", "top_k": 5 } }
```

### 3.2 Steps

| Step ID | Kind | Output |
|---|---|---|
| `embed-and-search` | `step.run` | `RAGSearchResult` |
| `llm-answer` | `step.ai.infer` | OpenAI chat completion (raw) |

### 3.3 Run output (`RAGQueryResult`)

```json
{
  "answer": "A bipartite graph is a graph whose vertices can be split into two sets ...",
  "sources": ["GraphTheory.pdf"],
  "num_contexts": 5,
  "citations": [
    {
      "source": "GraphTheory.pdf",
      "page": 12,
      "text": "full text of the retrieved chunk ...",
      "quotes": ["A graph is bipartite if its vertex set can be partitioned into two sets ..."]
    }
  ]
}
```

| Field | Type | Description |
|---|---|---|
| `answer` | string | The model's answer. If the passages don't contain it, the answer says so. |
| `sources` | string[] | Distinct `source` values of the retrieved passages, in no particular order. |
| `num_contexts` | integer | Number of passages sent to the model. |
| `citations` | `RAGCitation[]` | One entry per retrieved passage, most similar first. `quotes` holds the sentences the model quoted from that passage (empty if none). |

### 3.4 LLM response schema (`ANSWER_FORMAT`)

The chat model must reply with JSON that matches this strict schema (OpenAI structured outputs):

```json
{
  "answer": "string",
  "evidence": [ { "passage": 1, "quote": "exact sentence copied from passage [1]" } ]
}
```

`passage` is 1-based and refers to the numbered passages in the prompt. Entries with an invalid passage number (out of range, not an integer, or a boolean) or an empty quote are dropped. If the reply isn't the expected JSON object, the raw text is used as `answer` and there is no evidence. The schema, prompt and parsing are in [backend/answer.py](../src/rag_application/backend/answer.py).

---

## 4. Qdrant collection

| Property | Value |
|---|---|
| Name | `docs` (`config.QDRANT_COLLECTION`) |
| Vector size / distance | 3072 / Cosine |
| Point ID | `point_id(source_id, i)` in `backend/vector_db.py`: `str(uuid.uuid5(uuid.NAMESPACE_URL, f"{source_id}:{i}"))`, with `i` the chunk index in the document |

Payload:

| Key | Type | Description |
|---|---|---|
| `source` | string | The `source_id` of the event. |
| `page` | integer | 1-based page the chunk comes from. Missing on points ingested before page numbers were added. |
| `text` | string | The chunk text. |

---

## 5. Pydantic models

Defined in [src/rag_application/backend/custom_types.py](../src/rag_application/backend/custom_types.py).

| Model | Fields | Used as |
|---|---|---|
| `RAGIngestPlan` | `source_id: str`, `file_hash: str`, `num_chunks: int`, `num_pages: int`, `batch_size: int` | Output of `load-and-chunk` |
| `RAGUpsertResult` | `ingested: int` | Output of each `embed-and-upsert-N` and of the ingest run |
| `RAGCitation` | `source: str`, `page: int \| None`, `text: str`, `quotes: list[str] = []` | One retrieved passage |
| `RAGSearchResult` | `contexts: list[str]`, `sources: list[str]`, `citations: list[RAGCitation]` | Output of `embed-and-search` |
| `RAGQueryResult` | `answer: str`, `sources: list[str]`, `num_contexts: int`, `citations: list[RAGCitation]` | Output of the query run |

---

## 6. UI client API

[src/rag_application/ui/rag_client.py](../src/rag_application/ui/rag_client.py) wraps the events above for the UI.

| Function | Returns | Timeout | Errors |
|---|---|---|---|
| `is_dev_server_up()` | `bool`: the Inngest dev server answers at `INNGEST_DEV_URL` | 2 s | — |
| `ingest_pdf(path, source_id)` | number of chunks stored | 1800 s | `RunFailed`, `TimeoutError`, `requests` errors |
| `ask(question, top_k)` | the run output of § 3.3 as a dict | 120 s | `RunFailed`, `TimeoutError`, `requests` errors |

Polling: `GET {INNGEST_DEV_URL}/v1/events/{event_id}/runs` every 0.5 s. A run counts as done with status `Completed`, `Succeeded`, `Success` or `Finished`, and as failed with `Failed` or `Cancelled`.

---

## 7. Tests that guard these contracts

A change that breaks one of the contracts above makes one of these tests fail ([development.md § 4](development.md#4-tests)).

| Contract | Test |
|---|---|
| Function IDs and trigger events (§ 1) | `tests/smoke/test_inngest_endpoint.py` |
| Run outputs and Pydantic models (§ 2.3, § 3.3, § 5) | `tests/unit/test_models.py`, `tests/unit/test_functions.py` |
| LLM response schema and prompt (§ 3.4) | `tests/unit/test_answer.py` (including an exact prompt snapshot) |
| Point IDs (§ 4) | `tests/unit/test_point_ids.py` (pins a known ID) |
| Qdrant payload and search output (§ 4) | `tests/integration/test_vector_db.py` |
| UI client API (§ 6) | `tests/unit/test_rag_client.py` |
