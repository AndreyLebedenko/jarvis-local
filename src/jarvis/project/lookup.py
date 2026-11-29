from pathlib import Path

from jarvis.project.manifest import local_dir


def find_project(start: Path) -> Path | None:
    """The nearest directory at or above start that holds .jarvis.local/, or
    None. Returns only the root: validating it is load_project's job."""
    resolved = Path(start).resolve()
    for candidate in (resolved, *resolved.parents):
        if local_dir(candidate).is_dir():
            return candidate
    return None
