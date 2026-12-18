"""Pure helpers of the passage filters in QdrantStorage.search (ADR-0018)."""

import pytest

from rag_application.backend.vector_db import _words, cosine, is_duplicate


def test_cosine():
    assert cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert cosine([1, 0], [0, 1]) == pytest.approx(0.0)
    assert cosine([1, 1], [2, 2]) == pytest.approx(1.0)
    assert cosine([0, 0], [1, 0]) == 0.0


def test_same_text_is_a_duplicate_whatever_the_case_and_spacing():
    kept = [_words("The notice period is ninety days.")]
    assert is_duplicate(_words("the  NOTICE period is ninety days"), kept)


def test_overlapping_neighbours_are_not_duplicates():
    """Consecutive chunks share CHUNK_OVERLAP tokens out of CHUNK_SIZE: far below the threshold."""
    a = _words(" ".join(f"w{i}" for i in range(100)))
    b = _words(" ".join(f"w{i}" for i in range(80, 180)))
    assert not is_duplicate(b, [a])


def test_empty_text_is_never_a_duplicate():
    assert not is_duplicate(set(), [set()])
    assert not is_duplicate(_words("a b"), [])
