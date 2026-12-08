"""Markdown cut into sections, one per heading."""

import re
from collections.abc import Sequence

from jarvis.project_files.piece import Piece

HEADING_PATH_SEPARATOR = " > "
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def markdown_pieces(lines: Sequence[str]) -> list[Piece]:
    """A heading line starts a piece that runs to the next heading of any
    level, named by the path of headings above it. Text before the first
    heading is an unnamed piece. A line inside a fenced code block is never a
    heading."""
    starts = _heading_starts(lines)
    if not starts:
        return [Piece(1, len(lines))] if lines else []
    boundaries = [(1, None)] if starts[0][0] > 1 else []
    boundaries.extend(starts)
    pieces = []
    for index, (start, name) in enumerate(boundaries):
        end = (
            boundaries[index + 1][0] - 1 if index + 1 < len(boundaries) else len(lines)
        )
        pieces.append(Piece(start, end, name))
    return pieces


def _heading_starts(lines: Sequence[str]) -> list[tuple[int, str]]:
    starts: list[tuple[int, str]] = []
    open_headings: list[tuple[int, str]] = []
    fence: str | None = None
    for number, line in enumerate(lines, start=1):
        fence = _fence_after(fence, line)
        if fence is not None or _FENCE.match(line):
            continue
        heading = _HEADING.match(line)
        if heading is None or not heading.group(2):
            continue
        level, title = len(heading.group(1)), heading.group(2)
        while open_headings and open_headings[-1][0] >= level:
            open_headings.pop()
        open_headings.append((level, title))
        starts.append(
            (number, HEADING_PATH_SEPARATOR.join(title for _, title in open_headings))
        )
    return starts


def _fence_after(fence: str | None, line: str) -> str | None:
    """The opening fence that is still open after this line, None outside a
    block. A closing fence is the same character, at least as long, followed
    by nothing but spaces."""
    match = _FENCE.match(line)
    if fence is None:
        return match.group(1) if match else None
    closes = (
        match is not None
        and match.group(1)[0] == fence[0]
        and len(match.group(1)) >= len(fence)
        and not match.group(2).strip()
    )
    return None if closes else fence
