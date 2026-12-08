"""One definition of a line, shared by indexing and reading, so a line number
means the same everywhere (and in `ast`, which counts only these breaks)."""

import re

_LINE_BREAK = re.compile(r"\r\n|\r|\n")


def split_lines(text: str) -> list[str]:
    """Lines without their breaks. A final break does not start another line;
    an empty text has no lines."""
    if not text:
        return []
    lines = _LINE_BREAK.split(text)
    if lines[-1] == "":
        lines.pop()
    return lines
