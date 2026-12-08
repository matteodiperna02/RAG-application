"""Find retrieved passages inside a PDF and render them highlighted and zoomed in.

A passage is matched word by word against the page, so small differences between the
text extractor used at ingest time and PyMuPDF (spacing, hyphens, ligatures) don't matter.
No Streamlit code here.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

import pymupdf

MIN_RUN = 4  # shortest run of consecutive matching words that counts as evidence
MIN_COVERAGE = 0.3  # share of a passage's words that must be found on a page to accept it
ZOOM_SCALE = 2.5  # render scale of the zoomed-in crop
PAGE_SCALE = 1.5  # render scale of the full page
MARGIN = 30  # points of context kept around the highlighted text

_WORD = re.compile(r"\w+")


@dataclass
class EvidencePage:
    page_number: int  # 1-based
    snippets: list[str]  # quotes or passages located on this page
    zoom_pngs: list[bytes]  # one zoomed-in crop per snippet, highlighted
    page_png: bytes  # the full page with every snippet highlighted
    coverage: float = 0.0  # average share of each snippet's words located on the page


@dataclass
class Evidence:
    pages: list[EvidencePage] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)  # snippets that could not be located


def _norm(word: str) -> str:
    return "".join(_WORD.findall(unicodedata.normalize("NFKC", word).lower()))


_LINE_BREAK_HYPHEN = re.compile(r"(\w)-\s*\n\s*(\w)")


def _page_words(page: pymupdf.Page) -> list[tuple[str, list[pymupdf.Rect]]]:
    """Normalized words of the page with their boxes. A word hyphenated across two lines
    ("man-" + "ageable") becomes one word with two boxes."""
    words = []
    pending = None  # first half of a possibly hyphenated word: (text, rect, line id)
    for x0, y0, x1, y1, text, block, line, _ in page.get_text("words"):
        rect = pymupdf.Rect(x0, y0, x1, y1)
        if pending:
            first_text, first_rect, first_line = pending
            pending = None
            if first_line != (block, line):  # the word continues on the next line
                n = _norm(first_text[:-1] + text)
                if n:
                    words.append((n, [first_rect, rect]))
                continue
            words.append((_norm(first_text), [first_rect]))  # a dash inside a line: keep both words
        if text.endswith("-") and len(text) > 1:
            pending = (text, rect, (block, line))
            continue
        n = _norm(text)
        if n:
            words.append((n, [rect]))
    if pending:
        words.append((_norm(pending[0]), [pending[1]]))
    return words


def _match(page_words: list[tuple[str, list[pymupdf.Rect]]], passage: str) -> tuple[list[pymupdf.Rect], float]:
    """Boxes of the page words that match the passage, and the share of the passage matched."""
    passage = _LINE_BREAK_HYPHEN.sub(r"\1\2", passage)
    passage_words = [n for n in (_norm(w) for w in passage.split()) if n]
    if not passage_words or not page_words:
        return [], 0.0
    matcher = SequenceMatcher(None, [w for w, _ in page_words], passage_words, autojunk=False)
    rects, matched = [], 0
    for block in matcher.get_matching_blocks():
        if block.size >= min(MIN_RUN, len(passage_words)):
            for i in range(block.a, block.a + block.size):
                rects.extend(page_words[i][1])
            matched += block.size
    return rects, matched / len(passage_words)


def _bounds(rects: list[pymupdf.Rect], page: pymupdf.Page) -> pymupdf.Rect:
    area = pymupdf.Rect(rects[0])
    for r in rects[1:]:
        area |= r
    return (area + (-MARGIN, -MARGIN, MARGIN, MARGIN)) & page.rect


def _render(page: pymupdf.Page, groups: list[list[pymupdf.Rect]]) -> tuple[list[bytes], bytes]:
    """Highlight every group of word rects; return one zoomed crop per group and the full page."""
    page.add_highlight_annot([r for g in groups for r in g])
    zoom = pymupdf.Matrix(ZOOM_SCALE, ZOOM_SCALE)
    crops = [page.get_pixmap(matrix=zoom, clip=_bounds(g, page), annots=True).tobytes("png") for g in groups]
    full = page.get_pixmap(matrix=pymupdf.Matrix(PAGE_SCALE, PAGE_SCALE), annots=True).tobytes("png")
    return crops, full


def find_evidence(path: Path, passages: list[tuple[int | None, str]]) -> Evidence:
    """Locate (page, text) snippets in the PDF and render each page that holds any of them.

    A snippet is a sentence the model quoted, or a whole retrieved passage.

    The stored page is tried first. When it's missing (chunks ingested before page numbers
    were saved) or the text isn't found there, every page is searched.
    """
    evidence = Evidence()
    with pymupdf.open(path) as doc:
        words = {}  # page index -> words, extracted once per page

        def words_on(i: int):
            if i not in words:
                words[i] = _page_words(doc[i])
            return words[i]

        hits: dict[int, list[tuple[str, list[pymupdf.Rect], float]]] = {}
        for page_number, text in passages:
            best = (None, [], 0.0)
            if page_number and 1 <= page_number <= len(doc):
                rects, cov = _match(words_on(page_number - 1), text)
                best = (page_number - 1, rects, cov)
            if best[2] < MIN_COVERAGE:
                for i in range(len(doc)):
                    rects, cov = _match(words_on(i), text)
                    if cov > best[2]:
                        best = (i, rects, cov)
            index, rects, cov = best
            if index is None or cov < MIN_COVERAGE:
                evidence.not_found.append(text)
            else:
                hits.setdefault(index, []).append((text, rects, cov))

        for index in sorted(hits):
            found = hits[index]
            crops, page_png = _render(doc[index], [rects for _, rects, _ in found])
            evidence.pages.append(
                EvidencePage(
                    page_number=index + 1,
                    snippets=[t for t, _, _ in found],
                    zoom_pngs=crops,
                    page_png=page_png,
                    coverage=sum(c for _, _, c in found) / len(found),
                )
            )
    return evidence
