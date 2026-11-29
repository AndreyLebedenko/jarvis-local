from dataclasses import dataclass


@dataclass(frozen=True)
class RequestedScope:
    """What a project asks for: file patterns Jarvis may read and names of the
    tools it may use. Both lists are sorted, so the order in the file does not
    matter. The same shape holds an approved scope."""

    read: tuple[str, ...] = ()
    tools: tuple[str, ...] = ()
