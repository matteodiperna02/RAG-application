"""Retrieval metrics and statistics (rag_application/evaluation/metrics.py)."""

import math

import pytest

from rag_application.evaluation import metrics

A1, A2, B1, B2 = ("a.pdf", 1), ("a.pdf", 2), ("b.pdf", 1), ("b.pdf", 2)


def test_first_hit_ranks_count_each_page_once():
    assert metrics.first_hit_ranks([B1, A1, A1, B2, A2], {A1, A2}) == [2, 5]


def test_recall_at_k():
    retrieved = [B1, A1, B2, A2]
    assert metrics.recall_at_k(retrieved, {A1, A2}, k=4) == 1.0
    assert metrics.recall_at_k(retrieved, {A1, A2}, k=2) == 0.5
    assert metrics.recall_at_k(retrieved, {("c.pdf", 1)}, k=4) == 0.0


def test_recall_ignores_duplicate_passages_of_the_same_page():
    assert metrics.recall_at_k([A1, A1, A1], {A1, A2}, k=3) == 0.5


def test_recall_needs_expected_pages():
    with pytest.raises(ValueError):
        metrics.recall_at_k([A1], set(), k=1)


def test_reciprocal_rank():
    assert metrics.reciprocal_rank([A1, B1], {A1}) == 1.0
    assert metrics.reciprocal_rank([B1, B2, A1], {A1}) == pytest.approx(1 / 3)
    assert metrics.reciprocal_rank([B1], {A1}) == 0.0


def test_ndcg():
    assert metrics.ndcg_at_k([A1, A2, B1], {A1, A2}, k=3) == pytest.approx(1.0)
    # one relevant page at rank 2 of a single expected page: 1/log2(3)
    assert metrics.ndcg_at_k([B1, A1], {A1}, k=5) == pytest.approx(1 / math.log2(3))
    # relevant page beyond k doesn't count
    assert metrics.ndcg_at_k([B1, B2, A1], {A1}, k=2) == 0.0
    # duplicates of a relevant page add nothing
    assert metrics.ndcg_at_k([A1, A1], {A1, A2}, k=2) == pytest.approx(1 / (1 + 1 / math.log2(3)))


def test_mean_skips_none():
    assert metrics.mean([1.0, None, 0.0]) == 0.5
    assert metrics.mean([None]) is None
    assert metrics.mean([]) is None


def test_percentile():
    assert metrics.percentile([], 50) is None
    assert metrics.percentile([3.0], 95) == 3.0
    assert metrics.percentile([1, 2, 3, 4], 50) == 2.5
    assert metrics.percentile([4, 1, 3, 2], 100) == 4
    assert metrics.percentile([1, 2, 3, 4, 5], 95) == pytest.approx(4.8)


def test_unit_score():
    assert [metrics.unit_score(s) for s in (1, 3, 5, None)] == [0.0, 0.5, 1.0, None]
