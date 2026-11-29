"""An exclusive cross-process lock for the read-change-write of the grant store.

The lock is an operating-system byte-range lock on a dedicated lock file, not
the existence of that file: the system releases it when the holding process
dies, so a crash cannot leave a stale lock that blocks every later command.
The empty lock file itself may stay on disk.
"""

import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from jarvis.project.errors import GrantStoreError

DEFAULT_LOCK_TIMEOUT_SECONDS = 10.0
_POLL_SECONDS = 0.05

if sys.platform == "win32":
    import msvcrt

    def _try_lock(descriptor: int) -> bool:
        os.lseek(descriptor, 0, os.SEEK_SET)
        try:
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock(descriptor: int) -> None:
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _try_lock(descriptor: int) -> bool:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def _unlock(descriptor: int) -> None:
        fcntl.flock(descriptor, fcntl.LOCK_UN)


def lock_file_for(store_file: Path) -> Path:
    return store_file.with_name(f"{store_file.name}.lock")


@contextmanager
def exclusive_lock(
    lock_file: Path, timeout_seconds: float = DEFAULT_LOCK_TIMEOUT_SECONDS
) -> Iterator[None]:
    """Holds the lock for the duration of the block; waits up to
    timeout_seconds for another holder, then raises GrantStoreError naming the
    lock file."""
    try:
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(lock_file, os.O_RDWR | os.O_CREAT)
    except OSError as error:
        raise GrantStoreError(f"{lock_file}: cannot be opened: {error}") from None
    try:
        _acquire(descriptor, lock_file, timeout_seconds)
        try:
            yield
        finally:
            _unlock(descriptor)
    finally:
        os.close(descriptor)


def _acquire(descriptor: int, lock_file: Path, timeout_seconds: float) -> None:
    deadline = time.monotonic() + timeout_seconds
    while not _try_lock(descriptor):
        if time.monotonic() >= deadline:
            raise GrantStoreError(
                f"{lock_file}: another jarvis.project command holds the grant "
                f"store lock (waited {timeout_seconds:g} s)"
            )
        time.sleep(_POLL_SECONDS)
