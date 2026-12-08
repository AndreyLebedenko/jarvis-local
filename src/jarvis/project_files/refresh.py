"""Brings the index up to date with the files the current grant covers."""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from jarvis.project import EffectiveGrant, may_read
from jarvis.project.grant_scan import list_scope_files
from jarvis.project_files.file_content import (
    FileContent,
    FileNotRead,
    FileState,
    ReadFailure,
    read_consistently,
)
from jarvis.project_files.file_pieces import file_pieces
from jarvis.project_files.fingerprint import take_fingerprint
from jarvis.project_files.index_store import IndexShape, IndexStore

Clock = Callable[[], float]


@dataclass(frozen=True)
class RefreshReport:
    """What one refresh did. current maps the path of every file whose stored
    state is the state observed in this refresh to its revision; only such
    files may contribute hits."""

    current: dict[str, str] = field(default_factory=dict)
    checked: int = 0
    indexed: int = 0
    removed: int = 0
    skipped: int = 0
    unreadable: int = 0
    changing: int = 0
    walk_ms: int = 0
    index_ms: int = 0


def refresh_index(
    store: IndexStore,
    grant: EffectiveGrant,
    shape: IndexShape,
    clock: Clock = time.perf_counter,
) -> RefreshReport:
    """Each file is its own transaction, so an interruption leaves every file
    at its old or at its new state and the next refresh carries on. A file
    that changed while it was read, or cannot be read now, is not recorded."""
    started = clock()
    listed = list_scope_files(grant.root, grant.approved)
    walked = clock()
    refresh = _Refresh(store, grant, shape)
    refresh.run(listed)
    finished = clock()
    return RefreshReport(
        current=refresh.current,
        checked=len(listed),
        indexed=refresh.indexed,
        removed=refresh.removed,
        skipped=refresh.skipped,
        unreadable=refresh.unreadable,
        changing=refresh.changing,
        walk_ms=round((walked - started) * 1000),
        index_ms=round((finished - walked) * 1000),
    )


class _Refresh:
    def __init__(self, store: IndexStore, grant: EffectiveGrant, shape: IndexShape):
        self._store = store
        self._grant = grant
        self._shape = shape
        self._stored = store.stored_files()
        self.current: dict[str, str] = {}
        self.indexed = 0
        self.removed = 0
        self.skipped = 0
        self.unreadable = 0
        self.changing = 0

    def run(self, listed: list[str]) -> None:
        covered: set[str] = set()
        for relative in listed:
            decision = may_read(self._grant, relative)
            resolved = decision.resolved
            if not decision or resolved is None:
                continue
            covered.add(relative)
            self._refresh_file(relative, resolved)
        for relative in self._stored.keys() - covered:
            self._store.remove_file(relative)
            self.removed += 1

    def _refresh_file(self, relative: str, resolved: Path) -> None:
        try:
            observed = take_fingerprint(resolved)
        except OSError:
            self.unreadable += 1
            return
        previous = self._stored.get(relative)
        if previous is not None and previous.fingerprint == observed:
            self._note_current(relative, observed.revision, previous.state)
            return
        content = read_consistently(resolved, self._shape.max_file_bytes)
        if isinstance(content, FileNotRead):
            self._note_not_read(content)
            return
        self._record(relative, content)

    def _record(self, relative: str, content: FileContent) -> None:
        pieces = (
            file_pieces(relative, content.text, self._shape.max_piece_lines)
            if content.state is FileState.INDEXED
            else []
        )
        self._store.replace_file(relative, content.fingerprint, content.state, pieces)
        self.indexed += 1
        self._note_current(relative, content.fingerprint.revision, content.state)

    def _note_current(self, relative: str, revision: str, state: FileState) -> None:
        self.current[relative] = revision
        if state is not FileState.INDEXED:
            self.skipped += 1

    def _note_not_read(self, content: FileNotRead) -> None:
        if content.reason is ReadFailure.CHANGING:
            self.changing += 1
        else:
            self.unreadable += 1
