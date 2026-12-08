"""Locating and highlighting evidence in a PDF (ui/evidence.py)."""

import pymupdf
import pytest

from conftest import PAGE_1, PAGE_2, PAGE_3
from pdf_factory import make_pdf_with_lines
from rag_application.backend.data_loader import file_sha256, load_and_chunk_pdf
from rag_application.ui import evidence
from rag_application.ui.evidence import MIN_COVERAGE, _match, _norm, _page_words, find_evidence

PNG = b"\x89PNG"
QUOTE_1 = "A tree is a connected graph without cycles."
QUOTE_2 = "The length of a path is the number of edges it contains."
QUOTE_3 = "The chromatic number is the smallest number of colours needed."


def words_of(path, index=0):
    with pymupdf.open(path) as doc:
        return _page_words(doc[index])


# --- _norm ------------------------------------------------------------------------------------
@pytest.mark.parametrize("raw, expected", [("Graph,", "graph"), ("(Tree)", "tree"), ("n-1", "n1"), ("ÉTÉ", "été")])
def test_norm_lowercases_and_strips_punctuation(raw, expected):
    assert _norm(raw) == expected


@pytest.mark.parametrize("raw, expected", [("ﬁrst", "first"), ("ﬂow", "flow"), ("Ｇraph", "graph")])
def test_norm_unicode_ligature_and_width(raw, expected):
    assert _norm(raw) == expected


@pytest.mark.parametrize("raw", ["—", "...", "", "  "])
def test_norm_pure_punctuation_is_empty(raw):
    assert _norm(raw) == ""


# --- _page_words ------------------------------------------------------------------------------
def test_page_words_joins_hyphenated_line_break(hyphenated_pdf):
    words = words_of(hyphenated_pdf)
    joined = [(w, rects) for w, rects in words if w == "manageable"]
    assert len(joined) == 1
    assert len(joined[0][1]) == 2  # one box on each line
    assert "man" not in [w for w, _ in words]


def test_page_words_keeps_dash_inside_a_line(hyphenated_pdf):
    """'well-known' is one PDF word; it is normalized, not joined with the next word."""
    texts = [w for w, _ in words_of(hyphenated_pdf)]
    assert "wellknown" in texts
    assert "wellknownfact" not in texts
    assert "fact" in texts


def test_page_words_trailing_dash_at_end_of_page(tmp_path):
    path = make_pdf_with_lines(tmp_path / "end.pdf", ["The last word is cut off-"])
    texts = [w for w, _ in words_of(path)]
    assert texts[-1] == "off"


def test_page_words_dash_then_word_on_same_line(tmp_path):
    """A word ending in '-' followed by a word on the same line keeps both words."""
    path = make_pdf_with_lines(tmp_path / "dash.pdf", ["pre- and post-processing steps"])
    texts = [w for w, _ in words_of(path)]
    assert texts[:2] == ["pre", "and"]


# --- _match -----------------------------------------------------------------------------------
def test_match_exact_sentence_full_coverage(simple_pdf):
    rects, coverage = _match(words_of(simple_pdf), QUOTE_1)
    assert coverage == 1.0
    assert len(rects) == len(QUOTE_1.split())


def test_match_ignores_runs_shorter_than_min_run(simple_pdf):
    # Every run of page words is 3 long, shorter than MIN_RUN (4)
    passage = "graph theory studies zebra a tree is yak exactly n minus"
    assert evidence.MIN_RUN == 4
    assert _match(words_of(simple_pdf), passage) == ([], 0.0)


def test_match_partial_coverage(simple_pdf):
    passage = QUOTE_1 + " Unrelated words about zebras and yaks follow here now."
    _, coverage = _match(words_of(simple_pdf), passage)
    assert 0.3 < coverage < 1.0


def test_match_short_passage_below_min_run(simple_pdf):
    """A passage shorter than MIN_RUN only needs to match in full."""
    rects, coverage = _match(words_of(simple_pdf, 2), "chromatic number")
    assert coverage == 1.0
    assert len(rects) == 2


def test_match_empty_inputs(simple_pdf):
    assert _match(words_of(simple_pdf), "") == ([], 0.0)
    assert _match(words_of(simple_pdf), "... —") == ([], 0.0)
    assert _match([], QUOTE_1) == ([], 0.0)


def test_match_rejoins_hyphenation_in_passage(hyphenated_pdf):
    rects, coverage = _match(words_of(hyphenated_pdf), "Large documents become man-\nageable when they")
    assert coverage == 1.0
    assert len(rects) == 7  # 6 words, 'manageable' with two boxes


def test_match_is_case_and_punctuation_insensitive(simple_pdf):
    _, coverage = _match(words_of(simple_pdf), "a TREE is, a connected graph (without) cycles")
    assert coverage == 1.0


# --- find_evidence ----------------------------------------------------------------------------
def test_find_evidence_on_stored_page(simple_pdf):
    ev = find_evidence(simple_pdf, [(1, QUOTE_1)])
    assert [p.page_number for p in ev.pages] == [1]
    assert ev.not_found == []
    assert ev.pages[0].snippets == [QUOTE_1]
    assert ev.pages[0].coverage >= MIN_COVERAGE


def test_find_evidence_wrong_page_falls_back_to_search(simple_pdf):
    ev = find_evidence(simple_pdf, [(3, QUOTE_1)])
    assert [p.page_number for p in ev.pages] == [1]


def test_find_evidence_page_none_searches_all(simple_pdf):
    ev = find_evidence(simple_pdf, [(None, QUOTE_2)])
    assert [p.page_number for p in ev.pages] == [2]


@pytest.mark.parametrize("page", [0, 99, -1])
def test_find_evidence_page_out_of_range(simple_pdf, page):
    ev = find_evidence(simple_pdf, [(page, QUOTE_1)])
    assert [p.page_number for p in ev.pages] == [1]


def test_find_evidence_not_found(simple_pdf):
    sentence = "Quantum chromodynamics describes the strong interaction between quarks."
    ev = find_evidence(simple_pdf, [(1, sentence)])
    assert ev.pages == []
    assert ev.not_found == [sentence]


def test_find_evidence_empty_snippet_list(simple_pdf):
    ev = find_evidence(simple_pdf, [])
    assert ev.pages == [] and ev.not_found == []


def test_find_evidence_groups_snippets_by_page_sorted(simple_pdf):
    ev = find_evidence(simple_pdf, [(3, QUOTE_3), (1, QUOTE_1), (1, "Every tree with n vertices has exactly n minus one edges.")])
    assert [p.page_number for p in ev.pages] == [1, 3]
    assert len(ev.pages[0].snippets) == 2
    assert len(ev.pages[0].boxes) == 2


def test_find_evidence_returns_word_boxes(simple_pdf):
    ev = find_evidence(simple_pdf, [(1, QUOTE_1), (2, QUOTE_2)])
    for page in ev.pages:
        assert len(page.boxes) == len(page.snippets)
        assert all(group and all(len(b) == 4 for b in group) for group in page.boxes)


def test_find_evidence_does_not_modify_file(simple_pdf):
    before = file_sha256(str(simple_pdf))
    find_evidence(simple_pdf, [(1, QUOTE_1)])
    assert file_sha256(str(simple_pdf)) == before


def test_find_evidence_tolerates_extractor_differences(simple_pdf):
    """Chunks come from pypdf (ingestion); the UI searches them with PyMuPDF (ADR-0008)."""
    chunks, pages = load_and_chunk_pdf(str(simple_pdf))
    ev = find_evidence(simple_pdf, list(zip(pages, chunks)))
    assert ev.not_found == []
    assert [p.page_number for p in ev.pages] == sorted(set(pages))


def test_find_evidence_whole_page_text(simple_pdf):
    ev = find_evidence(simple_pdf, [(None, PAGE_3)])
    assert [p.page_number for p in ev.pages] == [3]
    assert ev.pages[0].coverage == 1.0


# --- page helpers -----------------------------------------------------------------------------
def test_page_count(simple_pdf, pdf_with_blank_page):
    assert evidence.page_count(simple_pdf) == 3
    assert evidence.page_count(pdf_with_blank_page) == 3


def test_render_page(simple_pdf):
    assert evidence.render_page(simple_pdf, 0).startswith(PNG)
    assert evidence.render_page(simple_pdf, 2).startswith(PNG)


def test_render_page_scale_and_highlights(simple_pdf):
    ev = find_evidence(simple_pdf, [(1, QUOTE_1)])
    boxes = ev.pages[0].boxes[0]
    small, big = evidence.render_page(simple_pdf, 0, scale=1.0), evidence.render_page(simple_pdf, 0, scale=2.0)
    assert _png_size(big)[0] == 2 * _png_size(small)[0]
    assert evidence.render_page(simple_pdf, 0, scale=1.0, highlights=boxes) != small


def test_render_crop_is_smaller_than_the_page(simple_pdf):
    ev = find_evidence(simple_pdf, [(1, QUOTE_1)])
    crop = evidence.render_crop(simple_pdf, 0, ev.pages[0].boxes[0], scale=1.0)
    assert crop.startswith(PNG)
    assert _png_size(crop)[1] < _png_size(evidence.render_page(simple_pdf, 0, scale=1.0))[1]


def test_render_does_not_modify_file(simple_pdf):
    before = file_sha256(str(simple_pdf))
    ev = find_evidence(simple_pdf, [(1, QUOTE_1)])
    evidence.render_crop(simple_pdf, 0, ev.pages[0].boxes[0])
    evidence.render_page(simple_pdf, 0, highlights=ev.pages[0].boxes[0])
    assert file_sha256(str(simple_pdf)) == before


def _png_size(png: bytes) -> tuple[int, int]:
    return int.from_bytes(png[16:20], "big"), int.from_bytes(png[20:24], "big")


def test_render_page_out_of_range(simple_pdf):
    with pytest.raises(IndexError):
        evidence.render_page(simple_pdf, 3)


def test_page_texts_fixture_sanity():
    assert QUOTE_1 in PAGE_1 and QUOTE_2 in PAGE_2 and QUOTE_3 in PAGE_3
