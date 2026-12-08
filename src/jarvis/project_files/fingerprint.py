"""What is compared to decide that a file is the same file as before."""

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

REVISION_LENGTH = 16


@dataclass(frozen=True)
class Fingerprint:
    """mtime and size, the file identity (it changes when an editor saves by
    replacing the file) and the resolved path (it changes when a link is
    retargeted)."""

    mtime_ns: int
    size: int
    identity: int
    resolved_path: str

    @property
    def revision(self) -> str:
        """A short hash of the fingerprint: it names the state of the file a
        search or a read has seen."""
        text = f"{self.mtime_ns}|{self.size}|{self.identity}|{self.resolved_path}"
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:REVISION_LENGTH]


def take_fingerprint(resolved: Path) -> Fingerprint:
    """Raises OSError when the file cannot be examined now."""
    status = os.stat(resolved)
    return Fingerprint(status.st_mtime_ns, status.st_size, status.st_ino, str(resolved))
