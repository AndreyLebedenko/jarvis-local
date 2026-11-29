import hashlib
import json

from jarvis.project.scope import RequestedScope

REQUEST_FORMAT_VERSION = 1


def request_hash(scope: RequestedScope) -> str:
    """SHA-256 (hex) of the canonical form of the request: format version plus
    the sorted, de-duplicated patterns and tools. Order and repeats in the
    file do not change it; any added, removed, or edited entry does."""
    canonical = json.dumps(
        {
            "format": REQUEST_FORMAT_VERSION,
            "read": sorted(set(scope.read)),
            "tools": sorted(set(scope.tools)),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()
