"""Project identity: a directory whose root holds .jarvis.local/project.toml.

Pure logic with no runtime wiring of its own: the MCP mode resolves a project
per request (jarvis.mcp_mode.project_binding) and the voice guide reads its
pronunciation file. Stdlib only apart from app_home() from jarvis.core.config
and the stress-mark rule of jarvis.audio.speech_emphasis.
"""

from jarvis.project.context import ProjectContext
from jarvis.project.creation import create_project
from jarvis.project.errors import ProjectError
from jarvis.project.loading import load_project
from jarvis.project.lookup import find_project
from jarvis.project.manifest import ProjectManifest
from jarvis.project.pronunciation import PronunciationDictionary, PronunciationError
from jarvis.project.pronunciation_loading import load_pronunciation

__all__ = [
    "ProjectContext",
    "ProjectError",
    "ProjectManifest",
    "PronunciationDictionary",
    "PronunciationError",
    "create_project",
    "find_project",
    "load_project",
    "load_pronunciation",
]
