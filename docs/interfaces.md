# Interfaces

Contracts between the parts of the system: the Inngest events that start each workflow, the output of each run, the data stored in Qdrant and the Pydantic models exchanged between steps. Changing any of these is a breaking change for the UI or for data already stored.

---

## 1. Inngest app

| Property | Value |
|---|---|
| App ID | `rag_app` (`config.INNGEST_APP_ID`) |
| Serve endpoint | `http://127.0.0.1:8010/api/inngest` |
| Mode | dev (`is_production=False`): no event key or signing key |
| Serializer | `inngest.PydanticSerializer()`: steps may return Pydantic models |

| Function ID (dashboard name) | Python function | Trigger event |
|---|---|---|
| `RAG: Ingest PDF` | `rag_ingest_pdf` | `rag/ingest_pdf` |
| `RAG: Query PDF` | `rag_query_pdf_ai` | `rag/query_pdf_ai` |
| `RAG: List documents` | `rag_list_documents` | `rag/list_documents` |
| `RAG: Clean up ingestions` | `rag_cleanup_ingestions` | cron `CLEANUP_CRON` (`0 3 * * *`, UTC) |
| `RAG: Ingest PDF-failure` | `discard_failed_ingest` (on_failure of `rag_ingest_pdf`) | `inngest/function.failed` |

---

## 2. Event `rag/ingest_pdf`

Indexes one PDF. The document's identity is the SHA-256 of the file's bytes (`doc_id`), computed by the backend; the name is only for display ([ADR-0012](adr/0012-content-hash-document-identity.md)).

### 2.1 Event data

| Field | Type | Required | Description |
|---|---|---|---|
| `pdf_path` | string | yes | Path to the PDF **on the machine running the backend**. The UI sends an absolute path `uploads/<doc_id>/<file name>`. |
| `source_name` | string | no | Display name, stored as `source` with each chunk and shown under **Sources**. Defaults to the PDF's file name. The UI sends the uploaded file's name. |
| `replace` | boolean | no | Default `true`: also remove every stored document with the same `source_name` (a new version replaces the old one). `false`: documents with the same name coexist. |
| `source_id` | string | no | **Deprecated**, the 0.1.0 name of `source_name`; used only when `source_name` is missing. |

```json
{
  "name": "rag/ingest_pdf",
  "data": { "pdf_path": "/srv/rag-application/uploads/3f2a…/report.pdf", "source_name": "report.pdf", "replace": true }
}
```

**Flow control:** at most `INGEST_PARALLEL_STEPS` (4) steps run at once across all ingestions, and at most `INGEST_THROTTLE_PER_MINUTE` (20) ingestions start per minute; the others wait in the queue. Ingestions of the same name may overlap: the one started last is kept ([ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md)).

### 2.2 Steps

| Step ID | Output type |
|---|---|
| `load-and-chunk` | `RAGIngestPlan`: hashes the file (`doc_id`), chunks it into `CHUNKS_DIR/<doc_id>.json` (or reuses that file), returns counts, `ingest_id` (the run ID) and `ingested_at` |
| `embed-and-upsert-1` … `embed-and-upsert-N` | `RAGUpsertResult`, one step per batch of `EMBED_BATCH_SIZE` (100) chunks, run in parallel; points stored with `active: false` |
| `activate` | `RAGActivateResult`: makes the run's points active and, in the same request, removes the active points with the same `doc_id` and, with `replace`, with the same `source` (including 0.1.0 points without `doc_id`) stored by earlier ingestions; `superseded` when a later ingestion was already active |

On failure, the handler `RAG: Ingest PDF-failure` (event `inngest/function.failed`) removes the run's inactive points.

### 2.3 Run output (`RAGIngestResult`)

```json
{ "doc_id": "3f2a9c1e…", "source_name": "report.pdf", "ingested": 42, "deleted": 57, "superseded": false }
```

| Field | Type | Description |
|---|---|---|
| `doc_id` | string | SHA-256 of the PDF (64 hex characters). |
| `source_name` | string | The display name stored with the chunks. |
| `ingested` | integer | Number of chunks written to Qdrant, summed over all batches. `0` if the PDF has no extractable text (no batch step runs). |
| `deleted` | integer | Points removed by `activate`: an earlier copy of the same file and, with `replace`, the documents with the same name. |
| `superseded` | boolean | `true` if an ingestion of the same document or name, started later, was already active: this run's points were removed and `ingested` is `0`. |

---

## 3. Event `rag/query_pdf_ai`

Answers one question from the indexed documents. Each question is independent: there's no chat history.

### 3.1 Event data

| Field | Type | Required | Description |
|---|---|---|---|
| `question` | string | yes | The user's question. |
| `top_k` | integer | no | Number of passages to retrieve. Default `5`; the UI allows 1–20. |
| `doc_ids` | string[] | no | Search only these documents (`doc_id` of documents ingested since 0.2.0). |
| `legacy_sources` | string[] | no | Search only these documents ingested by 0.1.0, by name; matches only points without `doc_id`. |

Without `doc_ids` and `legacy_sources` (or with both empty), every document is searched. With either, the filter is applied inside Qdrant, so `top_k` returns the best chunks of the selected documents. The UI sends them only when some documents are unchecked in the library [ADR-0013](adr/0013-document-library-and-scoped-questions.md).

```json
{ "name": "rag/query_pdf_ai", "data": { "question": "What is a bipartite graph?", "top_k": 5, "doc_ids": ["3f2a9c1e…"] } }
```

### 3.2 Steps

| Step ID | Kind | Output |
|---|---|---|
| `embed-and-search` | `step.run` | `RAGSearchResult`: `top_k` passages, or `RAG_RERANK_CANDIDATES` with reranking |
| `rerank` | `step.run` | `RAGSearchResult`: the best `top_k`, each citation with `rerank_score`. Only when reranking is on ([ADR-0020](adr/0020-local-cross-encoder-reranking.md)) |
| `llm-answer` | `step.ai.infer` | OpenAI chat completion (raw) |

### 3.3 Run output (`RAGQueryResult`)

```json
{
  "answer": "A bipartite graph is a graph whose vertices can be split into two sets ...",
  "sources": ["GraphTheory.pdf"],
  "num_contexts": 5,
  "citations": [
    {
      "doc_id": "3f2a9c1e…",
      "source": "GraphTheory.pdf",
      "page": 12,
      "text": "full text of the retrieved chunk ...",
      "quotes": ["A graph is bipartite if its vertex set can be partitioned into two sets ..."],
      "rerank_score": 0.93
    }
  ]
}
```

| Field | Type | Description |
|---|---|---|
| `answer` | string | The model's answer. If the passages don't contain it, the answer says so. |
| `sources` | string[] | Distinct `source` values of the retrieved passages, sorted. Two documents with the same name appear once here: tell them apart by `citations[].doc_id`. |
| `num_contexts` | integer | Number of passages sent to the model. |
| `citations` | `RAGCitation[]` | One entry per retrieved passage, most relevant first (by the reranker's `rerank_score` when reranking is on, otherwise by search rank). `quotes` holds the sentences the model quoted from that passage (empty if none). The UI shows as sources only the documents with at least one quote. |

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

## 3b. Event `rag/list_documents`

Lists every stored document, for the UI's library. No event data.

| Step ID | Output |
|---|---|
| `list-documents` | `RAGDocumentList` |

Run output:

```json
{ "documents": [
    { "doc_id": null, "source": "Fact-Sheet.pdf", "chunks": 30 },
    { "doc_id": "e2ddab7f…", "source": "GraphTheory.pdf", "chunks": 5 }
] }
```

One entry per `doc_id`; documents ingested by 0.1.0 have `doc_id: null` and are grouped by name. Sorted by name (case-insensitive), then `doc_id`. Ingestions in progress (`active: false`) are not listed.

## 3c. Function `RAG: Clean up ingestions`

Runs daily on `CLEANUP_CRON` (03:00 UTC). One step, `discard-stale-ingests` (`RAGCleanupResult`), removes the points with `active: false` whose ingestion started more than `STALE_INGEST_HOURS` (24) ago: runs that were cancelled or lost before their failure handler ran ([ADR-0017](adr/0017-parallel-store-then-switch-ingestion.md)). Run output: `{"discarded": n}`.

---

## 4. Qdrant collection

| Property | Value |
|---|---|
| Name | `docs` (`config.QDRANT_COLLECTION`). After a re-index it's an alias of the physical collection `docs_vN`; every operation works through the alias. |
| Vectors | `dense`: 3072 floats, cosine. `bm25`: sparse, `modifier=idf`, computed from `text` by `backend/sparse.py` (see [ADR-0016](adr/0016-hybrid-search-bm25-rrf.md)). Collections created before 0.4.0 have one unnamed 3072-float vector and are searched dense only until re-indexed. |
| Point ID | `point_id(doc_id, i, ingest_id)` in `backend/vector_db.py`: `str(uuid.uuid5(uuid.NAMESPACE_URL, f"{doc_id}:{i}:{ingest_id}"))`, with `i` the chunk index in the document and `ingest_id` the ingest run ID. Points stored before 0.4.0 and by the evaluation use `f"{doc_id}:{i}"`; points ingested by 0.1.0 used the file name instead of `doc_id`. |
| Payload indexes | `doc_id`, `source`, `ingest_id` (keyword), `active` (bool), `ingested_at` (float), created by `QdrantStorage()` when missing |

Payload:

| Key | Type | Description |
|---|---|---|
| `doc_id` | string | SHA-256 of the PDF. Missing on points ingested by 0.1.0. |
| `source` | string | Display name: the event's `source_name`. |
| `chunk_index` | integer | Position of the chunk in the document, from 0. Missing on points ingested by 0.1.0. |
| `page` | integer | 1-based page the chunk comes from. Missing on points ingested before page numbers were added. |
| `text` | string | The chunk text. |
| `ingest_id` | string | ID of the ingestion that stored the point (the run ID). Missing before 0.4.0. |
| `ingested_at` | float | When that ingestion started, in seconds since the epoch. Missing before 0.4.0. |
| `active` | boolean | `false` until the ingestion's `activate` step; searches and the library skip `false`. Missing (= visible) before 0.4.0. |

---

## 5. Pydantic models

Defined in [src/rag_application/backend/custom_types.py](../src/rag_application/backend/custom_types.py).

| Model | Fields | Used as |
|---|---|---|
| `RAGDocument` | `doc_id: str \| None`, `source: str`, `chunks: int` | One stored document |
| `RAGDocumentList` | `documents: list[RAGDocument]` | Output of `list-documents` and of the list run |
| `RAGIngestPlan` | `doc_id: str`, `source_name: str`, `replace: bool`, `num_chunks: int`, `num_pages: int`, `batch_size: int`, `ingest_id: str`, `ingested_at: float` | Output of `load-and-chunk` |
| `RAGActivateResult` | `deleted: int`, `superseded: bool = False` | Output of `activate` |
| `RAGCleanupResult` | `discarded: int` | Output of the daily clean-up |
| `RAGUpsertResult` | `ingested: int` | Output of each `embed-and-upsert-N` |
| `RAGIngestResult` | `doc_id: str`, `source_name: str`, `ingested: int`, `deleted: int`, `superseded: bool = False` | Output of the ingest run |
| `RAGCitation` | `doc_id: str \| None = None`, `source: str`, `page: int \| None`, `text: str`, `quotes: list[str] = []`, `rerank_score: float \| None = None` | One retrieved passage; `doc_id` is `None` for 0.1.0 points; `rerank_score` is the reranker's relevance, 0–1, and `None` when reranking is off ([ADR-0020](adr/0020-local-cross-encoder-reranking.md)) |
| `RAGSearchResult` | `contexts: list[str]`, `sources: list[str]`, `citations: list[RAGCitation]` | Output of `embed-and-search` |
| `RAGQueryResult` | `answer: str`, `sources: list[str]`, `num_contexts: int`, `citations: list[RAGCitation]` | Output of the query run |

---

## 6. UI client API

[src/rag_application/ui/rag_client.py](../src/rag_application/ui/rag_client.py) wraps the events above for the UI.

| Function | Returns | Timeout | Errors |
|---|---|---|---|
| `is_dev_server_up()` | `bool`: the Inngest dev server answers at `INNGEST_DEV_URL` | 2 s | — |
| `ingest_pdf(path, source_name, replace=True)` | the run output of § 2.3 as a dict (`ingested` and `deleted` default to 0) | 1800 s | `RunFailed`, `TimeoutError`, `requests` errors |
| `ask(question, top_k, doc_ids=None, legacy_sources=None)` | the run output of § 3.3 as a dict; the scope fields are sent only when not empty | 120 s | `RunFailed`, `TimeoutError`, `requests` errors |
| `list_documents()` | the `documents` list of § 3b | 60 s | `RunFailed`, `TimeoutError`, `requests` errors |

Polling, every 0.2 s: first the dev server's GraphQL API, `POST {INNGEST_DEV_URL}/v0/gql` with `event(query: {eventId}) { functionRuns { status output } }`, which shows a run as soon as it ends; on any unexpected error, the REST API `GET {INNGEST_DEV_URL}/v1/events/{event_id}/runs`, which lists a run only ~15 s after it ends ([ADR-0014](adr/0014-poll-runs-through-graphql.md)). Statuses are compared case-insensitively. A run counts as done with status `Completed`, `Succeeded`, `Success` or `Finished`, and as failed with `Skipped`, `Failed` or `Cancelled`.

---

## 7. Tests that guard these contracts

A change that breaks one of the contracts above makes one of these tests fail ([development.md § 4](development.md#4-tests)).

| Contract | Test |
|---|---|
| Function IDs and trigger events (§ 1) | `tests/smoke/test_inngest_endpoint.py` |
| Run outputs and Pydantic models (§ 2.3, § 3.3, § 5) | `tests/unit/test_models.py`, `tests/unit/test_functions.py` |
| LLM response schema and prompt (§ 3.4) | `tests/unit/test_answer.py` (including an exact prompt snapshot) |
| Point IDs (§ 4) | `tests/unit/test_point_ids.py` (pins a known ID) |
| Qdrant payload and search output, document list, scoped search (§ 3, § 3b, § 4) | `tests/integration/test_vector_db.py` |
| Document identity and store then switch: `activate`, `replace`, same-name documents, inactive points (§ 2, § 4) | `tests/integration/test_document_identity.py` |
| UI client API (§ 6) | `tests/unit/test_rag_client.py` |
