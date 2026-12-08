"""Which file a source maps to, and what to highlight in it (ui/sources.py)."""

from rag_application.ui.sources import evidence_snippets, find_source_file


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
    assert find_source_file(str(pdf), uploads_dir) == pdf


def test_find_source_file_in_uploads(uploads_dir):
    pdf = uploads_dir / "doc.pdf"
    pdf.write_bytes(b"%PDF")
    assert find_source_file("doc.pdf", uploads_dir) == pdf


def test_find_source_file_missing(uploads_dir):
    assert find_source_file("missing.pdf", uploads_dir) is None


def test_find_source_file_missing_absolute_falls_back_to_uploads(tmp_path, uploads_dir):
    pdf = uploads_dir / "moved.pdf"
    pdf.write_bytes(b"%PDF")
    assert find_source_file(str(tmp_path / "gone" / "moved.pdf"), uploads_dir) == pdf
