import os
import uuid
from collections.abc import Callable
from pathlib import Path

from jarvis.project.errors import GrantStoreError
from jarvis.project.grant_store import (
    GrantStore,
    GrantStoreFormatError,
    parse_store,
    serialize_store,
)
from jarvis.project.grant_store_lock import (
    DEFAULT_LOCK_TIMEOUT_SECONDS,
    exclusive_lock,
    lock_file_for,
)


def load_grant_store(path: Path) -> GrantStore:
    """The store in the file at path. A missing file is an empty store; an
    unreadable or invalid one is a GrantStoreError, never an empty store."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return GrantStore()
    except (OSError, UnicodeDecodeError) as error:
        raise GrantStoreError(f"{path}: cannot be read: {error}") from None
    try:
        return parse_store(text)
    except GrantStoreFormatError as error:
        raise GrantStoreError(f"{path}: invalid grant store: {error}") from None


def save_grant_store(path: Path, store: GrantStore) -> None:
    """Writes the whole store through a temporary sibling and os.replace, so a
    reader sees the old file or the new one, never a partial write."""
    temporary = path.with_name(f"{path.name}.tmp-{uuid.uuid4().hex}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with temporary.open("w", encoding="utf-8", newline="\n") as file:
            file.write(serialize_store(store))
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except (OSError, UnicodeError) as error:
        temporary.unlink(missing_ok=True)
        raise GrantStoreError(f"{path}: cannot be written: {error}") from None


def update_grant_store(
    path: Path,
    change: Callable[[GrantStore], GrantStore],
    lock_timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS,
) -> GrantStore:
    """Reads the file, applies the change and writes the result while holding
    the store lock, so no other writer can slip in between the read and the
    write and have its update overwritten. Readers need no lock: a write is
    one os.replace."""
    with exclusive_lock(lock_file_for(path), lock_timeout_seconds):
        updated = change(load_grant_store(path))
        save_grant_store(path, updated)
    return updated
