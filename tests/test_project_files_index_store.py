"""The index database is rebuilt when it is not exactly what this code wrote,
and it is only ever written inside the project's own `.jarvis.local/index`."""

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
from jarvis.project_files.index_store import (
    IndexLocationRefused,
    IndexShape,
    IndexStore,
    discard_index,
    index_path,
    open_index,
)

SHAPE = IndexShape(
    ProjectFilesSettings().max_piece_lines, ProjectFilesSettings().max_file_bytes
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return make_project(tmp_path)


def _damage(root: Path, *statements: str) -> None:
    connection = sqlite3.connect(index_path(root))
    for statement in statements:
        connection.execute(statement)
    connection.commit()
    connection.close()


def _built_index_then_damaged(root: Path, *statements: str) -> None:
    write_text(root, "a.txt", "alpha\n")
    make_search().search(approved_grant(root), "alpha")
    _damage(root, *statements)


# --- a structurally invalid index is rebuilt ----------------------------------


def test_a_database_with_the_right_tables_but_wrong_columns_is_rebuilt(root):
    _built_index_then_damaged(
        root,
        "DELETE FROM pieces_fts",
        "DROP TABLE pieces",
        "DROP TABLE files",
        "CREATE TABLE files(path TEXT PRIMARY KEY)",
        "CREATE TABLE pieces(id INTEGER PRIMARY KEY, path TEXT)",
    )

    assert search_paths(make_search(), approved_grant(root), "alpha") == ["a.txt"]


def test_a_database_with_other_columns_in_the_search_table_is_rebuilt(root):
    _built_index_then_damaged(
        root,
        "DROP TABLE pieces_fts",
        "CREATE VIRTUAL TABLE pieces_fts USING fts5(body)",
    )

    assert search_paths(make_search(), approved_grant(root), "alpha") == ["a.txt"]


def test_a_row_with_a_state_this_code_does_not_know_is_rebuilt(root):
    _built_index_then_damaged(root, "UPDATE files SET state = 'half_indexed'")

    assert search_paths(make_search(), approved_grant(root), "alpha") == ["a.txt"]


def test_a_row_whose_identity_is_not_a_number_is_rebuilt(root):
    _built_index_then_damaged(root, "UPDATE files SET identity = 'not a number'")

    assert search_paths(make_search(), approved_grant(root), "alpha") == ["a.txt"]


# --- the index stays inside the project ----------------------------------------


def _outside_directory(tmp_path: Path) -> Path:
    outside = tmp_path / "outside"
    outside.mkdir()
    return outside


def _assert_nothing_written_outside(outside: Path) -> None:
    assert list(outside.iterdir()) == []


def test_the_index_of_a_project_lives_at_the_expected_place(root):
    with open_index(root, SHAPE):
        pass

    assert index_path(root) == root / ".jarvis.local" / "index" / "files.db"
    assert index_path(root).is_file()


def test_an_index_directory_that_is_a_junction_out_of_the_project_is_refused(
    root, tmp_path
):
    outside = _outside_directory(tmp_path)
    make_junction(root / ".jarvis.local" / "index", outside)

    with pytest.raises(IndexLocationRefused):
        open_index(root, SHAPE)

    _assert_nothing_written_outside(outside)


def test_a_search_with_a_linked_index_directory_raises_and_writes_nothing(
    root, tmp_path
):
    outside = _outside_directory(tmp_path)
    write_text(root, "a.txt", "alpha\n")
    make_junction(root / ".jarvis.local" / "index", outside)

    with pytest.raises(IndexLocationRefused):
        make_search().search(approved_grant(root), "alpha")

    _assert_nothing_written_outside(outside)


def test_a_rebuild_never_deletes_in_a_directory_the_index_directory_links_to(
    root, tmp_path
):
    outside = _outside_directory(tmp_path)
    (outside / "files.db").write_bytes(b"not sqlite but not ours either")
    make_junction(root / ".jarvis.local" / "index", outside)

    with pytest.raises(IndexLocationRefused):
        open_index(root, SHAPE)

    assert (outside / "files.db").read_bytes() == b"not sqlite but not ours either"


def test_a_local_directory_that_is_a_link_out_of_the_project_is_refused(root, tmp_path):
    outside = _outside_directory(tmp_path)
    for child in (root / ".jarvis.local").iterdir():
        child.rename(outside / child.name)
    (root / ".jarvis.local").rmdir()
    before = sorted(path.name for path in outside.iterdir())
    make_junction(root / ".jarvis.local", outside)

    with pytest.raises(IndexLocationRefused):
        open_index(root, SHAPE)

    assert sorted(path.name for path in outside.iterdir()) == before


def test_a_database_file_that_is_a_symlink_out_of_the_project_is_refused(
    root, tmp_path
):
    outside = _outside_directory(tmp_path)
    target = outside / "elsewhere.db"
    target.write_bytes(b"")
    (root / ".jarvis.local" / "index").mkdir()
    make_symlink(index_path(root), target)

    with pytest.raises(IndexLocationRefused):
        open_index(root, SHAPE)

    assert target.read_bytes() == b""


def test_an_index_directory_that_is_a_symlink_out_of_the_project_is_refused(
    root, tmp_path
):
    outside = _outside_directory(tmp_path)
    make_symlink(root / ".jarvis.local" / "index", outside)

    with pytest.raises(IndexLocationRefused):
        open_index(root, SHAPE)

    _assert_nothing_written_outside(outside)


# --- the sidecar files of the database stay inside the index directory --------

SIDECAR_NAMES = ("files.db-journal", "files.db-wal", "files.db-shm")


@pytest.mark.parametrize("sidecar", SIDECAR_NAMES)
def test_a_sidecar_that_is_a_junction_out_of_the_project_is_refused(
    root, tmp_path, sidecar
):
    outside = _outside_directory(tmp_path)
    with open_index(root, SHAPE):
        pass
    make_junction(index_path(root).with_name(sidecar), outside)

    with pytest.raises(IndexLocationRefused):
        open_index(root, SHAPE)

    _assert_nothing_written_outside(outside)


@pytest.mark.parametrize("sidecar", SIDECAR_NAMES)
def test_a_sidecar_that_is_a_symlink_to_a_file_outside_is_refused(
    root, tmp_path, sidecar
):
    outside = _outside_directory(tmp_path)
    target = outside / "elsewhere"
    target.write_bytes(b"")
    with open_index(root, SHAPE):
        pass
    make_symlink(index_path(root).with_name(sidecar), target)

    with pytest.raises(IndexLocationRefused):
        open_index(root, SHAPE)

    assert target.read_bytes() == b""


@pytest.mark.parametrize("sidecar", SIDECAR_NAMES)
def test_a_search_with_a_linked_sidecar_raises_and_writes_nothing(
    root, tmp_path, sidecar
):
    outside = _outside_directory(tmp_path)
    write_text(root, "a.txt", "alpha\n")
    make_search().search(approved_grant(root), "alpha")
    make_junction(index_path(root).with_name(sidecar), outside)

    with pytest.raises(IndexLocationRefused):
        make_search().search(approved_grant(root), "alpha")

    _assert_nothing_written_outside(outside)


@pytest.mark.parametrize("sidecar", SIDECAR_NAMES)
def test_discarding_never_deletes_through_a_linked_sidecar(root, tmp_path, sidecar):
    outside = _outside_directory(tmp_path)
    (outside / "keep.txt").write_bytes(b"not ours")
    with open_index(root, SHAPE):
        pass
    make_junction(index_path(root).with_name(sidecar), outside)

    with pytest.raises(IndexLocationRefused):
        discard_index(root)

    assert (outside / "keep.txt").read_bytes() == b"not ours"
    assert index_path(root).is_file()


def test_discarding_an_index_removes_the_sidecars_too(root):
    with open_index(root, SHAPE):
        pass
    for sidecar in SIDECAR_NAMES:
        index_path(root).with_name(sidecar).write_bytes(b"left over")

    discard_index(root)

    assert sorted(path.name for path in index_path(root).parent.iterdir()) == []


def test_a_rebuild_does_not_inherit_a_sidecar_of_the_discarded_database(root):
    index_path(root).parent.mkdir()
    index_path(root).write_bytes(b"not sqlite")
    leftover = index_path(root).with_name("files.db-journal")
    leftover.write_bytes(b"left over")

    with open_index(root, SHAPE) as store:
        assert store.stored_files() == {}

    assert not leftover.exists()


def _set_write_ahead_journal(root: Path) -> None:
    connection = sqlite3.connect(index_path(root))
    assert connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    connection.close()


def _journal_mode(root: Path) -> str:
    connection = sqlite3.connect(index_path(root))
    try:
        return str(connection.execute("PRAGMA journal_mode").fetchone()[0])
    finally:
        connection.close()


def test_an_index_left_in_write_ahead_mode_is_reopened_in_delete_mode(root):
    write_text(root, "a.txt", "alpha\n")
    make_search().search(approved_grant(root), "alpha")
    _set_write_ahead_journal(root)
    assert _journal_mode(root) == "wal"

    with open_index(root, SHAPE) as store:
        assert "a.txt" in store.stored_files()

    assert _journal_mode(root) == "delete"


def test_a_search_over_an_index_left_in_write_ahead_mode_keeps_working(root):
    write_text(root, "a.txt", "alpha\n")
    make_search().search(approved_grant(root), "alpha")
    _set_write_ahead_journal(root)

    assert search_paths(make_search(), approved_grant(root), "alpha") == ["a.txt"]
    assert _journal_mode(root) == "delete"


def test_an_index_whose_journal_mode_cannot_be_made_delete_is_rebuilt(
    root, monkeypatch
):
    write_text(root, "a.txt", "alpha\n")
    make_search().search(approved_grant(root), "alpha")
    modes = iter(["wal", "delete"])
    real_connect = sqlite3.connect

    class StubbornConnection(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.startswith("PRAGMA journal_mode"):
                return real_connect(":memory:").execute(f"SELECT '{next(modes)}'")
            return super().execute(sql, *args)

    monkeypatch.setattr(
        sqlite3,
        "connect",
        lambda *args, **kwargs: real_connect(
            *args, factory=StubbornConnection, **kwargs
        ),
    )

    with open_index(root, SHAPE) as store:
        assert store.stored_files() == {}


# --- the schema is proved exactly -------------------------------------------------


def test_a_search_table_that_is_an_ordinary_table_with_the_same_columns_is_rebuilt(
    root,
):
    _built_index_then_damaged(
        root,
        "DROP TABLE pieces_fts",
        "CREATE TABLE pieces_fts(body, name_terms, path_terms)",
    )

    assert search_paths(make_search(), approved_grant(root), "alpha") == ["a.txt"]


def test_a_files_table_that_is_a_view_over_a_well_shaped_table_is_rebuilt(root):
    _built_index_then_damaged(
        root,
        "ALTER TABLE files RENAME TO files_real",
        "CREATE VIEW files AS SELECT * FROM files_real",
    )

    assert search_paths(make_search(), approved_grant(root), "alpha") == ["a.txt"]


def test_a_files_table_without_constraints_and_with_a_null_identity_is_rebuilt(root):
    _built_index_then_damaged(
        root,
        "DROP TABLE files",
        "CREATE TABLE files(path, mtime_ns, size, identity, resolved_path, state,"
        " revision)",
        "INSERT INTO files VALUES ('a.txt', 1, 1, NULL, 'x', 'indexed', 'r')",
    )

    assert search_paths(make_search(), approved_grant(root), "alpha") == ["a.txt"]


def test_an_extra_object_in_the_database_makes_it_an_unknown_schema(root):
    _built_index_then_damaged(root, "CREATE TABLE leftovers(x)")

    assert search_paths(make_search(), approved_grant(root), "alpha") == ["a.txt"]
    connection = sqlite3.connect(index_path(root))
    names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
    connection.close()
    assert "leftovers" not in names


def test_a_missing_index_on_the_pieces_table_makes_it_an_unknown_schema(root):
    _built_index_then_damaged(root, "DROP INDEX pieces_by_path")

    assert search_paths(make_search(), approved_grant(root), "alpha") == ["a.txt"]
    connection = sqlite3.connect(index_path(root))
    names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
    connection.close()
    assert "pieces_by_path" in names


def test_a_healthy_index_is_kept_as_it_is(root):
    write_text(root, "a.txt", "alpha\n")
    make_search().search(approved_grant(root), "alpha")

    report = make_search().search(approved_grant(root), "alpha").refresh

    assert report.indexed == 0


# --- the safety net --------------------------------------------------------------


def test_a_failure_of_the_index_during_a_search_rebuilds_it_and_retries_once(
    root, monkeypatch
):
    write_text(root, "a.txt", "alpha\n")
    real_match = IndexStore.match
    failures = []

    def fail_once(self, match_query):
        if not failures:
            failures.append(1)
            raise sqlite3.OperationalError("disk I/O error")
        return real_match(self, match_query)

    monkeypatch.setattr(IndexStore, "match", fail_once)

    outcome = make_search().search(approved_grant(root), "alpha")

    assert [hit.path for hit in outcome.hits] == ["a.txt"]
    assert outcome.refresh.indexed == 1
    assert failures == [1]


def test_a_second_failure_of_the_index_is_not_retried_again(root, monkeypatch):
    write_text(root, "a.txt", "alpha\n")
    calls = []

    def always_fail(self, match_query):
        calls.append(1)
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(IndexStore, "match", always_fail)

    with pytest.raises(sqlite3.OperationalError):
        make_search().search(approved_grant(root), "alpha")

    assert len(calls) == 2


def test_the_rebuild_after_a_failure_never_deletes_through_a_link(root, tmp_path):
    outside = _outside_directory(tmp_path)
    (outside / "files.db").write_bytes(b"not ours")
    make_junction(root / ".jarvis.local" / "index", outside)

    with pytest.raises(IndexLocationRefused):
        discard_index(root)

    assert (outside / "files.db").read_bytes() == b"not ours"


def test_discarding_an_index_removes_the_database_and_nothing_else(root):
    write_text(root, "a.txt", "alpha\n")
    make_search().search(approved_grant(root), "alpha")
    write_text(root, ".jarvis.local/project-notes.txt", "keep me\n")

    discard_index(root)

    assert not index_path(root).exists()
    assert (root / ".jarvis.local" / "project-notes.txt").is_file()
