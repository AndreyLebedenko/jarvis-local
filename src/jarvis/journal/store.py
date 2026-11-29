from __future__ import annotations

import shutil
import threading
from dataclasses import dataclass, replace
from pathlib import Path

from jarvis.journal.events import (
    JournalEvent,
    JournalEventRecord,
    JournalEventRef,
    parse_journal_timestamp,
)
from jarvis.journal.session_metadata import (
    PROJECT_ALREADY_SET,
    PROJECT_SESSION_INVALID,
    SessionMetadata,
    SessionProjectError,
    normalize_session_project,
    normalize_session_title,
    read_session_metadata,
    write_session_metadata,
)

_EVENTS_FILE_NAME = "events.jsonl"


@dataclass(frozen=True)
class JournalReplay:
    records: list[JournalEventRecord]
    corrupt_lines: int

    @property
    def events(self) -> list[JournalEvent]:
        return [record.event for record in self.records]


@dataclass(frozen=True)
class JournalSessionSummary:
    session_id: str
    first_timestamp: str
    last_timestamp: str


@dataclass(frozen=True)
class JournalSessionUsage:
    session_id: str
    bytes: int


@dataclass(frozen=True)
class JournalUsage:
    total_bytes: int
    sessions: list[JournalSessionUsage]


class JournalStore:
    def __init__(self, root: Path) -> None:
        self._root = root
        self._next_event_positions: dict[str, int] = {}
        self._metadata_lock = threading.Lock()

    @property
    def root(self) -> Path:
        return self._root

    def append(self, event: JournalEvent) -> JournalEventRef:
        event_position = self._next_event_positions.get(event.session_id)
        if event_position is None:
            event_position = self._count_valid_events(event.session_id)
        session_dir = self._root / event.session_id
        session_dir.mkdir(parents=True, exist_ok=True)
        with (session_dir / _EVENTS_FILE_NAME).open("a", encoding="utf-8") as file:
            file.write(event.to_json_line())
            file.flush()
        reference = JournalEventRef(event.session_id, event_position)
        self._next_event_positions[event.session_id] = event_position + 1
        return reference

    def write_media(self, session_id: str, name: str, contents: bytes) -> None:
        media_path = self._root / session_id / name
        media_path.parent.mkdir(parents=True, exist_ok=True)
        media_path.write_bytes(contents)

    def media_path(self, session_id: str, name: str) -> Path:
        """Resolve a media file within its session directory, rejecting any
        name that escapes that directory (a `..`-bearing name stays under the
        store root but leaves the session, so guarding the root alone is not
        enough - see validate_relative_media_path's defense-in-depth note).
        Does not check existence - callers that must tolerate a missing file
        handle that themselves."""
        session_dir = (self._root.resolve() / session_id).resolve()
        candidate = (session_dir / name).resolve()
        candidate.relative_to(session_dir)
        return candidate

    def read_session(self, session_id: str) -> JournalReplay:
        events_file = self._root / session_id / _EVENTS_FILE_NAME
        if not events_file.exists():
            return JournalReplay(records=[], corrupt_lines=0)

        records: list[JournalEventRecord] = []
        corrupt_lines = 0
        with events_file.open("r", encoding="utf-8") as file:
            for line in file:
                try:
                    event = JournalEvent.from_json_line(line)
                    records.append(
                        JournalEventRecord(
                            reference=JournalEventRef(event.session_id, len(records)),
                            event=event,
                        )
                    )
                except (ValueError, TypeError):
                    corrupt_lines += 1
        return JournalReplay(records=records, corrupt_lines=corrupt_lines)

    def list_sessions(self) -> list[JournalSessionSummary]:
        summaries = []
        if not self._root.exists():
            return summaries

        for session_dir in self._root.iterdir():
            if not session_dir.is_dir():
                continue
            replay = self.read_session(session_dir.name)
            records = replay.records
            if not records:
                continue
            summaries.append(
                JournalSessionSummary(
                    session_id=session_dir.name,
                    first_timestamp=records[0].event.timestamp,
                    last_timestamp=records[-1].event.timestamp,
                )
            )
        return sorted(
            summaries,
            key=lambda summary: parse_journal_timestamp(summary.first_timestamp),
        )

    def usage(self) -> JournalUsage:
        summaries = self.list_sessions()
        sessions = [
            JournalSessionUsage(
                session_id=summary.session_id,
                bytes=self._directory_size_bytes(self._session_dir(summary.session_id)),
            )
            for summary in summaries
        ]
        return JournalUsage(
            total_bytes=sum(session.bytes for session in sessions),
            sessions=sessions,
        )

    def delete_session(self, session_id: str) -> None:
        with self._metadata_lock:
            session_dir = self._existing_session_dir(session_id)
            shutil.rmtree(session_dir)
            self._next_event_positions.pop(session_id, None)

    def read_session_metadata(self, session_id: str) -> SessionMetadata:
        with self._metadata_lock:
            return read_session_metadata(self._root / session_id)

    def rename_session(self, session_id: str, raw_title: object) -> str | None:
        """Sets the user title of an existing session; a blank title resets it.
        Returns the stored title. Raises SessionTitleError for a refused title
        and KeyError for an unknown session. Event records are never touched."""
        title = normalize_session_title(raw_title)
        with self._metadata_lock:
            session_dir = self._existing_session_dir(session_id)
            current = read_session_metadata(session_dir)
            if title == current.title:
                return title
            write_session_metadata(session_dir, replace(current, title=title))
        return title

    def label_session_project(self, session_id: str, project_id: str) -> bool:
        """Labels a session with its project, once. Returns whether the label
        was written: False when the session already carries this exact id.
        Raises SessionProjectError for an invalid project id, for a session id
        that is not a single directory name inside the journal root, or for a
        session that already carries a different project. The session may have
        no events yet: a label written ahead of the first event is how a
        session starts labelled. Event records are never touched."""
        project = normalize_session_project(project_id)
        with self._metadata_lock:
            session_dir = self._label_target_dir(session_id)
            current = read_session_metadata(session_dir)
            if current.project == project:
                return False
            if current.project is not None:
                raise SessionProjectError(PROJECT_ALREADY_SET)
            session_dir.mkdir(parents=True, exist_ok=True)
            write_session_metadata(session_dir, replace(current, project=project))
        return True

    def _label_target_dir(self, session_id: str) -> Path:
        root = self._root.resolve()
        candidate = (root / session_id).resolve()
        if candidate.parent != root:
            raise SessionProjectError(PROJECT_SESSION_INVALID)
        return candidate

    def _existing_session_dir(self, session_id: str) -> Path:
        real_session_ids = {summary.session_id for summary in self.list_sessions()}
        if session_id not in real_session_ids:
            raise KeyError(session_id)
        return self._session_dir(session_id)

    def _session_dir(self, session_id: str) -> Path:
        root = self._root.resolve()
        candidate = (root / session_id).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            raise KeyError(session_id) from None
        if not candidate.is_dir():
            raise KeyError(session_id)
        return candidate

    def _count_valid_events(self, session_id: str) -> int:
        return len(self.read_session(session_id).records)

    @staticmethod
    def _directory_size_bytes(session_dir: Path) -> int:
        total = 0
        for path in session_dir.rglob("*"):
            if path.is_file():
                total += path.stat().st_size
        return total
