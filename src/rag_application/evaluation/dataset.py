"""The evaluation corpus and golden set: loading, validation and PDF generation. No network.

Corpus: one text file per document in `eval/corpus/`, pages separated by a line `--- page break ---`.
The document's name in Qdrant (`source`) is the file name with `.pdf` instead of `.txt`.

Golden set: `eval/golden_set.json`. Each item names the pages that answer it, with short snippets
copied verbatim from those pages, so the labels can be checked automatically.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf

EVAL_DIR = Path(__file__).resolve().parents[3] / "eval"  # <project root>/eval
CORPUS_DIR = EVAL_DIR / "corpus"
GOLDEN_SET_PATH = EVAL_DIR / "golden_set.json"
RESULTS_DIR = EVAL_DIR / "results"
BASELINE_PATH = EVAL_DIR / "baseline.json"

PAGE_BREAK = "--- page break ---"
ITEM_TYPES = ("fact", "keyword", "paraphrase", "table", "multi_page", "multi_doc", "unanswerable")
TEXT_RECT = pymupdf.Rect(50, 50, 545, 800)  # A4 page minus margins
FONT_SIZE = 10

_SPACES = re.compile(r"\s+")


@dataclass(frozen=True)
class Location:
    """A page that answers (part of) a question, and sentences from it that do."""

    source: str
    page: int  # 1-based
    snippets: tuple[str, ...]


@dataclass(frozen=True)
class GoldenItem:
    id: str
    type: str
    question: str
    expected: tuple[Location, ...]  # empty: the documents don't contain the answer
    reference_answer: str

    @property
    def answerable(self) -> bool:
        return bool(self.expected)

    @property
    def expected_pages(self) -> set[tuple[str, int]]:
        return {(loc.source, loc.page) for loc in self.expected}


def _squash(text: str) -> str:
    return _SPACES.sub(" ", text).strip()


def source_name(path: Path) -> str:
    return path.with_suffix(".pdf").name


def load_corpus(corpus_dir: Path = CORPUS_DIR) -> dict[str, list[str]]:
    """{source name: [text of page 1, page 2, ...]}, sorted by name."""
    corpus = {}
    for path in sorted(corpus_dir.glob("*.txt")):
        pages = [p.strip() for p in path.read_text(encoding="utf-8").split(PAGE_BREAK)]
        corpus[source_name(path)] = pages
    return corpus


def load_golden_set(path: Path = GOLDEN_SET_PATH) -> list[GoldenItem]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        GoldenItem(
            id=item["id"],
            type=item["type"],
            question=item["question"],
            expected=tuple(
                Location(source=loc["source"], page=loc["page"], snippets=tuple(loc["snippets"]))
                for loc in item.get("expected", [])
            ),
            reference_answer=item["reference_answer"],
        )
        for item in data["items"]
    ]


def validate(items: list[GoldenItem], corpus: dict[str, list[str]]) -> list[str]:
    """Every problem in the golden set, as readable messages. An empty list means it's consistent."""
    errors = []
    seen = set()
    for item in items:
        where = f"{item.id}:"
        if item.id in seen:
            errors.append(f"{where} duplicate id")
        seen.add(item.id)
        if item.type not in ITEM_TYPES:
            errors.append(f"{where} unknown type {item.type!r} (expected one of {', '.join(ITEM_TYPES)})")
        if not item.question.strip() or not item.reference_answer.strip():
            errors.append(f"{where} empty question or reference answer")
        if (item.type == "unanswerable") == item.answerable:
            errors.append(f"{where} unanswerable items must have no expected pages, and the others at least one")
        pages_seen = set()
        for loc in item.expected:
            if (loc.source, loc.page) in pages_seen:
                errors.append(f"{where} page {loc.source} p.{loc.page} listed twice")
            pages_seen.add((loc.source, loc.page))
            if loc.source not in corpus:
                errors.append(f"{where} unknown source {loc.source!r}")
                continue
            if not 1 <= loc.page <= len(corpus[loc.source]):
                errors.append(f"{where} {loc.source} has no page {loc.page}")
                continue
            if not loc.snippets:
                errors.append(f"{where} {loc.source} p.{loc.page} has no snippet")
            page_text = _squash(corpus[loc.source][loc.page - 1])
            for snippet in loc.snippets:
                if _squash(snippet) not in page_text:
                    errors.append(f"{where} snippet not on {loc.source} p.{loc.page}: {snippet!r}")
    return errors


def build_pdfs(corpus: dict[str, list[str]], out_dir: Path) -> dict[str, Path]:
    """Write one PDF per document, one page per corpus page. Returns {source name: path}."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for source, pages in corpus.items():
        doc = pymupdf.open()
        for n, text in enumerate(pages, start=1):
            page = doc.new_page()  # A4
            overflow = page.insert_textbox(TEXT_RECT, text, fontsize=FONT_SIZE, fontname="helv")
            if overflow < 0:
                raise ValueError(f"{source} page {n} doesn't fit on one PDF page ({overflow:.0f} pt too long)")
        path = out_dir / source
        doc.save(path)
        doc.close()
        paths[source] = path
    return paths


def fingerprint(golden_path: Path = GOLDEN_SET_PATH, corpus_dir: Path = CORPUS_DIR) -> str:
    """SHA-256 of the golden set and corpus files: two reports are comparable only if it matches."""
    h = hashlib.sha256()
    for path in [golden_path, *sorted(corpus_dir.glob("*.txt"))]:
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()
