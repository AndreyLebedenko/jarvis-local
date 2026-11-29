from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from jarvis.project.deny_list import is_always_denied
from jarvis.project.grants import EffectiveGrant, GrantState
from jarvis.project.patterns import matches_pattern


class ReadRefusal(Enum):
    NOT_APPROVED = "project grant not in force"
    UNRESOLVABLE = "unresolvable path"
    OUTSIDE_ROOT = "outside the project root"
    NOT_A_FILE = "not a regular file"
    ALWAYS_DENIED = "always denied"
    NOT_MATCHED = "no approved pattern matches"


@dataclass(frozen=True)
class ReadDecision:
    """The answer to may_read. A refusal names the path and the reason. A
    consumer must read resolved, the link-followed file that was checked."""

    allowed: bool
    path: Path
    message: str
    refusal: ReadRefusal | None = None
    resolved: Path | None = None

    def __bool__(self) -> bool:
        # A plain `if may_read(...)` must not be true for a refusal.
        return self.allowed


def may_read(grant: EffectiveGrant, path: Path | str) -> ReadDecision:
    """Checks one file against the approved patterns after following every
    link. A relative path is relative to the project root, never to the
    working directory."""
    requested = Path(path)
    if grant.state is not GrantState.APPROVED:
        return _refuse(
            requested,
            ReadRefusal.NOT_APPROVED,
            f"the grant is {grant.state.value}",
        )
    resolved = _resolve(grant.root / requested)
    if resolved is None:
        return _refuse(requested, ReadRefusal.UNRESOLVABLE, "it cannot be resolved")
    if not resolved.is_relative_to(grant.root):
        return _refuse(
            requested,
            ReadRefusal.OUTSIDE_ROOT,
            f"it resolves to {resolved}, the project root is {grant.root}",
        )
    problem = _not_a_file_problem(resolved)
    if problem is not None:
        return _refuse(requested, ReadRefusal.NOT_A_FILE, problem)
    relative = "/".join(resolved.relative_to(grant.root).parts)
    if is_always_denied(relative):
        return _refuse(
            requested,
            ReadRefusal.ALWAYS_DENIED,
            f"'{relative}' is on the always-denied list",
        )
    if not any(matches_pattern(pattern, relative) for pattern in grant.approved.read):
        return _refuse(
            requested,
            ReadRefusal.NOT_MATCHED,
            f"'{relative}' matches none of the approved patterns",
        )
    return ReadDecision(True, requested, f"{requested}: allowed", resolved=resolved)


def _resolve(path: Path) -> Path | None:
    try:
        return path.resolve()
    except (OSError, RuntimeError, ValueError):
        return None


def _not_a_file_problem(resolved: Path) -> str | None:
    if resolved.is_file():
        return None
    if resolved.is_dir():
        return "it is a directory"
    if not resolved.exists():
        return "it does not exist"
    return "it is not a regular file"


def _refuse(path: Path, refusal: ReadRefusal, detail: str) -> ReadDecision:
    return ReadDecision(
        False, path, f"{path}: refused ({refusal.value}): {detail}", refusal
    )
