"""Deterministic Qdrant point IDs (ADR-0004)."""

import uuid

from rag_application.backend.vector_db import point_id

# Computed with the inline formula used before point_id() existed. If this test fails, every
# document already in Qdrant would be duplicated on its next ingestion.
GRAPH_THEORY_CHUNK_0 = "db6d6d6d-ee97-50f2-a2e2-902ff4c34528"


def test_point_id_known_value():
    assert point_id("GraphTheory.pdf", 0) == GRAPH_THEORY_CHUNK_0


def test_point_id_is_deterministic():
    assert point_id("a.pdf", 7) == point_id("a.pdf", 7)


def test_point_id_differs_by_source_and_index():
    ids = {point_id("a.pdf", 0), point_id("a.pdf", 1), point_id("b.pdf", 0)}
    assert len(ids) == 3


def test_point_id_is_valid_uuid5():
    assert uuid.UUID(point_id("a.pdf", 0)).version == 5
