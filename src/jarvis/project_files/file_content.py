"""One consistent read of a file: fingerprint, read, fingerprint again."""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from jarvis.project_files.fingerprint import Fingerprint, take_fingerprint


class FileState(Enum):
    INDEXED = "indexed"
    SKIPPED_BINARY = "skipped_binary"
    SKIPPED_ENCODING = "skipped_encoding"
    SKIPPED_SIZE = "skipped_size"


class ReadFailure(Enum):
    CHANGING = "changing"
    UNREADABLE = "unreadable"


@dataclass(frozen=True)
class FileContent:
    """A file as read once. The fingerprint is the one both before and after
    the read, so the text and the revision belong together. The text is set
    only for an INDEXED state."""

    fingerprint: Fingerprint
    state: FileState
    text: str = ""


@dataclass(frozen=True)
class FileNotRead:
    reason: ReadFailure


def read_consistently(resolved: Path, max_file_bytes: int) -> FileContent | FileNotRead:
    """A file that changed while it was read, or that cannot be read, yields
    no content."""
    try:
        before = take_fingerprint(resolved)
        if before.size > max_file_bytes:
            return FileContent(before, FileState.SKIPPED_SIZE)
        data = _read_bytes(resolved, before.size)
        after = take_fingerprint(resolved)
    except OSError:
        return FileNotRead(ReadFailure.UNREADABLE)
    if before != after:
        return FileNotRead(ReadFailure.CHANGING)
    return _classified(before, data)


def _classified(fingerprint: Fingerprint, data: bytes) -> FileContent:
    if b"\0" in data:
        return FileContent(fingerprint, FileState.SKIPPED_BINARY)
    try:
        # utf-8-sig: a byte order mark is not text, and `ast` rejects it
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return FileContent(fingerprint, FileState.SKIPPED_ENCODING)
    return FileContent(fingerprint, FileState.INDEXED, text)


def _read_bytes(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        return stream.read(limit)
