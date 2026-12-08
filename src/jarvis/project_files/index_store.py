"""The index database: a deletable cache, `.jarvis.local/index/files.db`.

Three parts: `index_metadata` (what the index was built with), `files` (one
row per file the refresh looked at, skipped files included) and `pieces` with
their FTS5 table. A database that is not SQLite, has another schema or was
built with other settings is deleted and built again, never repaired.
"""

import os
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType

from jarvis.project.manifest import LOCAL_DIR_NAME
from jarvis.project_files.file_content import FileState
from jarvis.project_files.fingerprint import Fingerprint
from jarvis.project_files.identifiers import normalized, split_identifier
from jarvis.project_files.piece import Piece

# Bump whenever piece cutting, identifier splitting or the stored shape changes.
INDEX_FORMAT_VERSION = 3
LOCAL_DIRECTORY_NAME = LOCAL_DIR_NAME
INDEX_DIRECTORY_NAME = "index"
INDEX_FILE_NAME = "files.db"
_SIDECAR_SUFFIXES = ("-journal", "-wal", "-shm")

_NAME_WEIGHT = 5.0
_PATH_WEIGHT = 3.0
_SNIPPET_TOKENS = 24


@dataclass(frozen=True)
class IndexShape:
    """What the index depends on: any change rebuilds it."""

    max_piece_lines: int
    max_file_bytes: int
    index_format_version: int = INDEX_FORMAT_VERSION

    def as_metadata(self) -> dict[str, str]:
        return {
            "index_format_version": str(self.index_format_version),
            "max_piece_lines": str(self.max_piece_lines),
            "max_file_bytes": str(self.max_file_bytes),
        }


@dataclass(frozen=True)
class StoredFile:
    fingerprint: Fingerprint
    state: FileState


@dataclass(frozen=True)
class MatchedPiece:
    path: str
    start_line: int
    end_line: int
    name: str | None
    revision: str
    score: float
    piece_id: int


class IndexLocationRefused(Exception):
    """The index would be written outside `<project>/.jarvis.local/index`."""


def index_path(project_root: Path) -> Path:
    return project_root / LOCAL_DIRECTORY_NAME / INDEX_DIRECTORY_NAME / INDEX_FILE_NAME


def open_index(project_root: Path, shape: IndexShape) -> "IndexStore":
    """Opens the project's index, building it when it is missing, corrupt, of
    another schema, or built with another shape. project_root must be
    canonical. Raises IndexLocationRefused, before anything is created, opened
    or deleted, when a link would send the index out of the project."""
    path = _checked_index_path(project_root)
    store = _open_existing(path, shape) if path.exists() else None
    if store is not None:
        return store
    _delete_database_files(path)
    return _create(path, shape)


def _checked_index_path(project_root: Path) -> Path:
    local = project_root / LOCAL_DIRECTORY_NAME
    directory = local / INDEX_DIRECTORY_NAME
    path = directory / INDEX_FILE_NAME
    _require_in_place(local)
    if os.path.lexists(directory):
        _require_in_place(directory)
    else:
        directory.mkdir()
    for database_file in _database_files(path):
        if os.path.lexists(database_file):
            _require_in_place(database_file)
    return path


def _database_files(path: Path) -> list[Path]:
    """The database and the sidecars SQLite writes next to it."""
    return [path, *(path.with_name(path.name + suffix) for suffix in _SIDECAR_SUFFIXES)]


def _delete_database_files(path: Path) -> None:
    for database_file in _database_files(path):
        database_file.unlink(missing_ok=True)


def _require_in_place(path: Path) -> None:
    if path.resolve() != path:
        raise IndexLocationRefused(
            f"{path} leads to {path.resolve()}, so the file index is not written there"
        )


def discard_index(project_root: Path) -> None:
    """Deletes the database and its sidecars, going through the same location
    check as open_index, so nothing is ever deleted through a link."""
    _delete_database_files(_checked_index_path(project_root))


class IndexStore:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def __enter__(self) -> "IndexStore":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._connection.close()

    def stored_files(self) -> dict[str, StoredFile]:
        rows = self._connection.execute(
            "SELECT path, mtime_ns, size, identity, resolved_path, state FROM files"
        )
        return {
            path: StoredFile(
                Fingerprint(mtime_ns, size, int(identity), resolved_path),
                FileState(state),
            )
            for path, mtime_ns, size, identity, resolved_path, state in rows
        }

    def replace_file(
        self,
        path: str,
        fingerprint: Fingerprint,
        state: FileState,
        pieces: Iterable[tuple[Piece, str]],
    ) -> None:
        """The file's row and pieces change together or not at all."""
        with self._transaction():
            self._delete_file(path)
            self._connection.execute(
                "INSERT INTO files(path, mtime_ns, size, identity, resolved_path,"
                " state, revision) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    path,
                    fingerprint.mtime_ns,
                    fingerprint.size,
                    str(fingerprint.identity),
                    fingerprint.resolved_path,
                    state.value,
                    fingerprint.revision,
                ),
            )
            for piece, text in pieces:
                self._insert_piece(path, piece, text)

    def remove_file(self, path: str) -> None:
        with self._transaction():
            self._delete_file(path)

    def match(self, match_query: str) -> list[MatchedPiece]:
        """Every piece the FTS5 query matches; a lower bm25 score is a better
        match."""
        rows = self._connection.execute(
            "SELECT pieces.id, pieces.path, pieces.start_line, pieces.end_line,"
            " pieces.name, files.revision,"
            f" bm25(pieces_fts, 1.0, {_NAME_WEIGHT}, {_PATH_WEIGHT})"
            " FROM pieces_fts"
            " JOIN pieces ON pieces.id = pieces_fts.rowid"
            " JOIN files ON files.path = pieces.path"
            " WHERE pieces_fts MATCH ?",
            (match_query,),
        )
        return [
            MatchedPiece(path, start, end, name, revision, score, piece_id)
            for piece_id, path, start, end, name, revision, score in rows
        ]

    def snippet(self, piece_id: int, match_query: str) -> str:
        row = self._connection.execute(
            f"SELECT snippet(pieces_fts, 0, '', '', '...', {_SNIPPET_TOKENS})"
            " FROM pieces_fts WHERE pieces_fts MATCH ? AND rowid = ?",
            (match_query, piece_id),
        ).fetchone()
        return "" if row is None else str(row[0])

    def _insert_piece(self, path: str, piece: Piece, text: str) -> None:
        cursor = self._connection.execute(
            "INSERT INTO pieces(path, start_line, end_line, name) VALUES (?, ?, ?, ?)",
            (path, piece.start_line, piece.end_line, piece.name),
        )
        self._connection.execute(
            "INSERT INTO pieces_fts(rowid, body, name_terms, path_terms)"
            " VALUES (?, ?, ?, ?)",
            (
                cursor.lastrowid,
                normalized(text),
                _searchable(piece.name or ""),
                _searchable(path),
            ),
        )

    def _delete_file(self, path: str) -> None:
        self._connection.execute(
            "DELETE FROM pieces_fts WHERE rowid IN"
            " (SELECT id FROM pieces WHERE path = ?)",
            (path,),
        )
        self._connection.execute("DELETE FROM pieces WHERE path = ?", (path,))
        self._connection.execute("DELETE FROM files WHERE path = ?", (path,))

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._connection.execute("ROLLBACK")
            raise
        self._connection.execute("COMMIT")


def _searchable(text: str) -> str:
    """The original text and its identifier parts, so `read_check.py` is found
    by `read_check.py`, `read` and `check` alike."""
    if not text:
        return ""
    return f"{normalized(text)} {' '.join(split_identifier(text))}"


def _connect(path: Path) -> sqlite3.Connection:
    """Rollback-journal mode is forced because WAL persists in the file and
    would make SQLite write `-wal` and `-shm` next to it, beyond the location
    check done before opening. DELETE, not MEMORY or OFF: the per-file
    transaction needs a journal to roll back."""
    connection = sqlite3.connect(path, isolation_level=None)
    try:
        row = connection.execute("PRAGMA journal_mode=DELETE").fetchone()
        if row is None or str(row[0]).lower() != "delete":
            raise sqlite3.OperationalError("the index cannot use a rollback journal")
    except BaseException:
        connection.close()
        raise
    return connection


def _open_existing(path: Path, shape: IndexShape) -> IndexStore | None:
    try:
        connection = _connect(path)
    except sqlite3.Error:
        return None
    try:
        if _is_built_for(connection, shape):
            return IndexStore(connection)
    except (sqlite3.Error, ValueError, TypeError, OverflowError):
        pass
    connection.close()
    return None


def _is_built_for(connection: sqlite3.Connection, shape: IndexShape) -> bool:
    """True when the database holds exactly the objects this code creates (same
    kind, name and definition, FTS5 shadow tables included), the metadata is
    the shape's and every stored row loads."""
    if _schema_of(connection) != _expected_schema():
        return False
    stored = dict(connection.execute("SELECT key, value FROM index_metadata"))
    if stored != shape.as_metadata():
        return False
    IndexStore(connection).stored_files()
    return True


def _schema_of(connection: sqlite3.Connection) -> set[tuple[str, str, str | None]]:
    return set(connection.execute("SELECT type, name, sql FROM sqlite_master"))


def _expected_schema() -> set[tuple[str, str, str | None]]:
    """What _create_schema makes, read back from a throwaway database, so the
    check never needs a list of the shadow tables FTS5 adds."""
    reference = sqlite3.connect(":memory:")
    try:
        _create_schema(reference)
        return _schema_of(reference)
    finally:
        reference.close()


def _create(path: Path, shape: IndexShape) -> IndexStore:
    connection = _connect(path)
    connection.execute("BEGIN IMMEDIATE")
    try:
        _create_schema(connection)
        connection.executemany(
            "INSERT INTO index_metadata(key, value) VALUES (?, ?)",
            shape.as_metadata().items(),
        )
    except BaseException:
        connection.execute("ROLLBACK")
        connection.close()
        raise
    connection.execute("COMMIT")
    return IndexStore(connection)


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        "CREATE TABLE index_metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    connection.execute(
        "CREATE TABLE files("
        " path TEXT PRIMARY KEY, mtime_ns INTEGER NOT NULL, size INTEGER NOT NULL,"
        " identity TEXT NOT NULL, resolved_path TEXT NOT NULL,"
        " state TEXT NOT NULL, revision TEXT NOT NULL)"
    )
    connection.execute(
        "CREATE TABLE pieces("
        " id INTEGER PRIMARY KEY, path TEXT NOT NULL, start_line INTEGER NOT NULL,"
        " end_line INTEGER NOT NULL, name TEXT)"
    )
    connection.execute("CREATE INDEX pieces_by_path ON pieces(path)")
    connection.execute(
        "CREATE VIRTUAL TABLE pieces_fts USING fts5("
        " body, name_terms, path_terms, tokenize = 'unicode61')"
    )
