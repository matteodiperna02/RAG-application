# Qdrant: what it is and how this project uses it

This document explains what a vector database is, what Qdrant does, and how the code in [src/rag_application/backend/vector_db.py](../../src/rag_application/backend/vector_db.py) uses it to store and search PDF chunks. To run the Qdrant server locally, see [docker.md](docker.md). For the overall application design, see [architecture.md](../architecture.md).

---

## 1. What Qdrant is

Qdrant is a **vector database**: it stores lists of numbers (vectors) and quickly finds the ones most similar to a given vector.

In a RAG app, each chunk of a PDF is turned into a vector by an embedding model. Texts with similar meaning get vectors that are close to each other. When the user asks a question, the question is turned into a vector too, and Qdrant returns the chunks whose vectors are closest to it: these are the passages most likely to contain the answer.

| Feature | What it means |
|---|---|
| **Similarity search** | Given a vector, returns the `k` closest stored vectors in milliseconds, even with millions of them. |
| **Payloads** | Each vector carries a JSON object with the human-readable data, here the chunk text, the PDF it came from and its page. |
| **Collections** | Named groups of vectors with the same size, like tables in a SQL database. |
| **Upsert** | Insert a point, or replace it if one with the same ID already exists. Re-ingesting a PDF does not create duplicates. |
| **Persistence** | Data is written to disk (`./qdrant_storage` through the Docker volume), so it survives restarts. |
| **Dashboard** | A web UI at http://localhost:6333/dashboard to browse collections and points. |

### Why it fits a RAG app

The LLM cannot read every PDF for every question: it would be slow, expensive and over its context limit. Qdrant narrows the PDFs down to the few chunks that matter:

1. **Ingest:** chunk text → OpenAI embedding (3072 numbers) → stored in Qdrant with the text as payload.
2. **Query:** question → OpenAI embedding → Qdrant returns the 5 closest chunks → their text goes into the LLM prompt.

---

## 2. Key concepts

| Concept | In this project |
|---|---|
| **Server** | The Qdrant program, running in the Docker container `qdrantRagDb` on port `6333`. |
| **Client** | `QdrantClient`, from the `qdrant-client` Python package. Sends HTTP requests to the server. |
| **Collection** | `docs` (`QDRANT_COLLECTION`): holds every chunk of every ingested PDF. |
| **Point** | One stored item: an **ID**, a **vector** and a **payload**. One point = one PDF chunk. |
| **Vector** | The embedding of a chunk: 3072 floats from OpenAI `text-embedding-3-large`. |
| **Dimension (`size`)** | How many numbers each vector has. Fixed when the collection is created and must match the embedding model: `3072`. |
| **Payload** | `{"source": "report.pdf", "page": 3, "text": "...chunk text..."}`: what we get back, send to the LLM and show as a citation. |
| **Distance** | The formula that measures how close two vectors are. Here `COSINE`: compares the direction of the vectors, the usual choice for text embeddings. |
| **Top-k** | How many results a search returns (`top_k=5` by default). More results give the LLM more context but take more tokens. |

---

## 3. The code, line by line

The class lives in [src/rag_application/backend/vector_db.py](../../src/rag_application/backend/vector_db.py). This is the core of the file, written for the installed `qdrant-client` 1.20, with page-aware citations and defaults read from `config.py`. The parts added for document identity (payload indexes, `count`, `delete`, `point_id`, `stale_points_filter`, and `doc_id` in the citations) are explained in § 3.8, and hybrid search with re-indexing in § 3.10 and § 3.11:

```python
from qdrant_client import QdrantClient
from qdrant_client.models import VectorParams, Distance, PointStruct

from rag_application.config import EMBED_DIM, QDRANT_COLLECTION, QDRANT_URL


class QdrantStorage:
    def __init__(self, url=QDRANT_URL, collection=QDRANT_COLLECTION, dim=EMBED_DIM):
        self.client = QdrantClient(url=url, timeout=30)
        self.collection = collection
        if not self.client.collection_exists(self.collection):
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )

    def upsert(self, ids, vectors, payloads):
        points = [
            PointStruct(id=ids[i], vector=vectors[i], payload=payloads[i])
            for i in range(len(ids))
        ]
        self.client.upsert(self.collection, points=points)

    def search(self, query_vector, top_k: int = 5):
        results = self.client.query_points(
            collection_name=self.collection,
            query=query_vector,
            with_payload=True,
            limit=top_k,
        ).points

        contexts = []
        sources = set()
        citations = []

        for r in results:
            payload = getattr(r, "payload", None) or {}
            text = payload.get("text", "")
            source = payload.get("source", "")
            if text:
                contexts.append(text)
                sources.add(source)
                citations.append({"source": source, "page": payload.get("page"), "text": text})

        return {"contexts": contexts, "sources": list(sources), "citations": citations}
```

### 3.1 The imports

```python
from qdrant_client import QdrantClient
from qdrant_client.models import VectorParams, Distance, PointStruct
```

| Name | What it is |
|---|---|
| `QdrantClient` | The object that talks to the Qdrant server over HTTP. All database operations are its methods: `collection_exists`, `create_collection`, `upsert`, `query_points`. |
| `VectorParams` | The settings of the vectors in a collection: their size and the distance formula. Used once, when the collection is created. |
| `Distance` | The list of available similarity formulas: `COSINE`, `EUCLID`, `DOT`, `MANHATTAN`. |
| `PointStruct` | One point to store: an `id`, a `vector` and a `payload`. `upsert` takes a list of these. |

`qdrant_client` is the package installed by `uv` as `qdrant-client`. It contains no database: it only sends requests to the server running in Docker.

### 3.2 The class

```python
class QdrantStorage:
```

The class wraps the Qdrant client behind three methods, so the rest of the app never deals with Qdrant's API directly. The Inngest functions in `backend/main.py` just do `QdrantStorage().upsert(...)` or `QdrantStorage().search(...)`.

| Method | Called by | Does |
|---|---|---|
| `__init__` | `QdrantStorage()` | Connects to the server and makes sure the collection exists. |
| `upsert` | the ingest function (`rag/ingest_pdf`) | Stores chunk vectors and their text. |
| `search` | the query function (`rag/query_pdf_ai`) | Finds the chunks closest to a question. |

> **Indentation matters.** `def upsert` and `def search` start at 4 spaces, at the same level as `def __init__`. If they are indented further (inside `__init__` or inside the `if`), Python treats them as local functions that disappear when `__init__` ends, and `QdrantStorage().upsert(...)` fails with `AttributeError`.

### 3.3 The constructor: connecting to the server

```python
def __init__(self, url="http://localhost:6333", collection="docs", dim=3072):
    self.client = QdrantClient(url=url, timeout=30)
    self.collection = collection
```

`__init__` runs every time you write `QdrantStorage()`. All three arguments have defaults, so in this project you normally pass none.

| Argument | Default | Purpose |
|---|---|---|
| `url` | `QDRANT_URL` = `http://localhost:6333` | Where the server is: the port published by the Docker container `qdrantRagDb`. In production, the URL of a deployed Qdrant or of Qdrant Cloud. |
| `collection` | `QDRANT_COLLECTION` = `docs` | The name of the collection every PDF chunk goes into. |
| `dim` | `EMBED_DIM` = `3072` | The vector size. It must equal the output size of the embedding model, `text-embedding-3-large` (3072 numbers). With another model this changes, e.g. 1536 for `text-embedding-3-small`. |

| Line | Purpose |
|---|---|
| `self.client = QdrantClient(url=url, timeout=30)` | Creates the client and stores it on the object, so `upsert` and `search` can use it. `timeout=30` means each request waits up to 30 seconds for the server before raising an error. |
| `self.collection = collection` | Stores the collection name, so the other methods know where to read and write. |

If the container is not running, nothing fails on these two lines: the first request to the server (`collection_exists`, just below) is where the connection error appears.

### 3.4 The constructor: creating the collection

> **Since hybrid search** (the collection has two named vectors, `dense` and `bm25`): see § 3.10. The code below is the dense-only version, kept because it explains the basics.

```python
    if not self.client.collection_exists(self.collection):
        self.client.create_collection(
            collection_name=self.collection,
            vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
        )
```

| Line | Purpose |
|---|---|
| `self.client.collection_exists(self.collection)` | Asks the server whether `docs` already exists. Returns `True` or `False`. |
| `if not ...:` | Create the collection only the first time. Calling `create_collection` on a collection that already exists raises an error, and the data must not be wiped on every start. |
| `create_collection(collection_name=self.collection, ...)` | Creates the empty `docs` collection. Qdrant writes it to `qdrant_storage/collections/docs/` through the Docker volume. |
| `vectors_config=VectorParams(...)` | Fixes, for the whole collection, how big every vector is and how closeness is measured. |
| `size=dim` | Every vector stored here must have exactly 3072 numbers; anything else is rejected. |
| `distance=Distance.COSINE` | Closeness is the cosine of the angle between two vectors: it compares their *direction*, not their length. It is the standard choice for text embeddings, and OpenAI embeddings are designed for it. |

The size and distance cannot be changed afterwards. To change them, delete the collection (from the dashboard) and let the constructor create it again.

### 3.5 `upsert`: storing chunks

> **Since hybrid search** (each point also gets a BM25 vector computed from its text): see § 3.10. The code below is the dense-only version, kept because it explains the basics.

```python
def upsert(self, ids, vectors, payloads):
    points = [
        PointStruct(id=ids[i], vector=vectors[i], payload=payloads[i])
        for i in range(len(ids))
    ]
    self.client.upsert(self.collection, points=points)
```

The method takes three lists of the same length. Position `i` in each list describes the same chunk:

| Argument | Example | Content |
|---|---|---|
| `ids` | `["3f2a9c1e-...", "8b71d0aa-..."]` | One unique ID per chunk. Qdrant accepts only unsigned integers or UUIDs. The app uses `uuid5(f"{doc_id}:{i}")`, with `doc_id` the SHA-256 of the PDF, which always gives the same ID for the same chunk of the same file ([ADR-0004](../adr/0004-deterministic-point-ids.md), [ADR-0012](../adr/0012-content-hash-document-identity.md)). |
| `vectors` | `[[0.012, -0.031, ...], ...]` | One 3072-number embedding per chunk, from OpenAI. |
| `payloads` | `[{"doc_id": "3f2a…", "source": "report.pdf", "chunk_index": 0, "page": 1, "text": "..."}, ...]` | The human-readable data for each chunk, returned later by `search`. |

**Building the points.** The list comprehension pairs the three lists into `PointStruct` objects, the format Qdrant requires. It is the short form of:

```python
points = []
for i in range(len(ids)):            # i = 0, 1, 2, ... one per chunk
    points.append(PointStruct(id=ids[i], vector=vectors[i], payload=payloads[i]))
```

**Sending them.** `self.client.upsert(self.collection, points=points)` sends all points in one request. The first argument is the collection name.

- *Upsert* = update or insert: a point whose ID is new is added; a point whose ID already exists is overwritten. Because the IDs are deterministic, ingesting the same PDF twice replaces its chunks instead of duplicating them.
- By default (`wait=True`) the call returns only after Qdrant has saved the points, so a search right after sees them.
- The method returns nothing. Qdrant raises an error if a vector has the wrong size or an ID is invalid.

### 3.6 `search`: finding relevant chunks

> **Since hybrid search** (the search combines dense and BM25 results with RRF): see § 3.10. The code below is the dense-only version, kept because it explains the basics.

```python
def search(self, query_vector, top_k: int = 5):
```

| Argument | Purpose |
|---|---|
| `query_vector` | The embedding of the user's question (3072 numbers). It must come from the same model used at ingest, or the distances are meaningless. |
| `top_k: int = 5` | How many chunks to return. More chunks give the LLM more context but use more tokens; 5 is a good default. |

**Step 1: ask Qdrant for the nearest points.**

```python
results = self.client.query_points(
    collection_name=self.collection,
    query=query_vector,
    with_payload=True,
    limit=top_k,
).points
```

| Argument | Purpose |
|---|---|
| `collection_name=self.collection` | Search in `docs`. |
| `query=query_vector` | The vector to compare against every stored vector. |
| `with_payload=True` | Return each point's payload. Without it, you get only IDs and scores, and no text. |
| `limit=top_k` | Return at most `top_k` points. |
| `.points` | `query_points` returns a `QueryResponse` object; its `.points` attribute is the list of results. |

Each result is a `ScoredPoint`, sorted from most to least similar:

```python
ScoredPoint(id="3f2a9c1e-...", version=3, score=0.82,
            payload={"source": "report.pdf", "page": 4, "text": "Revenue grew 12% in 2024..."},
            vector=None)
```

`score` is the cosine similarity: closer to 1 means more similar.

**Step 2: prepare the outputs.**

```python
contexts = []
sources = set()
citations = []
```

`contexts` is a list because order matters (most relevant first). `sources` is a set so each PDF is listed once, even if several of its chunks match. `citations` keeps, for each result and in the same order, its source, page and text: this is what lets the answer point to a specific page.

**Step 3: read each result.**

```python
for r in results:
    payload = getattr(r, "payload", None) or {}
    text = payload.get("text", "")
    source = payload.get("source", "")
    if text:
        contexts.append(text)
        sources.add(source)
        citations.append({"source": source, "page": payload.get("page"), "text": text})
```

| Line | Purpose |
|---|---|
| `getattr(r, "payload", None) or {}` | Reads `r.payload`; if it is missing or `None`, uses an empty dict instead, so the next lines never crash. |
| `payload.get("text", "")` | The chunk text, or an empty string if the payload has no `text`. |
| `payload.get("source", "")` | The PDF the chunk came from. |
| `if text:` | Skips results with no text: they would give the LLM nothing. |
| `contexts.append(text)` / `sources.add(source)` | Collects the text and the source. |
| `citations.append({...})` | Keeps the link between text, source and page. `payload.get("page")` is `None` for points ingested before page numbers were stored. |

**Step 4: return.**

```python
return {"contexts": contexts, "sources": list(sources), "citations": citations}
```

This line is at the level of `for`, **after** the loop. If it is indented inside the loop, the function returns after the first result and `top_k` is ignored. `list(sources)` turns the set back into a list, because the result is sent through Inngest as JSON and JSON has no sets.

Example result:

```python
{"contexts": ["Revenue grew 12% in 2024...", "The main driver was..."],
 "sources": ["report.pdf"],
 "citations": [{"source": "report.pdf", "page": 4, "text": "Revenue grew 12% in 2024..."},
               {"source": "report.pdf", "page": 5, "text": "The main driver was..."}]}
```

The citations are numbered `[1]`, `[2]`, … in the `gpt-4o-mini` prompt, so the model can say which passage each quote comes from; the sources are shown to the user under the answer. Returning only `contexts` and `sources` would lose the link between each passage and its PDF; `citations` keeps it.

### 3.7 Changes from earlier qdrant-client versions

Many examples call `self.client.search(collection_name=..., query_vector=..., with_payload=True, limit=top_k)`. That method was removed from `qdrant-client`, and version 1.20 (installed in this project) no longer has it. Compared with a minimal implementation:

| Minimal example / older client | This project |
|---|---|
| `results = self.client.search(...)` | `results = self.client.query_points(...).points` |
| `query_vector=query_vector` | `query=query_vector` |
| Payload `{source, text}` | Payload `{source, page, text}` |
| Returns `{contexts, sources}` | Also returns `citations` (each with `doc_id`), and `sources` sorted |
| Point IDs from the file | Point IDs from the content hash; a document's old points are deleted before re-ingestion (§ 3.8) |
| Hard-coded URL and collection | Defaults from `config.py`, overridable with `QDRANT_URL` and `QDRANT_COLLECTION` |

The shape of each result (`r.payload`) is the same.

### 3.8 Deleting a document: payload indexes, `count` and `delete`

A document is identified by `doc_id`, the SHA-256 of its bytes, stored in every point's payload next to the display name `source` ([ADR-0012](../adr/0012-content-hash-document-identity.md)). Before storing a document, the ingest function deletes its old points with a **filter** on the payload:

```python
def stale_points_filter(doc_id: str, source: str, replace: bool) -> Filter:
    same_doc = FieldCondition(key="doc_id", match=MatchValue(value=doc_id))
    if not replace:
        return Filter(must=[same_doc])
    same_name = FieldCondition(key="source", match=MatchValue(value=source))
    return Filter(should=[same_doc, same_name])
```

| Filter clause | Meaning |
|---|---|
| `must=[a]` | Every condition must match: "points of this document". |
| `should=[a, b]` | At least one must match: "points of this document, **or** any point named like it". Points stored by 0.1.0 have a `source` but no `doc_id`, so the name condition catches them too. |
| `FieldCondition(key, match=MatchValue(value))` | Exact match on one payload field. |

```python
    def count(self, query_filter: Filter | None = None) -> int:
        return self.client.count(self.collection, count_filter=query_filter, exact=True).count

    def delete(self, query_filter: Filter) -> int:
        n = self.count(query_filter)
        if n:
            self.client.delete(self.collection, points_selector=FilterSelector(filter=query_filter), wait=True)
        return n
```

- `count(..., exact=True)` counts precisely instead of estimating; `delete` returns that number, which ends up as `deleted` in the run output.
- `FilterSelector` deletes every point matching the filter, without knowing their IDs. `wait=True` returns only once the delete is applied, so the following upserts can't race with it.

**Payload indexes.** Without an index, Qdrant answers a filter by scanning every point. `QdrantStorage()` creates a **keyword index** on `doc_id` and on `source` when they're missing (`create_payload_index(..., PayloadSchemaType.KEYWORD)`), including on a `docs` collection created by 0.1.0. In the dashboard they appear under the collection's **Info → Payload schema**.

**Looking at one document in the dashboard:** **Collections → docs → Points**, then filter by `doc_id` (or by `source` to see every version of a name). The run output in the Inngest dashboard shows the `doc_id` of each ingestion.

### 3.9 The library and scoped searches: `scroll`, `MatchAny`, `IsEmptyCondition`

**Listing documents.** `list_documents()` reads the collection page by page with `scroll`, asking only for the payload fields it needs and no vectors:

```python
points, offset = self.client.scroll(
    self.collection, limit=SCROLL_PAGE, offset=offset, with_payload=["doc_id", "source"], with_vectors=False
)
```

`scroll` returns a page of points and the offset of the next page (`None` at the end). The points are counted per `(doc_id, source)`: one entry per document, with `doc_id` `None` for the documents of 0.1.0.

**Searching only some documents.** `scope_filter(doc_ids, legacy_sources)` builds the filter passed to `query_points(query_filter=...)`:

```python
Filter(should=[
    FieldCondition(key="doc_id", match=MatchAny(any=doc_ids)),           # documents since 0.2.0
    Filter(must=[
        FieldCondition(key="source", match=MatchAny(any=legacy_sources)), # 0.1.0 documents, by name...
        IsEmptyCondition(is_empty=PayloadField(key="doc_id")),            # ...and only points without doc_id
    ]),
])
```

| Element | Meaning |
|---|---|
| `MatchAny(any=[...])` | The field equals any value in the list. |
| `IsEmptyCondition(is_empty=PayloadField(key="doc_id"))` | The field is missing, `null` or `[]`: points stored by 0.1.0. Without it, selecting the old `report.pdf` would also bring in a new document with the same name. |
| `query_filter=` in `query_points` | Qdrant searches only among the matching points, so `limit=top_k` returns the best chunks of the selected documents, not the best chunks overall filtered afterwards. |

With no documents given, `scope_filter` returns `None`: no filter.

### 3.10 Hybrid search: dense + BM25, fused with RRF

Since [ADR-0016](../adr/0016-hybrid-search-bm25-rrf.md) every point has two **named vectors**:

| Vector | Type | What it captures |
|---|---|---|
| `dense` | 3072 floats, cosine | Meaning: "notice period" matches "written notice of non-renewal" |
| `bm25` | sparse: `{indices, values}`, only the words present | Exact words and codes: "MSA-2024-0117", "E04", "HXP-20" |

A **sparse vector** lists only its non-zero entries: one index per word of the chunk (a 32-bit hash of the word) and its weight. `backend/sparse.py` computes it locally, with no API call: lowercase, English stop words removed, words stemmed ("invoiced" → "invoic"), and codes made of several parts also kept whole. The weight is the term-frequency part of BM25, and the collection is created with `modifier=IDF`, so Qdrant multiplies each query word by its inverse document frequency, computed on the stored points. Rare words weigh more, and the weights stay right as documents are added.

```python
client.create_collection(
    collection_name=name,
    vectors_config={"dense": VectorParams(size=3072, distance=Distance.COSINE)},
    sparse_vectors_config={"bm25": SparseVectorParams(modifier=Modifier.IDF)},
)
```

`upsert` adds the BM25 vector from `payload["text"]`, so callers pass the same arguments as before. `search` runs both searches in one request and fuses them with **Reciprocal Rank Fusion**: each point gets `1 / (k + rank)` from each list it appears in, and the sums are sorted. RRF uses only ranks, so the two very different scores (cosine and BM25) need no calibration.

```python
client.query_points(
    collection_name=name,
    prefetch=[
        Prefetch(query=question_vector, using="dense", limit=50, filter=scope),
        Prefetch(query=encode_query(question), using="bm25", limit=50, filter=scope),
    ],
    query=FusionQuery(fusion=Fusion.RRF),
    query_filter=scope,
    limit=top_k,
    with_payload=True,
)
```

`RAG_SEARCH_MODE` (`hybrid`, `dense`, `sparse`) or `search(..., mode=...)` selects the search. It falls back to dense when there's no question text, when the question has only stop words, or when the collection was created before hybrid search (with a warning in the log).

### 3.11 Aliases and re-indexing

An **alias** is a second name for a collection. Reads and writes through the alias go to the collection it points to, and the alias can be moved to another collection in one atomic call. The app always uses `docs`; after a re-index, `docs` is an alias of `docs_v2`, then `docs_v3`, and so on:

```bash
uv run python -m rag_application.backend.reindex --dry-run   # docs: collection, dense only (created before hybrid search), 120 points
uv run python -m rag_application.backend.reindex             # docs: alias of docs_v2, hybrid (dense + BM25), 120 points
```

The tool copies every point with its stored dense vector (no OpenAI call) and a BM25 vector recomputed from the text, checks the counts, then moves the alias. Details, backup and restore: [development.md § 6.5](../development.md#65-re-index-the-collection). Two behaviours to know when working with aliases by hand:

- `delete_collection("docs")` on an alias **does nothing** (and raises no error). Delete the collection it points to (`docs_v2`), which also removes the alias.
- A name can't be both: `create_collection("docs")` fails while `docs` is an alias.

---

## 4. How the pieces talk to each other

```
 Inngest function (uvicorn :8010)                         Docker container qdrantRagDb
                                                          Qdrant server (:6333)
 ingest:  chunks -> OpenAI embeddings
          QdrantStorage.upsert(ids, vectors, payloads) ----> collection "docs" (+ BM25 from each text)
                                                             written to ./qdrant_storage
 query:   question -> OpenAI embedding
          QdrantStorage.search(vector, top_k=5,              dense + BM25 searches,
                               query_text=question) ------>  fused with RRF: best 5 points
          <------- {contexts, sources, citations} ----------
          numbered citations -> gpt-4o-mini prompt -> answer + quotes + sources
```

Qdrant never calls OpenAI: it only stores and compares numbers. Turning text into vectors happens in `backend/data_loader.py` (see [architecture.md § 5](../architecture.md#5-components-code)).

---

## 5. Checking it locally

With the container running (see [docker.md § 4](docker.md#4-creating-the-container)), from the project root:

```bash
uv run python -c "
from rag_application.backend.vector_db import QdrantStorage
s = QdrantStorage(collection='docs_test')
s.upsert(['00000000-0000-0000-0000-000000000001'], [[0.1] * 3072], [{'source': 'test.pdf', 'page': 1, 'text': 'hello'}])
print(s.search([0.1] * 3072, top_k=1))
"
```

The test uses a separate collection, `docs_test`, so it doesn't mix with your real documents.

| Check | Expected result |
|---|---|
| Output of the command above | `{'contexts': ['hello'], 'sources': ['test.pdf'], 'citations': [{'doc_id': None, 'source': 'test.pdf', 'page': 1, 'text': 'hello'}]}` (`doc_id` is `None` because the test payload has none) |
| http://localhost:6333/dashboard → **Collections** | `docs_test` listed, with 1 point, vectors `dense` (3072, Cosine) and `bm25` (sparse) |
| `ls qdrant_storage/collections` | A `docs_test` folder (and `docs`, once a PDF is ingested) |

To remove the test data, delete the `docs_test` collection from the dashboard.

### Troubleshooting

See [troubleshooting.md § 4](../troubleshooting.md#4-qdrant). Two errors specific to this class:

| Symptom | Cause | Fix |
|---|---|---|
| `AttributeError: 'QdrantStorage' object has no attribute 'upsert'` (or `'search'`) | The methods are indented inside `__init__`. | Move `def upsert` and `def search` to 4 spaces, the same level as `def __init__` (§ 3.2). |
| `search` returns only one context even with `top_k=5` | `return` is indented inside the `for` loop. | Move `return` to the level of `for` (§ 3.6, step 4). |

---

## 6. How the rest of the app uses it

- **`rag/ingest_pdf`** calls `storage().upsert(...)` in each `embed-and-upsert-N` step (100 points per call, `active: false`), after `data_loader.py` has chunked and embedded the PDF, then `storage().activate(...)` once in its `activate` step: one `batch_update_points` request that sets `active: true` on the run's points and deletes the version they replace ([ADR-0017](../adr/0017-parallel-store-then-switch-ingestion.md)).
- **`rag/query_pdf_ai`** embeds the question and calls `QdrantStorage().search(vector, top_k, scope_filter(doc_ids, legacy_sources), query_text=question)` in its `embed-and-search` step (hybrid search, § 3.10); the citations go into the `gpt-4o-mini` prompt. With no documents selected in particular, the filter is `None` and the whole collection is searched.
- **`rag/list_documents`** calls `QdrantStorage().list_documents()` for the UI's library (§ 3.9).
- **Production:** deploy Qdrant (the same Docker image on a server, or Qdrant Cloud) and set `QDRANT_URL`. An API key isn't supported yet: it would be one more argument to `QdrantClient`.

---

## 7. References

- Qdrant documentation: https://qdrant.tech/documentation/
- Python client: https://python-client.qdrant.tech/
- Query API (`query_points`): https://qdrant.tech/documentation/concepts/search/
- Hybrid queries (prefetch, RRF): https://qdrant.tech/documentation/concepts/hybrid-queries/
- Sparse vectors and IDF: https://qdrant.tech/documentation/concepts/vectors/#sparse-vectors
- Collection aliases: https://qdrant.tech/documentation/concepts/collections/#collection-aliases
- Snapshots: https://qdrant.tech/documentation/concepts/snapshots/
