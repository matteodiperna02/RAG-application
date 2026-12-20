"""Settings shared by the backend and the UI.

Values marked "env" can be overridden with an environment variable or a line in `.env`.
Every setting is described in docs/configuration.md.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# --- Inngest -------------------------------------------------------------------
INNGEST_APP_ID = "rag_app"
INNGEST_DEV_URL = os.getenv("INNGEST_DEV_URL", "http://127.0.0.1:8288")  # env

# --- OpenAI (OPENAI_API_KEY is read from the environment) ---------------------
EMBED_MODEL = "text-embedding-3-large"
EMBED_DIM = 3072  # must match EMBED_MODEL and the Qdrant collection
LLM_MODEL = "gpt-4o-mini"
LLM_MAX_TOKENS = 1024
LLM_TEMPERATURE = 0.2
# Chunks per embeddings request and per Qdrant upsert. OpenAI accepts at most 2048 inputs and
# 300k tokens per request; 100 chunks of <=1000 tokens stay well below both, and 100 vectors
# of 3072 floats stay well below Qdrant's 32 MB request limit.
EMBED_BATCH_SIZE = 100

# --- Chunking -------------------------------------------------------------------
CHUNK_SIZE = 1000  # tokens per chunk
CHUNK_OVERLAP = 200  # tokens shared by consecutive chunks

# --- Ingestion (ADR-0017) -----------------------------------------------------------
# Parsed chunks, written once per document by `load-and-chunk` and read by every batch step
CHUNKS_DIR = Path(os.getenv("RAG_CHUNKS_DIR", "chunks")).resolve()  # env; relative to the working directory
INGEST_PARALLEL_STEPS = 4  # batch steps running at the same time, across all ingestions
INGEST_THROTTLE_PER_MINUTE = 20  # ingestions started per minute at most; the others wait (KI-8)
QUERY_CONCURRENCY = 10  # questions answered at the same time at most; the others are queued (KI-8)
STALE_INGEST_HOURS = 24  # an ingestion never activated is removed after this long by the daily clean-up
CLEANUP_CRON = "0 3 * * *"  # when the clean-up runs (UTC)

# --- Qdrant ---------------------------------------------------------------------
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")  # env
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "docs")  # env

# --- Retrieval ------------------------------------------------------------------
DEFAULT_TOP_K = 5
# hybrid: dense (OpenAI) + sparse (BM25) results fused with RRF; dense or sparse: one of them only (ADR-0016).
# Collections created before hybrid search have no sparse vectors: they are searched dense until re-indexed.
SEARCH_MODE = os.getenv("RAG_SEARCH_MODE", "hybrid")  # env
SEARCH_MODES = ("hybrid", "dense", "sparse")
if SEARCH_MODE not in SEARCH_MODES:
    raise ValueError(f"RAG_SEARCH_MODE must be one of {SEARCH_MODES}, not {SEARCH_MODE!r}")
HYBRID_PREFETCH = 50  # candidates taken from each of dense and sparse search before fusion
# Passages whose embedding has a cosine similarity with the question below this are dropped, even if fewer
# than top_k remain (ADR-0018). Calibrated on the golden set: every relevant passage scores >= 0.23 there,
# and 0.20 drops 60 % of the others. 0 disables it.
SCORE_THRESHOLD = float(os.getenv("RAG_SCORE_THRESHOLD", "0.2"))  # env
# A passage whose words overlap this much (Jaccard) with a better-ranked one is a duplicate and is skipped
DEDUP_JACCARD = 0.8
# Dense vectors are kept in RAM as int8 (4x less) with the float32 originals on disk; the best
# QUANTIZATION_OVERSAMPLING x limit candidates are rescored with the originals (ADR-0018)
QUANTIZATION_OVERSAMPLING = 2.0
DENSE_VECTOR = "dense"  # names of the vectors in the Qdrant collection
SPARSE_VECTOR = "bm25"
# BM25 (backend/sparse.py). Changing any of these needs a re-index: python -m rag_application.backend.reindex
BM25_K1 = 1.2  # term-frequency saturation
BM25_B = 0.75  # document-length normalization
BM25_AVG_LEN = 256  # assumed average chunk length, in tokens after stop-word removal
BM25_LANGUAGE = "english"  # stemmer and stop words

# --- Reranking (ADR-0020, backend/rerank.py) -------------------------------------
# A local cross-encoder (fastembed, ONNX on the CPU) reorders the RERANK_CANDIDATES passages found by search
# and keeps the best top_k. Empty or "none" turns reranking off: search alone picks the top_k.
RERANK_MODEL = os.getenv("RAG_RERANK_MODEL", "BAAI/bge-reranker-v2-m3-int8")  # env
RERANK_CANDIDATES = int(os.getenv("RAG_RERANK_CANDIDATES", "10"))  # env; passages scored per question (10 beat 20 on the golden set, ADR-0020)
# Passages whose relevance (0-1) is below this are dropped, even if fewer than top_k remain. 0 = off.
RERANK_THRESHOLD = float(os.getenv("RAG_RERANK_THRESHOLD", "0"))  # env
MODELS_DIR = Path(os.getenv("RAG_MODELS_DIR", "models")).resolve()  # env; downloaded models, relative to the working directory

# --- Evaluation (docs/development.md § 7) -------------------------------------------
EVAL_COLLECTION = os.getenv("RAG_EVAL_COLLECTION", "eval_corpus")  # env; recreated on every eval run
EVAL_JUDGE_MODEL = os.getenv("RAG_EVAL_JUDGE_MODEL", "gpt-4o")  # env; grades answers, never answers
EVAL_TOP_K = DEFAULT_TOP_K  # passages per question in an eval run, unless --top-k is given

# --- UI -------------------------------------------------------------------------
# The app is AGPL-3.0 (ADR-0019): users reaching it over a network must be offered its source (AGPL § 13).
# Point this at the repository, or the exact tag, of the version that is running.
SOURCE_URL = os.getenv("RAG_SOURCE_URL", "https://github.com/matteodiperna02/RAG-application")  # env
UPLOADS_DIR = Path(os.getenv("RAG_UPLOADS_DIR", "uploads")).resolve()  # env; relative to the working directory
