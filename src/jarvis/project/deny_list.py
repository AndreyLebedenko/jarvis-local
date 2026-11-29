"""Files Jarvis never reads from a project, whatever a pattern or an approval
says. A fixed list, not configurable; matching is by name, case-insensitive."""

from jarvis.project.manifest import LOCAL_DIR_NAME
from jarvis.project.patterns import matches_pattern

DENIED_DIRECTORY_NAMES = (LOCAL_DIR_NAME, ".git")
DENIED_FILE_NAME_PATTERNS = (".env*", "*.pem", "*.key", "id_rsa*", "*.pfx")


def is_always_denied(relative_path: str) -> bool:
    """True when the '/'-separated path lies under a denied directory, at any
    depth, or its file name matches a denied name. A file called .git (the
    pointer a submodule or worktree has) counts as the directory."""
    segments = relative_path.split("/")
    folded = {segment.casefold() for segment in segments}
    if folded.intersection(DENIED_DIRECTORY_NAMES):
        return True
    return any(
        matches_pattern(pattern, segments[-1]) for pattern in DENIED_FILE_NAME_PATTERNS
    )
