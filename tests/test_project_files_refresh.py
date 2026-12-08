"""The index follows the files the current grant covers: what is read again,
what is dropped, and what an interrupted or racing refresh may leave."""

import os
import sqlite3
from pathlib import Path

import pytest
from _project_files_support import (
    approved_grant,
    make_project,
    make_search,
    search_paths,
    write_text,
)
from _project_support import make_junction, make_symlink

from jarvis.core.config import ProjectFilesSettings
from jarvis.project_files import file_content, refresh
from jarvis.project_files.file_content import FileState
from jarvis.project_files.fingerprint import take_fingerprint
from jarvis.project_files.index_store import (
    IndexShape,
    index_path,
    open_index,
)

SETTINGS = ProjectFilesSettings()
SHAPE = IndexShape(SETTINGS.max_piece_lines, SETTINGS.max_file_bytes)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return make_project(tmp_path)


def _stored(root: Path, shape: IndexShape = SHAPE):
    with open_index(root, shape) as store:
        return store.stored_files()


def _piece_count(root: Path) -> int:
    connection = sqlite3.connect(index_path(root))
    try:
        return connection.execute("SELECT COUNT(*) FROM pieces").fetchone()[0]
    finally:
        connection.close()


def test_the_first_search_creates_the_index_inside_the_project_local_directory(root):
    write_text(root, "a.txt", "alpha\n")

    make_search().search(approved_grant(root), "alpha")

    assert index_path(root) == root / ".jarvis.local" / "index" / "files.db"
    assert index_path(root).is_file()


def test_the_first_refresh_reports_what_it_did(root):
    write_text(root, "a.txt", "alpha\n")
    write_text(root, "b.txt", "beta\n")
    write_text(root, "binary.bin", "x\0y")

    report = make_search().search(approved_grant(root), "alpha").refresh

    assert (report.checked, report.indexed, report.removed, report.skipped) == (
        3,
        3,
        0,
        1,
    )


def test_deleting_the_index_loses_nothing(root):
    write_text(root, "a.txt", "alpha\n")
    grant = approved_grant(root)
    search = make_search()
    before = search_paths(search, grant, "alpha")

    index_path(root).unlink()

    assert search_paths(search, grant, "alpha") == before == ["a.txt"]


def test_an_edited_file_is_indexed_again(root):
    path = write_text(root, "a.txt", "alpha\n")
    grant = approved_grant(root)
    search = make_search()
    search_paths(search, grant, "alpha")

    path.write_text("omega beyond\n", encoding="utf-8")

    assert search_paths(search, grant, "alpha") == []
    assert search_paths(search, grant, "omega") == ["a.txt"]


def test_a_file_saved_by_replacement_with_the_same_size_and_time_is_indexed_again(root):
    path = write_text(root, "a.txt", "alpha\n")
    original = path.stat()
    grant = approved_grant(root)
    search = make_search()
    search_paths(search, grant, "alpha")

    replacement = write_text(root, "a.txt.new", "omega\n")
    os.utime(replacement, ns=(original.st_atime_ns, original.st_mtime_ns))
    os.replace(replacement, path)

    assert path.stat().st_size == original.st_size
    assert path.stat().st_mtime_ns == original.st_mtime_ns
    assert search_paths(search, grant, "omega") == ["a.txt"]


def test_a_new_file_is_added(root):
    write_text(root, "a.txt", "alpha\n")
    grant = approved_grant(root)
    search = make_search()
    search_paths(search, grant, "alpha")

    write_text(root, "b.txt", "alpha again\n")

    assert search_paths(search, grant, "alpha") == ["a.txt", "b.txt"]


def test_a_deleted_file_is_dropped_with_its_pieces(root):
    path = write_text(root, "a.txt", "alpha\n")
    write_text(root, "b.txt", "beta\n")
    grant = approved_grant(root)
    search = make_search()
    search_paths(search, grant, "alpha")

    path.unlink()
    report = search.search(grant, "alpha").refresh

    assert report.removed == 1
    assert sorted(_stored(root)) == ["b.txt"]
    assert _piece_count(root) == 1


def test_a_renamed_file_is_one_removal_and_one_addition(root):
    path = write_text(root, "old.txt", "alpha\n")
    grant = approved_grant(root)
    search = make_search()
    search_paths(search, grant, "alpha")

    path.rename(root / "new.txt")
    report = search.search(grant, "alpha").refresh

    assert (report.removed, report.indexed) == (1, 1)
    assert sorted(_stored(root)) == ["new.txt"]


def test_a_file_the_grant_no_longer_covers_is_dropped(root):
    write_text(root, "docs/a.md", "alpha\n")
    write_text(root, "src/b.py", "alpha = 1\n")
    search = make_search()
    search_paths(search, approved_grant(root, "**"), "alpha")

    narrowed = search_paths(search, approved_grant(root, "docs/**"), "alpha")

    assert narrowed == ["docs/a.md"]
    assert sorted(_stored(root)) == ["docs/a.md"]


@pytest.mark.parametrize(
    ("new_bytes", "state"),
    [
        (b"alpha\0binary", FileState.SKIPPED_BINARY),
        (b"alpha \xff\xfe broken", FileState.SKIPPED_ENCODING),
        (b"alpha " + b"x" * 5000, FileState.SKIPPED_SIZE),
    ],
    ids=["binary", "non-utf8", "too-large"],
)
def test_a_file_that_became_binary_non_utf8_or_too_large_loses_its_pieces(
    root, new_bytes, state
):
    path = write_text(root, "a.txt", "alpha\n")
    grant = approved_grant(root)
    search = make_search(ProjectFilesSettings(max_file_bytes=1000))
    search_paths(search, grant, "alpha")

    path.write_bytes(new_bytes)

    assert search_paths(search, grant, "alpha") == []
    assert _stored(root, IndexShape(60, 1000))["a.txt"].state is state
    assert _piece_count(root) == 0


def test_an_unchanged_file_is_not_read_again_and_neither_is_a_skipped_one(
    root, monkeypatch
):
    write_text(root, "a.txt", "alpha\n")
    write_text(root, "binary.bin", "x\0y")
    grant = approved_grant(root)
    search = make_search()
    search_paths(search, grant, "alpha")
    opened: list[Path] = []
    original = refresh.read_consistently
    monkeypatch.setattr(
        refresh,
        "read_consistently",
        lambda path, limit: opened.append(path) or original(path, limit),
    )

    report = search.search(grant, "alpha").refresh

    assert opened == []
    assert (report.checked, report.indexed, report.skipped) == (2, 0, 1)


def test_a_file_that_changes_during_its_read_is_not_recorded(root, monkeypatch):
    path = write_text(root, "a.txt", "alpha\n")
    original = file_content._read_bytes

    def read_then_change(target, limit):
        data = original(target, limit)
        path.write_text("alpha changed meanwhile\n", encoding="utf-8")
        return data

    monkeypatch.setattr(file_content, "_read_bytes", read_then_change)

    outcome = make_search().search(approved_grant(root), "alpha")

    assert outcome.hits == ()
    assert outcome.refresh.changing == 1
    assert _stored(root) == {}


def test_a_file_that_changed_during_its_read_contributes_no_hits_even_with_old_pieces(
    root, monkeypatch
):
    path = write_text(root, "a.txt", "alpha old\n")
    grant = approved_grant(root)
    search = make_search()
    assert search_paths(search, grant, "alpha") == ["a.txt"]
    original = file_content._read_bytes

    def read_then_change(target, limit):
        data = original(target, limit)
        path.write_text("alpha newer and longer\n", encoding="utf-8")
        return data

    path.write_text("alpha edited\n", encoding="utf-8")
    monkeypatch.setattr(file_content, "_read_bytes", read_then_change)

    assert search_paths(search, grant, "alpha") == []
    assert _piece_count(root) == 1


def test_a_file_that_cannot_be_read_now_contributes_no_hits_even_with_old_pieces(
    root, monkeypatch
):
    write_text(root, "a.txt", "alpha\n")
    write_text(root, "b.txt", "alpha too\n")
    grant = approved_grant(root)
    search = make_search()
    search_paths(search, grant, "alpha")
    original = refresh.take_fingerprint

    def locked(resolved):
        if resolved.name == "a.txt":
            raise PermissionError("locked")
        return original(resolved)

    monkeypatch.setattr(refresh, "take_fingerprint", locked)

    outcome = search.search(grant, "alpha")

    assert [hit.path for hit in outcome.hits] == ["b.txt"]
    assert outcome.refresh.unreadable == 1
    assert "a.txt" in _stored(root)


@pytest.mark.parametrize(
    "new_shape",
    [
        ProjectFilesSettings(max_piece_lines=10),
        ProjectFilesSettings(max_file_bytes=2000),
    ],
)
def test_a_changed_piece_or_size_limit_rebuilds_the_index(root, new_shape):
    write_text(root, "a.txt", "".join(f"alpha {n}\n" for n in range(30)))
    grant = approved_grant(root)
    make_search().search(grant, "alpha")

    report = make_search(new_shape).search(grant, "alpha").refresh

    assert report.indexed == 1


def test_a_changed_format_version_rebuilds_the_index(root):
    write_text(root, "a.txt", "alpha\n")
    grant = approved_grant(root)
    make_search().search(grant, "alpha")
    older = IndexShape(60, SETTINGS.max_file_bytes, index_format_version=0)

    with open_index(root, older):
        pass
    report = make_search().search(grant, "alpha").refresh

    assert report.indexed == 1


def test_an_unchanged_shape_keeps_the_index(root):
    write_text(root, "a.txt", "alpha\n")
    grant = approved_grant(root)
    make_search().search(grant, "alpha")

    report = make_search().search(grant, "alpha").refresh

    assert report.indexed == 0


def test_a_file_that_is_not_a_database_is_deleted_and_rebuilt(root):
    write_text(root, "a.txt", "alpha\n")
    index_path(root).parent.mkdir(parents=True)
    index_path(root).write_bytes(b"this is not sqlite" * 100)

    assert search_paths(make_search(), approved_grant(root), "alpha") == ["a.txt"]


def test_a_database_with_an_unknown_schema_is_deleted_and_rebuilt(root):
    write_text(root, "a.txt", "alpha\n")
    index_path(root).parent.mkdir(parents=True)
    connection = sqlite3.connect(index_path(root))
    connection.execute("CREATE TABLE something_else(x)")
    connection.commit()
    connection.close()

    assert search_paths(make_search(), approved_grant(root), "alpha") == ["a.txt"]


def test_an_interruption_between_files_leaves_every_file_old_or_new(root, monkeypatch):
    write_text(root, "a.txt", "alpha one\n")
    write_text(root, "b.txt", "alpha two\n")
    write_text(root, "c.txt", "alpha three\n")
    grant = approved_grant(root)
    original = refresh.file_pieces

    def interrupted(relative, text, limit):
        if relative == "b.txt":
            raise KeyboardInterrupt
        return original(relative, text, limit)

    monkeypatch.setattr(refresh, "file_pieces", interrupted)
    with pytest.raises(KeyboardInterrupt):
        make_search().search(grant, "alpha")
    assert sorted(_stored(root)) == ["a.txt"]
    assert _piece_count(root) == 1

    monkeypatch.setattr(refresh, "file_pieces", original)

    assert search_paths(make_search(), grant, "alpha") == ["a.txt", "b.txt", "c.txt"]


def test_an_interruption_inside_a_file_leaves_its_old_state(root):
    path = write_text(root, "a.txt", "alpha old\n")
    fingerprint = take_fingerprint(path.resolve())
    shape = SHAPE

    def pieces_that_fail_midway():
        yield from file_pieces_of("alpha new\n")
        raise RuntimeError("interrupted")

    with open_index(root, shape) as store:
        store.replace_file(
            "a.txt", fingerprint, FileState.INDEXED, file_pieces_of("alpha old\n")
        )
        with pytest.raises(RuntimeError):
            store.replace_file(
                "a.txt", fingerprint, FileState.INDEXED, pieces_that_fail_midway()
            )
        assert store.stored_files()["a.txt"].state is FileState.INDEXED
        assert [m.path for m in store.match('"old"*')] == ["a.txt"]
        assert store.match('"new"*') == []


def file_pieces_of(text: str):
    from jarvis.project_files.file_pieces import file_pieces

    return file_pieces("a.txt", text, 60)


def test_a_link_inside_the_root_is_listed_as_the_file_it_points_to(root):
    write_text(root, "x.md", "alpha\n")
    write_text(root, "y.md", "omega\n")
    link = root / "current.md"
    make_symlink(link, root / "x.md")
    grant = approved_grant(root)
    search = make_search()
    assert search_paths(search, grant, "alpha") == ["x.md"]

    link.unlink()
    make_symlink(link, root / "y.md")

    assert search_paths(search, grant, "alpha") == ["x.md"]
    assert search_paths(search, grant, "omega") == ["y.md"]


def test_nothing_is_written_outside_the_index_directory(root):
    write_text(root, "a.txt", "alpha\n")
    write_text(root, "docs/b.md", "# Title\nalpha\n")
    before = _snapshot(root)

    search = make_search()
    search.search(approved_grant(root), "alpha")
    search.search(approved_grant(root), "title")

    assert _snapshot(root) == before


def _snapshot(root: Path) -> dict[str, tuple[int, int]]:
    index_directory = index_path(root).parent
    return {
        path.relative_to(root).as_posix(): (
            path.stat().st_mtime_ns,
            path.stat().st_size,
        )
        for path in sorted(root.rglob("*"))
        if path.is_file() and index_directory not in path.parents
    }


def test_a_directory_link_that_leads_out_of_the_root_contributes_nothing(
    root, tmp_path
):
    outside = tmp_path / "outside"
    write_text(outside, "secret.txt", "alpha outside\n")
    write_text(root, "a.txt", "alpha inside\n")
    make_junction(root / "ext", outside)

    outcome = make_search().search(approved_grant(root), "alpha")

    assert [hit.path for hit in outcome.hits] == ["a.txt"]
