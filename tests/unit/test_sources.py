"""Which file a source maps to, and what to highlight in it (ui/sources.py)."""

from rag_application.ui.sources import evidence_snippets, find_source_file, group_citations, quoted_groups


def test_evidence_snippets_prefers_quotes():
    citations = [
        {"source": "a.pdf", "page": 1, "text": "Passage one.", "quotes": ["Quote A.", "Quote B."]},
        {"source": "a.pdf", "page": 2, "text": "Passage two.", "quotes": []},
    ]
    assert evidence_snippets(citations) == (((1, "Quote A."), (1, "Quote B.")), True)


def test_evidence_snippets_falls_back_to_passages():
    citations = [
        {"source": "a.pdf", "page": 1, "text": "Passage one.", "quotes": []},
        {"source": "a.pdf", "text": "Passage two."},  # no page, no quotes key
    ]
    assert evidence_snippets(citations) == (((1, "Passage one."), (None, "Passage two.")), False)


def test_evidence_snippets_quotes_none():
    assert evidence_snippets([{"page": 3, "text": "T.", "quotes": None}]) == (((3, "T."),), False)


def test_evidence_snippets_empty():
    assert evidence_snippets([]) == ((), False)


def test_find_source_file_absolute_path(tmp_path, uploads_dir):
    pdf = tmp_path / "elsewhere.pdf"
    pdf.write_bytes(b"%PDF")
    assert find_source_file(str(pdf), uploads_dir=uploads_dir) == pdf


def test_find_source_file_in_uploads(uploads_dir):
    pdf = uploads_dir / "doc.pdf"
    pdf.write_bytes(b"%PDF")
    assert find_source_file("doc.pdf", uploads_dir=uploads_dir) == pdf


def test_find_source_file_missing(uploads_dir):
    assert find_source_file("missing.pdf", uploads_dir=uploads_dir) is None


def test_find_source_file_missing_absolute_falls_back_to_uploads(tmp_path, uploads_dir):
    pdf = uploads_dir / "moved.pdf"
    pdf.write_bytes(b"%PDF")
    assert find_source_file(str(tmp_path / "gone" / "moved.pdf"), uploads_dir=uploads_dir) == pdf


# --- Document identity (ADR-0012) ---------------------------------------------------------------
A, B = "a" * 64, "b" * 64


def test_find_source_file_by_doc_id(uploads_dir):
    pdf = uploads_dir / A / "report.pdf"
    pdf.parent.mkdir()
    pdf.write_bytes(b"%PDF")
    (uploads_dir / "report.pdf").write_bytes(b"%PDF old")  # 0.1.0 copy: not this version
    assert find_source_file("report.pdf", A, uploads_dir) == pdf


def test_find_source_file_by_doc_id_missing_does_not_fall_back(uploads_dir):
    """Another version with the same name must not be opened in its place."""
    (uploads_dir / "report.pdf").write_bytes(b"%PDF old")
    assert find_source_file("report.pdf", B, uploads_dir) is None


def cit(source, doc_id=None, quotes=(), page=1):
    return {"source": source, "doc_id": doc_id, "page": page, "text": "t", "quotes": list(quotes)}


def test_group_citations_separates_same_name_documents():
    groups = group_citations([cit("report.pdf", A), cit("report.pdf", B), cit("report.pdf", A, page=2)])
    assert [(g.doc_id, len(g.citations)) for g in groups] == [(A, 2), (B, 1)]
    assert [g.label for g in groups] == ["report.pdf · aaaaaa", "report.pdf · bbbbbb"]


def test_group_citations_short_id_only_when_names_collide():
    groups = group_citations([cit("b.pdf", B), cit("a.pdf", A)])
    assert [g.label for g in groups] == ["a.pdf", "b.pdf"]


def test_group_citations_quoted_first_then_by_name():
    groups = group_citations([cit("a.pdf", A), cit("z.pdf", B, quotes=["q"])])
    assert [g.name for g in groups] == ["z.pdf", "a.pdf"]
    assert [g.quoted for g in groups] == [True, False]


def test_group_citations_legacy_points_group_by_name():
    groups = group_citations([cit("old.pdf"), cit("old.pdf", page=2), cit("old.pdf", A)])
    assert [(g.doc_id, len(g.citations), g.label) for g in groups] == [
        (None, 2, "old.pdf · old"),
        (A, 1, "old.pdf · aaaaaa"),
    ]


def test_group_citations_keeps_sources_without_citations():
    groups = group_citations([cit("a.pdf", A)], sources=["a.pdf", "lost.pdf"])
    assert [(g.name, g.citations) for g in groups][1] == ("lost.pdf", [])


def test_group_citations_uses_file_name_of_absolute_sources():
    assert group_citations([cit("/data/x/report.pdf")])[0].name == "report.pdf"


def test_quoted_groups_drops_documents_not_quoted():
    groups = group_citations([cit("graph.pdf", A, quotes=["q"]), cit("fact-sheet.pdf"), cit("other.pdf", B)])
    assert [g.name for g in quoted_groups(groups)] == ["graph.pdf"]


def test_quoted_groups_none_quoted():
    assert quoted_groups(group_citations([cit("a.pdf", A), cit("b.pdf", B)])) == []
