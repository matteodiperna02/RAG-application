"""The document library helpers (ui/library.py, ADR-0013)."""

from rag_application.ui.library import doc_key, doc_label, scope

A, B = "a" * 64, "b" * 64
DOCS = [
    {"doc_id": None, "source": "Fact-Sheet.pdf", "chunks": 30},
    {"doc_id": A, "source": "GraphTheory.pdf", "chunks": 5},
    {"doc_id": A.replace("a", "c"), "source": "report.pdf", "chunks": 2},
    {"doc_id": B, "source": "report.pdf", "chunks": 4},
]


def test_doc_key():
    assert doc_key(DOCS[0]) == "name:Fact-Sheet.pdf"
    assert doc_key(DOCS[1]) == A


def test_doc_label():
    assert [doc_label(d, DOCS) for d in DOCS] == [
        "Fact-Sheet.pdf · 0.1.0",
        "GraphTheory.pdf",
        "report.pdf · cccccc",
        "report.pdf · bbbbbb",
    ]


def test_scope_all_selected_means_no_filter():
    assert scope(DOCS, {doc_key(d) for d in DOCS}) == {}


def test_scope_subset():
    assert scope(DOCS, {A, B}) == {"doc_ids": [A, B], "legacy_sources": []}


def test_scope_legacy_document():
    assert scope(DOCS, {"name:Fact-Sheet.pdf"}) == {"doc_ids": [], "legacy_sources": ["Fact-Sheet.pdf"]}


def test_scope_ignores_keys_of_documents_no_longer_stored():
    assert scope(DOCS, {A, "gone"}) == {"doc_ids": [A], "legacy_sources": []}


def test_scope_empty_library():
    assert scope([], set()) == {}
