# Configuration

All settings live in [src/rag_application/config.py](../src/rag_application/config.py). Some can be overridden with environment variables; the rest are constants you change in that file.

`config.py` calls `load_dotenv()`, so every variable can also be set in the `.env` file at the project root. `.env` is git-ignored: never commit it.

---

## 1. Environment variables

| Variable | Required | Default | Used by | Description |
|---|---|---|---|---|
| `OPENAI_API_KEY` | **yes** | — | backend | OpenAI key for embeddings (read by the `openai` SDK) and for the chat model (passed to the Inngest OpenAI adapter). |
| `QDRANT_URL` | no | `http://localhost:6333` | backend | Qdrant server URL. |
| `QDRANT_COLLECTION` | no | `docs` | backend | Collection (or alias) holding the chunks. |
| `RAG_SEARCH_MODE` | no | `hybrid` | backend, evaluation | `hybrid` (dense + BM25, fused with RRF), `dense` or `sparse` ([ADR-0016](adr/0016-hybrid-search-bm25-rrf.md)). Any other value stops the app at start. |
| `INNGEST_DEV_URL` | no | `http://127.0.0.1:8288` | UI | Inngest dev server, for the health check and for polling run results. |
| `RAG_UPLOADS_DIR` | no | `uploads` | UI | Folder where uploaded PDFs are saved, each as `<doc_id>/<file name>` (`doc_id` = SHA-256 of the file). Relative paths are resolved from the folder Streamlit is started in. |
| `QDRANT_TEST_URL` | no | `http://localhost:6333` | tests | Qdrant used by the integration tests (on temporary `test_*` collections). |
| `RUN_OPENAI_TESTS` | no | unset | tests | `1` runs the paid tests marked `openai`, with the real `OPENAI_API_KEY`. |
| `RUN_EVAL` | no | unset | tests | `1` runs the paid evaluation suite (marker `eval`) ([development.md § 7](development.md#7-evaluation)). |
| `RAG_EVAL_COLLECTION` | no | `eval_corpus` | evaluation | Qdrant collection for the evaluation corpus. **Deleted and recreated** on every run: never point it at real data. |
| `RAG_EVAL_JUDGE_MODEL` | no | `gpt-4o` | evaluation | Model that grades answers. Changing it makes reports incomparable with the baseline. |

Minimal `.env`:

```dotenv
OPENAI_API_KEY=sk-...
```

The Inngest SDK reads its own variables too (for example `INNGEST_EVENT_KEY`, `INNGEST_SIGNING_KEY` and `INNGEST_DEV`). None is needed in dev mode.

---

## 2. Constants in `config.py`

| Constant | Value | Notes |
|---|---|---|
| `INNGEST_APP_ID` | `"rag_app"` | Shared by the backend and the UI client. |
| `EMBED_MODEL` | `"text-embedding-3-large"` | Changing it requires re-ingesting every document. |
| `EMBED_DIM` | `3072` | Must match `EMBED_MODEL` and the existing collection (a re-index keeps the size of the stored vectors). A different size needs a new collection (delete `docs`, or set `QDRANT_COLLECTION`). |
| `LLM_MODEL` | `"gpt-4o-mini"` | Must support structured outputs (`json_schema`). |
| `LLM_MAX_TOKENS` | `1024` | Maximum length of the answer JSON. |
| `LLM_TEMPERATURE` | `0.2` | Low, so answers stay close to the passages. |
| `CHUNK_SIZE` | `1000` | **Tokens** per chunk (`SentenceSplitter`), not characters. |
| `CHUNK_OVERLAP` | `200` | Tokens shared by consecutive chunks. Takes effect for documents ingested afterwards. |
| `EMBED_BATCH_SIZE` | `100` | Chunks per OpenAI embeddings request, per Qdrant upsert and per `embed-and-upsert-N` step. Limits: OpenAI 2048 inputs and 300k tokens per request; Qdrant 32 MB per request (about 100 vectors of 3072 floats take a few MB). Lower it if you hit rate limits. |
| `DEFAULT_TOP_K` | `5` | Default passages per question, for the event and the UI slider. |
| `HYBRID_PREFETCH` | `50` | Candidates taken from dense and from BM25 search before fusion (at least `top_k`). |
| `DENSE_VECTOR`, `SPARSE_VECTOR` | `"dense"`, `"bm25"` | Names of the vectors in the collection. Changing them needs a re-index. |
| `BM25_K1`, `BM25_B`, `BM25_AVG_LEN` | `1.2`, `0.75`, `256` | BM25 term-frequency saturation, length normalization, assumed average chunk length (tokens after stop-word removal). Changing them needs a re-index ([development.md § 6.5](development.md#65-re-index-the-collection)). |
| `BM25_LANGUAGE` | `"english"` | Snowball stemmer. Stop words are English whatever the setting (KI-14). Needs a re-index. |
| `EVAL_TOP_K` | `DEFAULT_TOP_K` | Passages per question in an evaluation run, unless `--top-k` is given. |

---

## 3. Other settings

| Setting | Where | Value | Notes |
|---|---|---|---|
| Qdrant client timeout | `backend/vector_db.py` | 30 s | |
| System prompt and instructions | `backend/answer.py` (`SYSTEM_PROMPT`, `build_user_prompt`) | — | "You answer questions using only the provided context." plus evidence rules. |
| Answer JSON schema | `backend/answer.py` (`ANSWER_FORMAT`) | — | See [interfaces.md § 3.4](interfaces.md#34-llm-response-schema-answer_format). |
| Ingest / query timeout | `ui/rag_client.py` | 1800 s / 120 s | How long the UI waits for a run. The run itself continues after the UI stops waiting. |
| Poll interval | `ui/rag_client.py` | 0.2 s | `POLL_S` |
| Top-k slider range | `ui/app.py` | 1–20 | |
| Evidence matching | `ui/evidence.py` | `MIN_RUN=4`, `MIN_COVERAGE=0.3` | Minimum run of consecutive matching words; minimum share of a quote's words found on a page. |
| Evidence rendering | `ui/evidence.py` | `PAGE_SCALE=1.5`, `MARGIN=30` | Default render scale; points of context around a crop. |
| Preview drawer | `ui/app.py` | `PREVIEW_WIDTH=800`, zoom 100–275 % (step 25, default 125), `HIDPI=2`, `CHROME_EVIDENCE=340`, `CHROME_DOCUMENT=230` | Initial drawer width; zoom range; render density; height reserved around the image so the drawer fits the viewport. |
| Upload size limit | `.streamlit/config.toml` | 50 MB per file | `[server] maxUploadSize` |
| Usage statistics | `.streamlit/config.toml` | off | `[browser] gatherUsageStats = false` |
| Themes | `.streamlit/config.toml` | light and dark, indigo accent; the user picks Light, Dark or System in the ⋮ menu (default: System) | `[theme]`, `[theme.light]`, `[theme.dark]` and their `.sidebar` sections |
| Sidebar width | `ui/app.py` | 340 px, collapsible, not resizable | `SIDEBAR_WIDTH` |

---

## 4. Ports

| Port | Service | Change it with |
|---|---|---|
| 8010 | FastAPI / uvicorn | `uvicorn ... --port N`, and the `-u` URL of the Inngest dev server |
| 8288 | Inngest dev server | `inngest-cli dev --port N`, plus `INNGEST_DEV_URL` (UI polling) and `INNGEST_BASE_URL` (read by the Inngest SDK to send events) |
| 8501 | Streamlit | `streamlit run ... --server.port N` |
| 6333 | Qdrant | `docker run -p N:6333 ...`, and `QDRANT_URL` |
