"""Retrieval metrics and simple statistics. Pure functions, no I/O.

Relevance is judged by page: a retrieved passage is relevant if it comes from a page the golden set
lists for the question. Pages survive changes to chunk size or point IDs, so runs stay comparable
across chunking changes. A relevant page counts once, at the rank where it first appears: several
passages from the same page don't inflate the score.
"""

import math
import statistics
from collections.abc import Iterable

Page = tuple[str, int | None]  # (source, page)


def first_hit_ranks(retrieved: list[Page], expected: set[Page]) -> list[int]:
    """1-based ranks at which each expected page first appears in the results."""
    ranks, seen = [], set()
    for rank, page in enumerate(retrieved, start=1):
        if page in expected and page not in seen:
            seen.add(page)
            ranks.append(rank)
    return ranks


def recall_at_k(retrieved: list[Page], expected: set[Page], k: int) -> float:
    """Share of the expected pages found in the first k results."""
    if not expected:
        raise ValueError("recall is undefined without expected pages")
    return sum(1 for r in first_hit_ranks(retrieved, expected) if r <= k) / len(expected)


def reciprocal_rank(retrieved: list[Page], expected: set[Page]) -> float:
    """1 / rank of the first relevant result; 0 when none is relevant."""
    ranks = first_hit_ranks(retrieved, expected)
    return 1 / ranks[0] if ranks else 0.0


def ndcg_at_k(retrieved: list[Page], expected: set[Page], k: int) -> float:
    """Normalized discounted cumulative gain with binary relevance."""
    if not expected:
        raise ValueError("nDCG is undefined without expected pages")
    dcg = sum(1 / math.log2(r + 1) for r in first_hit_ranks(retrieved, expected) if r <= k)
    ideal = sum(1 / math.log2(r + 1) for r in range(1, min(len(expected), k) + 1))
    return dcg / ideal


def mean(values: Iterable[float | None]) -> float | None:
    """Mean of the values that aren't None; None when there are none."""
    present = [v for v in values if v is not None]
    return statistics.fmean(present) if present else None


def percentile(values: Iterable[float], p: float) -> float | None:
    """The p-th percentile (0-100), linearly interpolated; None for no values."""
    data = sorted(values)
    if not data:
        return None
    if len(data) == 1:
        return data[0]
    pos = (len(data) - 1) * p / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return data[lo] + (data[hi] - data[lo]) * (pos - lo)


def unit_score(score: int | None) -> float | None:
    """A 1-5 judge score on a 0-1 scale (1 -> 0.0, 5 -> 1.0)."""
    return None if score is None else (score - 1) / 4
