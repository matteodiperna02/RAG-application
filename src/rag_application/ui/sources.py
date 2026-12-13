"""Pure helpers for the source preview: which PDF to open and what to highlight in it.

No Streamlit code here, so they can be unit tested (tests/unit/test_sources.py).
"""

from dataclasses import dataclass, field
from pathlib import Path

from rag_application.config import UPLOADS_DIR

SHORT_ID = 6  # characters of doc_id shown to tell apart documents with the same name


def find_source_file(source: str, doc_id: str | None = None, uploads_dir: Path = UPLOADS_DIR) -> Path | None:
    """Map a source from Qdrant to its PDF on disk.

    With a `doc_id`: uploads/<doc_id>/<name>, that exact version or nothing (ADR-0012).
    Without (points stored by 0.1.0): an absolute path, or uploads/<name>.
    """
    name = Path(source).name
    if doc_id:
        path = uploads_dir / doc_id / name
        return path if path.is_file() else None
    path = Path(source)
    if path.is_absolute() and path.is_file():
        return path
    path = uploads_dir / name
    return path if path.is_file() else None


@dataclass
class SourceGroup:
    """The retrieved passages of one document, for one line under "Sources"."""

    name: str  # display name: the file name
    doc_id: str | None  # None for points stored by 0.1.0
    citations: list[dict] = field(default_factory=list)
    label: str = ""  # the name, plus a short doc_id when another document has the same name

    @property
    def quoted(self) -> bool:
        return any(c.get("quotes") for c in self.citations)


def group_citations(citations: list[dict], sources: list[str] = ()) -> list[SourceGroup]:
    """Group citations by document (doc_id, or the name for 0.1.0 points): quoted files first, then by name.

    `sources` without any citation still get a group, as the run output lists them.
    """
    groups: dict[tuple[str, str], SourceGroup] = {}
    for c in citations:
        source, doc_id = c.get("source") or "", c.get("doc_id")
        key = ("doc", doc_id) if doc_id else ("name", source)
        groups.setdefault(key, SourceGroup(name=Path(source).name, doc_id=doc_id)).citations.append(c)
    cited = {c.get("source") for c in citations}
    for source in sources:
        if source not in cited:
            groups[("name", source)] = SourceGroup(name=Path(source).name, doc_id=None)

    result = sorted(groups.values(), key=lambda g: (not g.quoted, g.name, g.doc_id or ""))
    names = [g.name for g in result]
    for g in result:
        g.label = g.name
        if names.count(g.name) > 1:
            g.label += f" · {g.doc_id[:SHORT_ID]}" if g.doc_id else " · old"
    return result


def quoted_groups(groups: list[SourceGroup]) -> list[SourceGroup]:
    """The documents the model quoted: the only ones shown as sources of an answer (ADR-0013).

    Documents that were retrieved but not quoted were context, not evidence.
    """
    return [g for g in groups if g.quoted]


def evidence_snippets(citations: list[dict]) -> tuple[tuple[tuple[int | None, str], ...], bool]:
    """What to highlight for one file: the model's quotes if it quoted this file, else the retrieved passages.

    The UI opens only quoted files from an answer, so the fallback isn't reached there any more.

    Returns the (page, text) snippets and whether they are quotes.
    """
    quoted = tuple((c.get("page"), q) for c in citations for q in c.get("quotes") or [])
    if quoted:
        return quoted, True
    return tuple((c.get("page"), c["text"]) for c in citations), False
