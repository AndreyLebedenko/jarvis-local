from dataclasses import dataclass
from pathlib import Path

from jarvis.project.manifest import ProjectManifest


@dataclass(frozen=True)
class ProjectContext:
    """The project a single request works in, passed along with that request.
    None stands for "no project" wherever a context is optional."""

    id: str
    name: str
    root: Path

    @classmethod
    def from_manifest(cls, manifest: ProjectManifest) -> "ProjectContext":
        return cls(id=manifest.id, name=manifest.name, root=manifest.root)
