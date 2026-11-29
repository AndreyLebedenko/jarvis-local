from dataclasses import dataclass

from jarvis.project.scope import RequestedScope


@dataclass(frozen=True)
class ScopeChanges:
    """How a request differs from an approved scope."""

    added_read: tuple[str, ...] = ()
    removed_read: tuple[str, ...] = ()
    added_tools: tuple[str, ...] = ()
    removed_tools: tuple[str, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not (
            self.added_read
            or self.removed_read
            or self.added_tools
            or self.removed_tools
        )


def scope_changes(approved: RequestedScope, requested: RequestedScope) -> ScopeChanges:
    return ScopeChanges(
        added_read=_missing(requested.read, approved.read),
        removed_read=_missing(approved.read, requested.read),
        added_tools=_missing(requested.tools, approved.tools),
        removed_tools=_missing(approved.tools, requested.tools),
    )


def _missing(wanted: tuple[str, ...], present: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(entry for entry in wanted if entry not in present)
