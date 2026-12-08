"""Reading lines of one granted file."""

import logging
from dataclasses import dataclass
from pathlib import Path

from jarvis.core.config import ProjectFilesSettings
from jarvis.project import EffectiveGrant, may_read
from jarvis.project_files.file_content import (
    FileContent,
    FileNotRead,
    FileState,
    ReadFailure,
    read_consistently,
)
from jarvis.project_files.fingerprint import take_fingerprint
from jarvis.project_files.lines import split_lines

logger = logging.getLogger(__name__)

_NOT_READABLE_STATES = {
    FileState.SKIPPED_BINARY: "it is a binary file",
    FileState.SKIPPED_ENCODING: "it is not UTF-8 text",
}


class ReadRefused(Exception):
    """The read did not happen; the message is one sentence for the model."""


@dataclass(frozen=True)
class FileRead:
    """The lines read. start_line..end_line are the lines in text (end_line is
    start_line - 1 for an empty answer); next_line is the first line after
    them, None at the end of the file; note is set when the answer was cut at
    the character limit."""

    path: str
    revision: str
    start_line: int
    end_line: int
    total_lines: int
    next_line: int | None
    text: str
    note: str | None = None


class ProjectFileReader:
    def __init__(self, settings: ProjectFilesSettings) -> None:
        self._max_read_chars = settings.max_read_chars
        self._max_file_bytes = settings.max_file_bytes

    def read(
        self,
        grant: EffectiveGrant,
        path: str,
        start_line: int = 1,
        line_count: int | None = None,
        expected_revision: str | None = None,
    ) -> FileRead:
        """Raises ReadRefused. The file read is the decision's resolved path,
        and the revision returned belongs to the text returned."""
        resolved = _resolved_for_reading(grant, path)
        if expected_revision is not None:
            self._require_unchanged(path, resolved, expected_revision)
        content = self._consistent_content(path, resolved)
        revision = content.fingerprint.revision
        if expected_revision is not None and expected_revision != revision:
            raise ReadRefused(_not_read_reason(path, ReadFailure.CHANGING))
        self._require_readable(path, content)
        result = self._slice(
            path,
            _relative_path(grant, content),
            revision,
            content.text,
            start_line,
            line_count,
        )
        logger.info(
            "Project file read: project=%s path=%s lines=%d-%d",
            grant.project_id,
            result.path,
            result.start_line,
            result.end_line,
        )
        return result

    def _require_unchanged(
        self, path: str, resolved: Path, expected_revision: str
    ) -> None:
        """The file is neither read nor classified when it is not the file the
        search described."""
        try:
            current = take_fingerprint(resolved).revision
        except OSError:
            raise ReadRefused(_not_read_reason(path, ReadFailure.UNREADABLE)) from None
        if current != expected_revision:
            raise ReadRefused(
                f"'{path}' changed since the search that found it; search again "
                "to get its current lines and revision."
            )

    def _consistent_content(self, path: str, resolved: Path) -> FileContent:
        content = read_consistently(resolved, self._max_file_bytes)
        if isinstance(content, FileNotRead):
            raise ReadRefused(_not_read_reason(path, content.reason))
        return content

    def _require_readable(self, path: str, content: FileContent) -> None:
        if content.state is FileState.SKIPPED_SIZE:
            raise ReadRefused(
                f"'{path}' cannot be read: it is larger than {self._max_file_bytes} "
                "bytes."
            )
        if content.state in _NOT_READABLE_STATES:
            raise ReadRefused(
                f"'{path}' cannot be read: {_NOT_READABLE_STATES[content.state]}."
            )

    def _slice(
        self,
        asked_path: str,
        path: str,
        revision: str,
        text: str,
        start_line: int,
        line_count: int | None,
    ) -> FileRead:
        lines = split_lines(text)
        total = len(lines)
        if start_line > max(total, 1):
            raise ReadRefused(
                f"start_line {start_line} is past the end of '{asked_path}', which "
                f"has {total} lines."
            )
        wanted = lines[start_line - 1 :]
        if line_count is not None:
            wanted = wanted[:line_count]
        shown, note = _fit(wanted, start_line, total, self._max_read_chars)
        end_line = start_line + len(shown) - 1
        return FileRead(
            path=path,
            revision=revision,
            start_line=start_line,
            end_line=end_line,
            total_lines=total,
            next_line=end_line + 1 if end_line < total else None,
            text="\n".join(shown),
            note=note,
        )


def _fit(
    wanted: list[str], start_line: int, total: int, max_chars: int
) -> tuple[list[str], str | None]:
    """The leading lines that fit in max_chars. A first line that does not fit
    alone is cut, since nothing could be read otherwise."""
    shown: list[str] = []
    used = 0
    for line in wanted:
        cost = len(line) + (1 if shown else 0)
        if used + cost > max_chars:
            break
        shown.append(line)
        used += cost
    if len(shown) == len(wanted):
        return shown, None
    if not shown:
        return [wanted[0][:max_chars]], _overlong_line_note(
            start_line, total, max_chars
        )
    last = start_line + len(shown) - 1
    return shown, (
        f"Cut at the {max_chars} character limit after line {last}. "
        f"Continue with start_line={last + 1}."
    )


def _overlong_line_note(line: int, total: int, max_chars: int) -> str:
    note = (
        f"Line {line} is longer than the {max_chars} character limit and was "
        "cut; the rest of that line is not readable through this tool."
    )
    if line < total:
        note += f" Continue with start_line={line + 1}."
    return note


def _not_read_reason(path: str, failure: ReadFailure) -> str:
    if failure is ReadFailure.CHANGING:
        return f"'{path}' is changing right now; try again in a moment."
    return f"'{path}' cannot be read right now."


def _resolved_for_reading(grant: EffectiveGrant, path: str) -> Path:
    decision = may_read(grant, path)
    resolved = decision.resolved
    if not decision or resolved is None:
        reason = decision.refusal.value if decision.refusal else "refused"
        raise ReadRefused(f"'{path}' cannot be read: {reason}.")
    return resolved


def _relative_path(grant: EffectiveGrant, content: FileContent) -> str:
    return Path(content.fingerprint.resolved_path).relative_to(grant.root).as_posix()
