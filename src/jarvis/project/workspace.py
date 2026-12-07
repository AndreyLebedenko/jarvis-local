from pathlib import Path

from jarvis.project.context import ProjectContext
from jarvis.project.errors import ProjectError
from jarvis.project.loading import load_project


def load_workspace(directory: str) -> ProjectContext:
    """The project a standalone run is given with --workspace: exactly that
    directory, never a parent. The error names the directory or file at
    fault and the problem, on one line."""
    if not directory.strip():
        raise ProjectError("the project directory is empty")
    try:
        manifest = load_project(Path(directory))
    except ProjectError as error:
        raise ProjectError(" ".join(str(error).split())) from None
    except (OSError, ValueError) as error:
        raise ProjectError(f"{directory!r}: cannot be used: {error}") from None
    return ProjectContext.from_manifest(manifest)
