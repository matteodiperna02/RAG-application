"""Reranking (ADR-0020): a local cross-encoder reorders the passages found by search.

Search (dense + BM25, ADR-0016) compares the question with each passage through separate vectors. A
cross-encoder reads the question and the passage together, which ranks them better, but it is too slow to
run on the whole collection. So search returns `RERANK_CANDIDATES` passages, and the cross-encoder keeps the
best `top_k` of them, dropping those whose relevance is below `RERANK_THRESHOLD`.

The model runs on the CPU through fastembed (ONNX, no PyTorch) and is downloaded once into `MODELS_DIR`.
Download it ahead of time with:

    uv run python -m rag_application.backend.rerank
"""

import logging
import math
import sys
import time
from collections.abc import Callable
from functools import lru_cache

from rag_application.config import MODELS_DIR, RERANK_MODEL, RERANK_THRESHOLD

log = logging.getLogger("uvicorn")

# Licenses that forbid the commercial use of a model's weights (the project is offered as a service, ADR-0019)
NON_COMMERCIAL = ("cc-by-nc", "non-commercial", "noncommercial")

Scorer = Callable[[str, list[str]], list[float]]


def enabled(model: str | None = RERANK_MODEL) -> bool:
    """False when reranking is turned off (`RAG_RERANK_MODEL` empty or "none")."""
    return bool(model) and model.strip().lower() != "none"


def check_model(model: str) -> None:
    """Raise ValueError if fastembed doesn't know the model or its license forbids commercial use. No network."""
    from fastembed.rerank.cross_encoder import TextCrossEncoder  # heavy import: only when reranking is used

    known = {m["model"]: m for m in TextCrossEncoder.list_supported_models()}
    if model not in known:
        raise ValueError(f"unknown reranker model {model!r}; fastembed supports: {', '.join(sorted(known))}")
    license_ = (known[model].get("license") or "").lower()
    if any(word in license_ for word in NON_COMMERCIAL):
        raise ValueError(f"reranker model {model!r} has license {license_!r}, which doesn't allow commercial use")


@lru_cache(maxsize=2)
def cross_encoder(model: str = RERANK_MODEL):
    """The loaded model, once per process (the first call downloads it if it isn't in MODELS_DIR)."""
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    check_model(model)
    t0 = time.perf_counter()
    encoder = TextCrossEncoder(model, cache_dir=str(MODELS_DIR))
    log.info("reranker %s loaded in %.1f s", model, time.perf_counter() - t0)
    return encoder


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1 / (1 + math.exp(-x))
    e = math.exp(x)
    return e / (1 + e)


def scores(question: str, texts: list[str], model: str = RERANK_MODEL) -> list[float]:
    """Relevance of each text to the question, from 0 to 1 (the sigmoid of the cross-encoder's logit)."""
    if not texts:
        return []
    return [_sigmoid(s) for s in cross_encoder(model).rerank(question, texts, batch_size=8)]


def rerank(
    question: str,
    citations: list[dict],
    top_k: int,
    threshold: float = RERANK_THRESHOLD,
    scorer: Scorer | None = None,
) -> list[dict]:
    """The `top_k` citations most relevant to the question, best first, each with its `rerank_score`.

    Citations scoring below `threshold` are dropped, even if fewer than `top_k` remain (0 = keep all).
    Ties keep the search order. `scorer` replaces the model, in tests.
    """
    if not citations:
        return []
    relevance = (scorer or scores)(question, [c["text"] for c in citations])
    order = sorted(range(len(citations)), key=lambda i: -relevance[i])  # stable: ties keep the search order
    kept = []
    for i in order:
        if len(kept) == top_k:
            break
        if threshold > 0 and relevance[i] < threshold:
            break  # sorted: every later one is lower
        kept.append({**citations[i], "rerank_score": round(float(relevance[i]), 4)})
    return kept


def main(argv: list[str] | None = None) -> int:
    """Download (if needed) and load the configured model, so the first question doesn't wait for it."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if not enabled():
        print("Reranking is off (RAG_RERANK_MODEL is empty or 'none'): nothing to download.")
        return 0
    try:
        cross_encoder(RERANK_MODEL)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"Reranker {RERANK_MODEL} ready in {MODELS_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
