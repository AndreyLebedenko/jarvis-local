"""Project identity: a directory whose root holds .jarvis.local/project.toml.

Pure logic with no runtime wiring; nothing in the application reads a project
yet. Stdlib only apart from app_home() from jarvis.core.config.
"""

from jarvis.project.creation import create_project
from jarvis.project.errors import ProjectError
from jarvis.project.loading import load_project
from jarvis.project.lookup import find_project
from jarvis.project.manifest import ProjectManifest

__all__ = [
    "ProjectError",
    "ProjectManifest",
    "create_project",
    "find_project",
    "load_project",
]
