"""Project identity: a directory whose root holds .jarvis.local/project.toml.

Pure logic (identity, the requested scope, the grant store and the checks
against it) with no runtime wiring of its own: the MCP mode resolves a project
per request (jarvis.mcp_mode.project_binding) and the voice guide reads its
pronunciation file; a standalone `--workspace` run holds one project context
for the process (jarvis.app_project). Stdlib only apart from app_home() from
jarvis.core.config and the stress-mark rule of jarvis.audio.speech_emphasis.
"""

from jarvis.project.context import ProjectContext
from jarvis.project.creation import create_project
from jarvis.project.errors import GrantStoreError, ProjectError
from jarvis.project.grant_store import GrantRecord, GrantStore, new_record
from jarvis.project.grant_store_file import (
    load_grant_store,
    save_grant_store,
    update_grant_store,
)
from jarvis.project.grants import (
    EffectiveGrant,
    GrantState,
    effective_grant,
    may_use_tool,
)
from jarvis.project.loading import load_project
from jarvis.project.lookup import find_project
from jarvis.project.manifest import ProjectManifest
from jarvis.project.pronunciation import PronunciationDictionary, PronunciationError
from jarvis.project.pronunciation_loading import load_pronunciation
from jarvis.project.read_check import ReadDecision, ReadRefusal, may_read
from jarvis.project.scope import RequestedScope
from jarvis.project.scope_hash import request_hash

__all__ = [
    "EffectiveGrant",
    "GrantRecord",
    "GrantState",
    "GrantStore",
    "GrantStoreError",
    "ProjectContext",
    "ProjectError",
    "ProjectManifest",
    "PronunciationDictionary",
    "PronunciationError",
    "ReadDecision",
    "ReadRefusal",
    "RequestedScope",
    "create_project",
    "effective_grant",
    "find_project",
    "load_grant_store",
    "load_project",
    "load_pronunciation",
    "may_read",
    "may_use_tool",
    "new_record",
    "request_hash",
    "save_grant_store",
    "update_grant_store",
]
