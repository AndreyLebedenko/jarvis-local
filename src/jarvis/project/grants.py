"""Whether a project's request is approved right now. Deny by default: only
APPROVED allows anything.

Tool rule: inside a project a tool is usable
only if it is globally enabled in the Control Center AND granted here; a grant
never turns on a tool that is off. The standalone `--workspace` run enforces it
for MCP tools (jarvis.tools.project_access).
"""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from jarvis.project.grant_store import GrantStore
from jarvis.project.manifest import ProjectManifest
from jarvis.project.scope import RequestedScope
from jarvis.project.scope_changes import ScopeChanges, scope_changes
from jarvis.project.scope_hash import request_hash


class GrantState(Enum):
    APPROVED = "approved"
    NOT_APPROVED = "not approved"
    CHANGED = "changed"
    MOVED = "moved"


@dataclass(frozen=True)
class EffectiveGrant:
    """The approval a project holds now. approved is the scope that is
    allowed: empty unless the state is APPROVED. When a record exists but does
    not apply, changes (CHANGED, MOVED) and approved_root (MOVED) say what
    differs from it."""

    state: GrantState
    project_id: str
    root: Path
    approved: RequestedScope = field(default_factory=RequestedScope)
    changes: ScopeChanges | None = None
    approved_root: Path | None = None


def effective_grant(manifest: ProjectManifest, store: GrantStore) -> EffectiveGrant:
    """MOVED takes precedence over CHANGED when both differ; both facts are
    still carried."""
    record = store.get(manifest.id)
    if record is None:
        return EffectiveGrant(GrantState.NOT_APPROVED, manifest.id, manifest.root)
    moved = record.root != manifest.root
    changed = record.request_hash != request_hash(manifest.requested_scope)
    if not (moved or changed):
        return EffectiveGrant(
            GrantState.APPROVED, manifest.id, manifest.root, approved=record.approved
        )
    return EffectiveGrant(
        GrantState.MOVED if moved else GrantState.CHANGED,
        manifest.id,
        manifest.root,
        changes=(
            scope_changes(record.approved, manifest.requested_scope)
            if changed
            else None
        ),
        approved_root=record.root if moved else None,
    )


def may_use_tool(grant: EffectiveGrant, name: str) -> bool:
    return grant.state is GrantState.APPROVED and name in grant.approved.tools
