from dataclasses import dataclass
from pathlib import Path

from jarvis.project.context import ProjectContext
from jarvis.project.errors import ProjectError
from jarvis.project.grant_store_file import load_grant_store
from jarvis.project.grants import EffectiveGrant, effective_grant
from jarvis.project.loading import load_project


@dataclass(frozen=True)
class GrantReading:
    """One look at a project's approval. Exactly one of grant and problem is
    set: a project or store that cannot be read gives no grant, which the
    consumers treat as not approved."""

    grant: EffectiveGrant | None = None
    problem: str | None = None


def read_project_grant(project: ProjectContext, grants_file: Path) -> GrantReading:
    """Reads the project file and the grant store afresh, so a `grant`,
    `revoke` or manifest edit made after the process started is seen. The
    project is the one the process started in: a project file that now
    carries another id is a different project, not a grant for this one."""
    try:
        manifest = load_project(project.root)
        if manifest.id != project.id:
            raise ProjectError(
                f"{manifest.root}: project id is now {manifest.id}, "
                f"it was {project.id} when Jarvis started"
            )
        store = load_grant_store(grants_file)
    except ProjectError as problem:
        return GrantReading(problem=str(problem))
    return GrantReading(grant=effective_grant(manifest, store))
