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

# --- Qdrant ---------------------------------------------------------------------
QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")  # env
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "docs")  # env

# --- Retrieval ------------------------------------------------------------------
DEFAULT_TOP_K = 5

# --- Evaluation (docs/development.md § 7) -------------------------------------------
EVAL_COLLECTION = os.getenv("RAG_EVAL_COLLECTION", "eval_corpus")  # env; recreated on every eval run
EVAL_JUDGE_MODEL = os.getenv("RAG_EVAL_JUDGE_MODEL", "gpt-4o")  # env; grades answers, never answers
EVAL_TOP_K = DEFAULT_TOP_K  # passages per question in an eval run, unless --top-k is given

# --- UI -------------------------------------------------------------------------
UPLOADS_DIR = Path(os.getenv("RAG_UPLOADS_DIR", "uploads")).resolve()  # env; relative to the working directory
