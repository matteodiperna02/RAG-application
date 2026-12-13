"""Uploads on disk: uploads/<doc_id>/<file name> (ui/uploads.py, ADR-0012)."""

from rag_application.backend.data_loader import file_sha256
from rag_application.ui.uploads import content_id, remove_other_versions, same_name_conflicts, save_upload


def test_content_id_matches_backend_hash(tmp_path):
    """The UI's folder name must equal the doc_id the backend stores in Qdrant."""
    data = b"%PDF-1.7 some bytes"
    path = tmp_path / "x.pdf"
    path.write_bytes(data)
    assert content_id(data) == file_sha256(str(path))


def test_save_upload_writes_under_doc_id(uploads_dir):
    doc_id, path = save_upload(b"%PDF one", "report.pdf", uploads_dir)
    assert path == uploads_dir / doc_id / "report.pdf"
    assert path.read_bytes() == b"%PDF one"


def test_save_upload_is_idempotent(uploads_dir):
    first = save_upload(b"%PDF one", "report.pdf", uploads_dir)
    mtime = first[1].stat().st_mtime_ns
    assert save_upload(b"%PDF one", "report.pdf", uploads_dir) == first
    assert first[1].stat().st_mtime_ns == mtime  # not rewritten


def test_same_name_different_bytes_get_two_paths(uploads_dir):
    (id_a, a), (id_b, b) = save_upload(b"%PDF A", "report.pdf", uploads_dir), save_upload(b"%PDF B", "report.pdf", uploads_dir)
    assert id_a != id_b
    assert a != b
    assert a.read_bytes() == b"%PDF A" and b.read_bytes() == b"%PDF B"


def test_save_upload_keeps_only_the_file_name(uploads_dir):
    doc_id, path = save_upload(b"%PDF", "../../evil.pdf", uploads_dir)
    assert path == uploads_dir / doc_id / "evil.pdf"


def test_remove_other_versions(uploads_dir):
    keep, kept = save_upload(b"%PDF new", "report.pdf", uploads_dir)
    _, old = save_upload(b"%PDF old", "report.pdf", uploads_dir)
    _, other_name = save_upload(b"%PDF other", "other.pdf", uploads_dir)
    legacy = uploads_dir / "report.pdf"  # 0.1.0 layout
    legacy.write_bytes(b"%PDF legacy")

    removed = remove_other_versions("report.pdf", keep, uploads_dir)

    assert set(removed) == {old, legacy}
    assert not old.parent.exists()  # its folder was emptied, so it's gone too
    assert kept.is_file() and other_name.is_file()


def test_remove_other_versions_keeps_folder_with_other_files(uploads_dir):
    """Same bytes uploaded under two names share a folder: removing one name keeps the other."""
    doc_id, a = save_upload(b"%PDF same", "a.pdf", uploads_dir)
    _, b = save_upload(b"%PDF same", "b.pdf", uploads_dir)
    keep, _ = save_upload(b"%PDF new", "a.pdf", uploads_dir)
    assert remove_other_versions("a.pdf", keep, uploads_dir) == [a]
    assert b.is_file()


def test_remove_other_versions_ignores_unrelated_folders(uploads_dir):
    stray = uploads_dir / "not-a-hash" / "report.pdf"
    stray.parent.mkdir()
    stray.write_bytes(b"%PDF")
    assert remove_other_versions("report.pdf", "f" * 64, uploads_dir) == []
    assert stray.is_file()


def test_remove_other_versions_escapes_glob_characters(uploads_dir):
    keep, _ = save_upload(b"%PDF new", "report [v2].pdf", uploads_dir)
    _, old = save_upload(b"%PDF old", "report [v2].pdf", uploads_dir)
    _, decoy = save_upload(b"%PDF decoy", "report v.pdf", uploads_dir)
    assert remove_other_versions("report [v2].pdf", keep, uploads_dir) == [old]
    assert decoy.is_file()


def test_same_name_conflicts():
    files = [("a.pdf", b"1"), ("a.pdf", b"2"), ("b.pdf", b"3"), ("c.pdf", b"4"), ("c.pdf", b"4")]
    assert same_name_conflicts(files) == ["a.pdf"]  # c.pdf twice with the same bytes is harmless
