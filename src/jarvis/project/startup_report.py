from dataclasses import dataclass

from jarvis.project.context import ProjectContext
from jarvis.project.grant_reading import GrantReading
from jarvis.project.grants import GrantState

_UNREADABLE = "unreadable"
_STATE_WORDS = {
    GrantState.APPROVED: "approved",
    GrantState.NOT_APPROVED: "not approved",
    GrantState.CHANGED: "changed since approval",
    GrantState.MOVED: "moved since approval",
}


@dataclass(frozen=True)
class StartupReport:
    """What a standalone run says about its project once, at start-up: the
    resolved facts, and a warning when the project has no usable approval."""

    summary: str
    warning: str | None


def grant_state_word(reading: GrantReading) -> str:
    if reading.grant is None:
        return _UNREADABLE
    return _STATE_WORDS[reading.grant.state]


def approve_command(project: ProjectContext) -> str:
    root = str(project.root)
    shown = f'"{root}"' if any(char.isspace() for char in root) else root
    return f"python -m jarvis.project grant {shown}"


def startup_report(project: ProjectContext, reading: GrantReading) -> StartupReport:
    state = grant_state_word(reading)
    summary = (
        f"Project {project.name!r} (id {project.id}) at {project.root}: grant {state}"
    )
    if reading.grant is not None and reading.grant.state is GrantState.APPROVED:
        return StartupReport(summary, None)
    cause = f": {reading.problem}" if reading.problem is not None else ""
    warning = (
        f"Project {project.name!r} at {project.root} has no approved grant "
        f"({state}{cause}); no MCP tool is offered inside it. "
        f"To approve it, run: {approve_command(project)}"
    )
    return StartupReport(summary, warning)
