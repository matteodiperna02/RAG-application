"""The evaluation corpus and golden set (rag_application/evaluation/dataset.py). No network."""

import json

import pytest

from rag_application.backend.data_loader import load_and_chunk_pdf
from rag_application.evaluation import dataset
from rag_application.evaluation.dataset import GoldenItem, Location
from rag_application.ui.evidence import find_evidence


@pytest.fixture(scope="module")
def corpus():
    return dataset.load_corpus()


@pytest.fixture(scope="module")
def items():
    return dataset.load_golden_set()


@pytest.fixture(scope="module")
def pdfs(corpus, tmp_path_factory):
    return dataset.build_pdfs(corpus, tmp_path_factory.mktemp("eval_pdfs"))


def test_golden_set_is_consistent(items, corpus):
    assert dataset.validate(items, corpus) == []


def test_golden_set_size_and_mix(items):
    """The suite needs enough items of each kind to say something (docs/optimization-analysis.md § 2)."""
    assert len(items) >= 50
    types = {t: sum(1 for i in items if i.type == t) for t in dataset.ITEM_TYPES}
    assert all(n >= 3 for n in types.values()), types


def test_every_snippet_is_located_on_its_page_in_the_pdf(items, pdfs):
    """The labels hold in the generated PDFs too, as the UI's evidence matcher sees them."""
    for item in items:
        for loc in item.expected:
            ev = find_evidence(pdfs[loc.source], [(loc.page, s) for s in loc.snippets])
            assert ev.not_found == [], (item.id, ev.not_found)
            assert [p.page_number for p in ev.pages] == [loc.page], item.id


def test_pdfs_keep_one_corpus_page_per_pdf_page(corpus, pdfs):
    for source, pages in corpus.items():
        chunks, chunk_pages = load_and_chunk_pdf(str(pdfs[source]))
        assert set(chunk_pages) == set(range(1, len(pages) + 1)), source


def test_source_names_are_pdf_names(corpus):
    assert all(name.endswith(".pdf") for name in corpus)
    assert "Annual-Report-2024.pdf" in corpus


def test_build_pdfs_refuses_a_page_that_does_not_fit(tmp_path):
    with pytest.raises(ValueError, match="doesn't fit"):
        dataset.build_pdfs({"long.pdf": ["word " * 5000]}, tmp_path)


def _item(**overrides) -> GoldenItem:
    fields = {
        "id": "x-01",
        "type": "fact",
        "question": "What?",
        "expected": (Location("a.pdf", 1, ("alpha beta",)),),
        "reference_answer": "Alpha.",
    }
    return GoldenItem(**(fields | overrides))


CORPUS = {"a.pdf": ["alpha   beta\ngamma", "delta"]}


@pytest.mark.parametrize(
    "item, message",
    [
        (_item(type="opinion"), "unknown type"),
        (_item(expected=(Location("b.pdf", 1, ("alpha",)),)), "unknown source"),
        (_item(expected=(Location("a.pdf", 3, ("alpha",)),)), "has no page 3"),
        (_item(expected=(Location("a.pdf", 2, ("alpha",)),)), "snippet not on"),
        (_item(expected=(Location("a.pdf", 1, ()),)), "has no snippet"),
        (_item(type="unanswerable"), "unanswerable items"),
        (_item(expected=()), "unanswerable items"),
        (_item(question=" "), "empty question"),
        (_item(expected=(Location("a.pdf", 1, ("alpha",)), Location("a.pdf", 1, ("beta",)))), "listed twice"),
    ],
)
def test_validate_reports_each_problem(item, message):
    errors = dataset.validate([item], CORPUS)
    assert any(message in e for e in errors), errors


def test_validate_ignores_whitespace_differences():
    assert dataset.validate([_item(expected=(Location("a.pdf", 1, ("alpha beta gamma",)),))], CORPUS) == []


def test_validate_reports_duplicate_ids():
    assert any("duplicate id" in e for e in dataset.validate([_item(), _item()], CORPUS))


def test_load_corpus_and_golden_set_from_files(tmp_path):
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    (corpus_dir / "Doc.txt").write_text(f"page one\n{dataset.PAGE_BREAK}\npage two\n")
    golden = tmp_path / "golden.json"
    golden.write_text(json.dumps({"items": [
        {"id": "d-1", "type": "fact", "question": "Q?", "reference_answer": "A.",
         "expected": [{"source": "Doc.pdf", "page": 2, "snippets": ["page two"]}]},
        {"id": "d-2", "type": "unanswerable", "question": "Q?", "reference_answer": "Not stated.", "expected": []},
    ]}))
    corpus, items = dataset.load_corpus(corpus_dir), dataset.load_golden_set(golden)
    assert corpus == {"Doc.pdf": ["page one", "page two"]}
    assert items[0].expected_pages == {("Doc.pdf", 2)} and items[0].answerable
    assert not items[1].answerable
    assert dataset.validate(items, corpus) == []

    before = dataset.fingerprint(golden, corpus_dir)
    (corpus_dir / "Doc.txt").write_text("changed")
    assert dataset.fingerprint(golden, corpus_dir) != before
