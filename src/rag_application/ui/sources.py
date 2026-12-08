"""Pure helpers for the source preview: which PDF to open and what to highlight in it.

No Streamlit code here, so they can be unit tested (tests/unit/test_sources.py).
"""

from pathlib import Path

from rag_application.config import UPLOADS_DIR


def find_source_file(source: str, uploads_dir: Path = UPLOADS_DIR) -> Path | None:
    """Map a source id from Qdrant to a PDF on disk: an absolute path, or a file in uploads/."""
    path = Path(source)
    if path.is_absolute() and path.is_file():
        return path
    path = uploads_dir / path.name
    return path if path.is_file() else None


def evidence_snippets(citations: list[dict]) -> tuple[tuple[tuple[int | None, str], ...], bool]:
    """What to highlight for one file: the model's quotes if it quoted this file, else the retrieved passages.

    Returns the (page, text) snippets and whether they are quotes.
    """
    quoted = tuple((c.get("page"), q) for c in citations for q in c.get("quotes") or [])
    if quoted:
        return quoted, True
    return tuple((c.get("page"), c["text"]) for c in citations), False
