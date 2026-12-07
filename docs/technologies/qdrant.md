# Qdrant: what it is and how this project uses it

This document explains what a vector database is, what Qdrant does, and how the code in [src/rag_application/vector_db.py](../../src/rag_application/vector_db.py) uses it to store and search PDF chunks. To run the Qdrant server locally, see [docker.md](docker.md). For the overall application design, see [architecture.md](../architecture.md).

---

## 1. What Qdrant is

Qdrant is a **vector database**: it stores lists of numbers (vectors) and quickly finds the ones most similar to a given vector.

In a RAG app, each chunk of a PDF is turned into a vector by an embedding model. Texts with similar meaning get vectors that are close to each other. When the user asks a question, the question is turned into a vector too, and Qdrant returns the chunks whose vectors are closest to it: these are the passages most likely to contain the answer.

| Feature | What it means |
|---|---|
| **Similarity search** | Given a vector, returns the `k` closest stored vectors in milliseconds, even with millions of them. |
| **Payloads** | Each vector carries a JSON object with the human-readable data, here the chunk text and the PDF it came from. |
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
| **Collection** | `docs`: holds every chunk of every ingested PDF. |
| **Point** | One stored item: an **ID**, a **vector** and a **payload**. One point = one PDF chunk. |
| **Vector** | The embedding of a chunk: 3072 floats from OpenAI `text-embedding-3-large`. |
| **Dimension (`size`)** | How many numbers each vector has. Fixed when the collection is created and must match the embedding model: `3072`. |
| **Payload** | `{"source": "report.pdf", "text": "...chunk text..."}`: what we get back and send to the LLM. |
| **Distance** | The formula that measures how close two vectors are. Here `COSINE`: compares the direction of the vectors, the usual choice for text embeddings. |
| **Top-k** | How many results a search returns (`top_k=5` by default). More results give the LLM more context but take more tokens. |

---

## 3. The code, line by line

The class lives in [src/rag_application/vector_db.py](../../src/rag_application/vector_db.py). The video writes it from 28:12 to 36:43. This is the complete file, updated for the installed `qdrant-client` 1.20:

```python
from qdrant_client import QdrantClient
from qdrant_client.models import VectorParams, Distance, PointStruct


class QdrantStorage:
    def __init__(self, url="http://localhost:6333", collection="docs", dim=3072):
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

        for r in results:
            payload = getattr(r, "payload", None) or {}
            text = payload.get("text", "")
            source = payload.get("source", "")
            if text:
                contexts.append(text)
                sources.add(source)

        return {"contexts": contexts, "sources": list(sources)}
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

The class wraps the Qdrant client behind three methods, so the rest of the app never deals with Qdrant's API directly. The Inngest functions in `main.py` will just do `QdrantStorage().upsert(...)` or `QdrantStorage().search(...)`.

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

| Argument | Purpose |
|---|---|
| `url="http://localhost:6333"` | Where the server is: the port published by the Docker container `qdrantRagDb`. In production, the URL of a deployed Qdrant or of Qdrant Cloud. |
| `collection="docs"` | The name of the collection every PDF chunk goes into. |
| `dim=3072` | The vector size. It must equal the output size of the embedding model, `text-embedding-3-large` (3072 numbers). With another model this changes, e.g. 1536 for `text-embedding-3-small`. |

| Line | Purpose |
|---|---|
| `self.client = QdrantClient(url=url, timeout=30)` | Creates the client and stores it on the object, so `upsert` and `search` can use it. `timeout=30` means each request waits up to 30 seconds for the server before raising an error. |
| `self.collection = collection` | Stores the collection name, so the other methods know where to read and write. |

If the container is not running, nothing fails on these two lines: the first request to the server (`collection_exists`, just below) is where the connection error appears.

### 3.4 The constructor: creating the collection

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
| `ids` | `["3f2a9c1e-...", "8b71d0aa-..."]` | One unique ID per chunk. Qdrant accepts only unsigned integers or UUIDs. The app will use `uuid5(f"{source}:{i}")`, which always gives the same ID for the same chunk of the same PDF. |
| `vectors` | `[[0.012, -0.031, ...], ...]` | One 3072-number embedding per chunk, from OpenAI. |
| `payloads` | `[{"source": "report.pdf", "text": "..."}, ...]` | The human-readable data for each chunk, returned later by `search`. |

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
            payload={"source": "report.pdf", "text": "Revenue grew 12% in 2024..."},
            vector=None)
```

`score` is the cosine similarity: closer to 1 means more similar.

**Step 2: prepare the outputs.**

```python
contexts = []
sources = set()
```

`contexts` is a list because order matters (most relevant first). `sources` is a set so each PDF is listed once, even if several of its chunks match.

**Step 3: read each result.**

```python
for r in results:
    payload = getattr(r, "payload", None) or {}
    text = payload.get("text", "")
    source = payload.get("source", "")
    if text:
        contexts.append(text)
        sources.add(source)
```

| Line | Purpose |
|---|---|
| `getattr(r, "payload", None) or {}` | Reads `r.payload`; if it is missing or `None`, uses an empty dict instead, so the next lines never crash. |
| `payload.get("text", "")` | The chunk text, or an empty string if the payload has no `text`. |
| `payload.get("source", "")` | The PDF the chunk came from. |
| `if text:` | Skips results with no text: they would give the LLM nothing. |
| `contexts.append(text)` / `sources.add(source)` | Collects the text and the source. |

**Step 4: return.**

```python
return {"contexts": contexts, "sources": list(sources)}
```

This line is at the level of `for`, **after** the loop. If it is indented inside the loop, the function returns after the first result and `top_k` is ignored. `list(sources)` turns the set back into a list, because the result is sent through Inngest as JSON and JSON has no sets.

Example result:

```python
{"contexts": ["Revenue grew 12% in 2024...", "The main driver was..."],
 "sources": ["report.pdf"]}
```

The contexts go into the `gpt-4o-mini` prompt; the sources are shown to the user under the answer. Because `sources` is a set, you lose which context came from which PDF. The video accepts this; if you need the link, keep `sources` as a list filled in the same order as `contexts`.

### 3.7 Difference from the video

The video calls `self.client.search(collection_name=..., query_vector=..., with_payload=True, limit=top_k)`. That method was removed from `qdrant-client`, and version 1.20 (installed in this project) no longer has it.

| Video | This project |
|---|---|
| `results = self.client.search(...)` | `results = self.client.query_points(...).points` |
| `query_vector=query_vector` | `query=query_vector` |

Everything else, including the shape of each result (`r.payload`), is the same.

---

## 4. How the pieces talk to each other

```
 Inngest function (uvicorn :8000)                         Docker container qdrantRagDb
                                                          Qdrant server (:6333)
 ingest:  chunks -> OpenAI embeddings
          QdrantStorage.upsert(ids, vectors, payloads) ----> collection "docs"
                                                             written to ./qdrant_storage
 query:   question -> OpenAI embedding
          QdrantStorage.search(vector, top_k=5) ----------->  nearest 5 points
          <------------- {contexts, sources} ---------------
          contexts -> gpt-4o-mini prompt -> answer + sources
```

Qdrant never calls OpenAI: it only stores and compares numbers. Turning text into vectors happens in `data_loader.py` (see [architecture.md § 3](../architecture.md#3-components-planned-modules)).

---

## 5. Checking it locally

With the container running (see [docker.md § 4](docker.md#4-creating-the-container)), from the project root:

```bash
uv run python -c "
from rag_application.vector_db import QdrantStorage
s = QdrantStorage()
s.upsert(['00000000-0000-0000-0000-000000000001'], [[0.1] * 3072], [{'source': 'test.pdf', 'text': 'hello'}])
print(s.search([0.1] * 3072, top_k=1))
"
```

| Check | Expected result |
|---|---|
| Output of the command above | `{'contexts': ['hello'], 'sources': ['test.pdf']}` |
| http://localhost:6333/dashboard → **Collections** | `docs` listed, with 1 point, vector size 3072, distance Cosine |
| `ls qdrant_storage/collections` | A `docs` folder |

To remove the test data, delete the `docs` collection from the dashboard; the constructor recreates it empty on the next run.

### Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `ResponseHandlingException` / connection refused | The Qdrant container is not running. | Start `qdrantRagDb` in Docker Desktop or with `docker start qdrantRagDb`. |
| `AttributeError: 'QdrantClient' object has no attribute 'search'` | Code copied from the video. | Use `query_points(..., query=vector).points`, as in § 3.6. |
| `AttributeError: 'QdrantStorage' object has no attribute 'upsert'` (or `'search'`) | The methods are indented inside `__init__`. | Move `def upsert` and `def search` to 4 spaces, the same level as `def __init__` (§ 3.2). |
| `search` returns only one context even with `top_k=5` | `return` is indented inside the `for` loop. | Move `return` to the level of `for` (§ 3.6, step 4). |
| `Wrong input: Vector dimension error: expected dim: 3072, got 1536` | The embedding model doesn't match the collection size (e.g. `text-embedding-3-small` gives 1536). | Use `text-embedding-3-large`, or delete the collection and create it with the right `dim`. |
| `Unable to parse UUID` / invalid point ID | IDs must be unsigned integers or UUIDs, not arbitrary strings. | Generate IDs with `uuid.uuid5(...)` and pass `str(...)`. |
| Search returns `contexts: []` | Nothing ingested yet, or payloads lack a `text` key. | Ingest a PDF first; check the payloads in the dashboard. |

---

## 6. What comes next in this project

- **`vector_db.py`** with the `QdrantStorage` class above.
- **`rag/ingest_pdf`** calls `QdrantStorage().upsert(...)` in its *embed and upsert* step, after `data_loader.py` has chunked and embedded the PDF.
- **`rag/query_pdf_ai`** embeds the question and calls `QdrantStorage().search(vector, top_k)`; the contexts go into the `gpt-4o-mini` prompt.
- **Production**: deploy Qdrant (same Docker image on a server, or Qdrant Cloud) and read the URL (and API key, if any) from `.env` instead of the hard-coded `localhost:6333`.

---

## 7. References

- Qdrant documentation: https://qdrant.tech/documentation/
- Python client: https://python-client.qdrant.tech/
- Query API (`query_points`): https://qdrant.tech/documentation/concepts/search/
- Reference video transcript, 25:06 to 36:43: [transcription.md](../transcription.md)
