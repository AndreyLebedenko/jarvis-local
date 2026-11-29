"""Session project label projection and the search scope derived from it.

The raw source of a label is the `project` key of a session's `session.json`
(`journal/session_metadata.py`). This module keeps a disposable SQLite
projection of it, so a search can learn which sessions belong to a project
without opening every session directory. Like every projection it rebuilds
from the raw journal at startup and is cleared when a session is deleted.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from jarvis.journal.session_metadata import read_session_metadata

SESSION_PROJECT_DB_NAME = "session_projects.db"


@dataclass(frozen=True)
class SessionProjectLabeled:
    """Published once a session's label has been written to `session.json`."""

    session_id: str
    project_id: str


class SessionProjectRepository:
    """Maps every known session to its project id, or to NULL when unlabelled.

    Unlabelled sessions are stored too, so "the project plus unlabelled
    sessions" is one indexed query and never a scan of the journal."""

    def __init__(self, root: Path) -> None:
        self._root = root
        self._db_path = root / SESSION_PROJECT_DB_NAME

    @property
    def db_path(self) -> Path:
        return self._db_path

    def rebuild(self) -> None:
        rows = [
            (session_dir.name, read_session_metadata(session_dir).project)
            for session_dir in self._session_dirs()
        ]
        with self._writer(ensure_schema=False) as connection:
            connection.execute("DROP TABLE IF EXISTS session_projects")
            _create_schema(connection)
            connection.executemany(
                "INSERT INTO session_projects (session_id, project_id) VALUES (?, ?)",
                rows,
            )

    def note_session(self, session_id: str) -> None:
        """Records a session as known without touching a label it may carry."""
        with self._writer() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO session_projects (session_id) VALUES (?)",
                (session_id,),
            )

    def record_label(self, session_id: str, project_id: str) -> None:
        with self._writer() as connection:
            connection.execute(
                """
                INSERT INTO session_projects (session_id, project_id)
                VALUES (?, ?)
                ON CONFLICT(session_id) DO UPDATE SET project_id = excluded.project_id
                """,
                (session_id, project_id),
            )

    def delete_session(self, session_id: str) -> None:
        with self._writer() as connection:
            connection.execute(
                "DELETE FROM session_projects WHERE session_id = ?", (session_id,)
            )

    def project_of(self, session_id: str) -> str | None:
        rows = self._read(
            "SELECT project_id FROM session_projects WHERE session_id = ?",
            (session_id,),
        )
        if not rows or rows[0][0] is None:
            return None
        return str(rows[0][0])

    def session_ids_of_project_or_unlabelled(self, project_id: str) -> tuple[str, ...]:
        rows = self._read(
            """
            SELECT session_id FROM session_projects
            WHERE project_id = ? OR project_id IS NULL
            ORDER BY session_id
            """,
            (project_id,),
        )
        return tuple(str(row[0]) for row in rows)

    def _session_dirs(self) -> list[Path]:
        if not self._root.is_dir():
            return []
        return [path for path in self._root.iterdir() if path.is_dir()]

    @contextmanager
    def _writer(self, *, ensure_schema: bool = True) -> Iterator[sqlite3.Connection]:
        self._root.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._db_path)) as connection, connection:
            if ensure_schema:
                _create_schema(connection)
            yield connection

    def _read(self, sql: str, parameters: tuple[str, ...]) -> list[tuple[object, ...]]:
        if not self._db_path.exists():
            return []
        uri = f"file:{self._db_path.as_posix()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            if not _table_exists(connection):
                return []
            return connection.execute(sql, parameters).fetchall()


class SessionProjectScope:
    """Which sessions a search issued from the current session may look at."""

    def __init__(self, repository: SessionProjectRepository) -> None:
        self._repository = repository

    def session_ids_for(self, current_session_id: str | None) -> tuple[str, ...]:
        """The session ids a search is limited to, or () for no limit.

        Derived from the current session's own label on every call: a session
        labelled P sees P's sessions plus the unlabelled ones; an unlabelled
        session, or no session, is not limited. A labelled session is always
        part of its own result, so a limit is never empty (an empty tuple
        means "no limit" to every retrieval leg)."""
        if current_session_id is None:
            return ()
        project_id = self._repository.project_of(current_session_id)
        if project_id is None:
            return ()
        return self._repository.session_ids_of_project_or_unlabelled(project_id)


def _create_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS session_projects (
            session_id TEXT PRIMARY KEY,
            project_id TEXT
        )
        """
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS session_projects_project "
        "ON session_projects (project_id)"
    )


def _table_exists(connection: sqlite3.Connection) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'session_projects'"
    ).fetchone()
    return row is not None
