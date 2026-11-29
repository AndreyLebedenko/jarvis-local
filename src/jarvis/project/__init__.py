"""Project identity: a directory whose root holds .jarvis.local/project.toml.

Pure logic with no runtime wiring of its own: the MCP mode resolves a project
per request (jarvis.mcp_mode.project_binding). Stdlib only apart from app_home()
from jarvis.core.config.
"""

from jarvis.project.context import ProjectContext
from jarvis.project.creation import create_project
from jarvis.project.errors import ProjectError
from jarvis.project.loading import load_project
from jarvis.project.lookup import find_project
from jarvis.project.manifest import ProjectManifest

__all__ = [
    "ProjectContext",
    "ProjectError",
    "ProjectManifest",
    "create_project",
    "find_project",
    "load_project",
]
