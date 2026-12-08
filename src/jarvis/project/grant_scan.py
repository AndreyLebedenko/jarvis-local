"""What a request would cover in the project as it is now: files per pattern,
files the always-deny list removes, and links that lead outside the root.

Used by the grant command to show the owner what a yes would approve. Reads
are still decided one file at a time by read_check.may_read.
"""

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from jarvis.project.deny_list import is_always_denied
from jarvis.project.errors import ProjectError
from jarvis.project.patterns import could_match_inside, matches_pattern
from jarvis.project.scope import RequestedScope


@dataclass(frozen=True)
class LinkEscape:
    """A link under the root that a pattern reaches and that resolves outside
    the root. path is relative to the root, '/'-separated."""

    path: str
    target: str


@dataclass(frozen=True)
class ScopeScan:
    pattern_counts: dict[str, int]
    excluded: tuple[str, ...]
    escapes: tuple[LinkEscape, ...]


def scan_scope(root: Path, scope: RequestedScope) -> ScopeScan:
    """root must be canonical. Directory links are never entered; a file link
    inside the root counts as the file it points to."""
    walk = _Walk(root, scope)
    walk.run()
    files, escapes = walk.files, walk.escapes
    counts = dict.fromkeys(scope.read, 0)
    excluded = []
    for relative in sorted(files):
        matching = [p for p in scope.read if matches_pattern(p, relative)]
        if matching and is_always_denied(relative):
            excluded.append(relative)
        else:
            for pattern in matching:
                counts[pattern] += 1
    return ScopeScan(counts, tuple(excluded), tuple(escapes))


def list_scope_files(root: Path, scope: RequestedScope) -> list[str]:
    """The files below root that a scope covers now, sorted, relative and
    '/'-separated: matched by a pattern, not always denied, found by the same
    walk as scan_scope. A file link inside the root is listed as the file it
    points to. root must be canonical."""
    walk = _Walk(root, scope)
    walk.run()
    return sorted(
        relative
        for relative in walk.files
        if any(matches_pattern(pattern, relative) for pattern in scope.read)
        and not is_always_denied(relative)
    )


def is_link_entry(entry: os.DirEntry[str]) -> bool:
    """A symbolic link or any other Windows reparse point, junctions included
    (DirEntry.is_symlink is false for a junction before Python 3.12)."""
    if entry.is_symlink():
        return True
    attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    return bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


class _Walk:
    """One pass over the tree below root: the files that count, the links that
    escape, and the real directories still to enter."""

    def __init__(self, root: Path, scope: RequestedScope) -> None:
        self.root = root
        self.scope = scope
        self.files: set[str] = set()
        self.escapes: list[LinkEscape] = []
        self.pending: list[tuple[Path, tuple[str, ...]]] = [(root, ())]

    def run(self) -> None:
        while self.pending:
            directory, parts = self.pending.pop()
            for entry in _entries(directory):
                self._visit(entry, (*parts, entry.name))

    def _visit(self, entry: os.DirEntry[str], parts: tuple[str, ...]) -> None:
        if is_link_entry(entry):
            self._visit_link(entry, parts)
        elif entry.is_dir(follow_symlinks=False):
            self.pending.append((Path(entry.path), parts))
        elif entry.is_file(follow_symlinks=False):
            self.files.add("/".join(parts))

    def _visit_link(self, entry: os.DirEntry[str], parts: tuple[str, ...]) -> None:
        lexical = "/".join(parts)
        try:
            target = Path(entry.path).resolve()
        except (OSError, RuntimeError):
            self._escape_if_reached(entry, lexical, "cannot be resolved")
            return
        if target == Path(entry.path):
            self._visit_reparse_point(entry, parts)
        elif not target.is_relative_to(self.root):
            self._escape_if_reached(entry, lexical, str(target))
        elif target.is_file():
            self.files.add("/".join(target.relative_to(self.root).parts))

    def _visit_reparse_point(
        self, entry: os.DirEntry[str], parts: tuple[str, ...]
    ) -> None:
        """A reparse point that redirects nowhere, such as a cloud placeholder,
        is an ordinary file or directory."""
        if entry.is_dir():
            self.pending.append((Path(entry.path), parts))
        elif entry.is_file():
            self.files.add("/".join(parts))

    def _escape_if_reached(
        self, entry: os.DirEntry[str], lexical: str, target: str
    ) -> None:
        if _reaches(self.scope, lexical, entry.is_dir()):
            self.escapes.append(LinkEscape(lexical, target))


def _entries(directory: Path) -> list[os.DirEntry[str]]:
    try:
        with os.scandir(directory) as iterator:
            return sorted(iterator, key=lambda entry: entry.name)
    except OSError as error:
        raise ProjectError(f"{directory}: cannot be scanned: {error}") from None


def _reaches(scope: RequestedScope, lexical: str, is_directory: bool) -> bool:
    if is_directory:
        return any(could_match_inside(pattern, lexical) for pattern in scope.read)
    return any(matches_pattern(pattern, lexical) for pattern in scope.read)
