"""Build small PDFs with known text for the tests, so no binary fixture is committed."""

from pathlib import Path

import pymupdf

TEXT_RECT = pymupdf.Rect(50, 50, 545, 800)  # A4 page minus margins


def make_pdf(path: Path, pages: list[str | None], *, fontsize: int = 11) -> Path:
    """One PDF page per item. None makes a page with no text layer (like a scanned page)."""
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()  # A4
        if text:
            overflow = page.insert_textbox(TEXT_RECT, text, fontsize=fontsize, fontname="helv")
            if overflow < 0:
                raise ValueError(f"text doesn't fit on one page ({overflow:.0f} pt too long)")
    doc.save(path)
    doc.close()
    return path


def make_pdf_with_lines(path: Path, lines: list[str], *, fontsize: int = 11) -> Path:
    """One page with each string drawn on its own line, so line breaks are exactly where the test wants."""
    doc = pymupdf.open()
    page = doc.new_page()
    for n, line in enumerate(lines):
        page.insert_text((72, 100 + n * (fontsize + 6)), line, fontsize=fontsize, fontname="helv")
    doc.save(path)
    doc.close()
    return path
