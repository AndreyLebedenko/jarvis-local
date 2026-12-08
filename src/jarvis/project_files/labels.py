"""The label of a hit: `<name>:<first line of the piece>`."""

UNNAMED_PIECE_LABEL = "<module>"


def piece_label(name: str | None, start_line: int) -> str:
    """The number is what follows the last ':', so a name that contains one
    (a Markdown heading) stays unambiguous."""
    return f"{name or UNNAMED_PIECE_LABEL}:{start_line}"
