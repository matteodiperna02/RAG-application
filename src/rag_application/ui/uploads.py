"""Where uploaded PDFs are kept on disk: uploads/<doc_id>/<file name> (ADR-0012).

`doc_id` is the SHA-256 of the file's bytes, the same value the backend computes, so two different
files with the same name never overwrite each other. No Streamlit code here (tests/unit/test_uploads.py).
"""

import glob
import hashlib
import re
from pathlib import Path

from rag_application.config import UPLOADS_DIR

_DOC_ID = re.compile(r"[0-9a-f]{64}")


def content_id(data: bytes) -> str:
    """SHA-256 hex digest of the file's bytes: the backend's `doc_id` for the same file."""
    return hashlib.sha256(data).hexdigest()


def save_upload(data: bytes, name: str, uploads_dir: Path = UPLOADS_DIR) -> tuple[str, Path]:
    """Write uploads/<doc_id>/<name>, unless it's already there, and return (doc_id, path)."""
    doc_id = content_id(data)
    path = uploads_dir / doc_id / Path(name).name
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return doc_id, path


def same_name_conflicts(files: list[tuple[str, bytes]]) -> list[str]:
    """Names shared by different (name, bytes) files of one upload.

    With replace on, ingesting them one after the other would keep only the last one.
    """
    ids: dict[str, set[str]] = {}
    for name, data in files:
        ids.setdefault(name, set()).add(content_id(data))
    return sorted(name for name, found in ids.items() if len(found) > 1)


def remove_other_versions(name: str, keep_doc_id: str, uploads_dir: Path = UPLOADS_DIR) -> list[Path]:
    """After a document replaced the others with the same name: delete their PDFs and return the paths.

    Removes uploads/<other doc_id>/<name> (and the folder once it's empty) and the 0.1.0 file uploads/<name>.
    """
    name = Path(name).name
    removed = []
    legacy = uploads_dir / name
    if legacy.is_file():
        legacy.unlink()
        removed.append(legacy)
    for path in uploads_dir.glob(f"*/{glob.escape(name)}"):
        folder = path.parent
        if folder.name == keep_doc_id or not _DOC_ID.fullmatch(folder.name) or not path.is_file():
            continue
        path.unlink()
        removed.append(path)
        if not any(folder.iterdir()):
            folder.rmdir()
    return removed

