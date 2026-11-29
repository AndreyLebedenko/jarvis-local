"""The text the grant and status commands print."""

from jarvis.project.grant_scan import ScopeScan
from jarvis.project.grant_store import GrantRecord
from jarvis.project.grants import EffectiveGrant, GrantState
from jarvis.project.manifest import ProjectManifest
from jarvis.project.scope import RequestedScope
from jarvis.project.scope_changes import ScopeChanges

MAX_LISTED_FILES = 20


def identity_lines(manifest: ProjectManifest) -> list[str]:
    return [
        f"Project: {manifest.name}",
        f"Id: {manifest.id}",
        f"Root: {manifest.root}",
    ]


def request_lines(scope: RequestedScope, scan: ScopeScan) -> list[str]:
    lines = ["Read patterns:" if scope.read else "Read patterns: none"]
    for pattern in scope.read:
        count = scan.pattern_counts[pattern]
        lines.append(f"  {pattern}: {count} {_files(count)} now")
    if scan.excluded:
        lines.append(
            f"Excluded by the always-deny list: {len(scan.excluded)} "
            f"{_files(len(scan.excluded))}"
        )
        lines.extend(f"  {path}" for path in scan.excluded[:MAX_LISTED_FILES])
        hidden = len(scan.excluded) - MAX_LISTED_FILES
        if hidden > 0:
            lines.append(f"  ... and {hidden} more")
    lines.append(_tools_line(scope))
    return lines


def escape_lines(scan: ScopeScan) -> list[str]:
    lines = ["Refused: a pattern reaches outside the project root through a link:"]
    lines.extend(f"  {escape.path} -> {escape.target}" for escape in scan.escapes)
    return lines


def previous_approval_lines(record: GrantRecord, grant: EffectiveGrant) -> list[str]:
    """What the request or the project location did since the approval."""
    lines = [f"Previous approval: {record.approved_at}"]
    differences = state_problem_lines(grant)
    if not differences:
        return [*lines, "  the request and the root are unchanged"]
    return [*lines, *differences]


def status_lines(grant: EffectiveGrant, record: GrantRecord | None) -> list[str]:
    lines = [f"State: {grant.state.name}"]
    if grant.state is GrantState.APPROVED and record is not None:
        lines.append(f"Approved: {record.approved_at}")
        lines.append("Read patterns: " + (_joined(grant.approved.read) or "none"))
        lines.append(_tools_line(grant.approved))
        return lines
    return [*lines, *state_problem_lines(grant)]


def state_problem_lines(grant: EffectiveGrant) -> list[str]:
    """Why the grant does not apply, as facts."""
    lines = []
    if grant.state is GrantState.NOT_APPROVED:
        lines.append("  no approval is stored for this project id")
    if grant.approved_root is not None:
        lines.append(f"  approved at {grant.approved_root}, now at {grant.root}")
    if grant.changes is not None:
        lines.extend(_change_lines(grant.changes))
    return lines


def _change_lines(changes: ScopeChanges) -> list[str]:
    lines = ["  the request differs from the approved one:"]
    for label, entries in (
        ("read pattern added", changes.added_read),
        ("read pattern removed", changes.removed_read),
        ("tool added", changes.added_tools),
        ("tool removed", changes.removed_tools),
    ):
        lines.extend(f"    {label}: {entry}" for entry in entries)
    return lines


def _tools_line(scope: RequestedScope) -> str:
    return "Tools: " + (_joined(scope.tools) or "none")


def _joined(entries: tuple[str, ...]) -> str:
    return ", ".join(entries)


def _files(count: int) -> str:
    return "file" if count == 1 else "files"
