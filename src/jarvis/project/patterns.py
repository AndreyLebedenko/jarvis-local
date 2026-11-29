"""The pattern language of [scope].read, matched against '/'-separated paths
relative to the project root.

'*' matches any run of characters inside one segment, '?' exactly one
character, and a segment that is exactly '**' matches zero or more whole
segments. Matching is case-insensitive. Patterns are assumed to have passed
scope_validation.pattern_problem.
"""

import re
from functools import cache

_RECURSIVE = "**"


def matches_pattern(pattern: str, relative_path: str) -> bool:
    return len(pattern_segments(pattern)) in _reachable(pattern, relative_path)


def could_match_inside(pattern: str, directory: str) -> bool:
    """True when some path below the directory (at least one segment deeper)
    can match the pattern."""
    segments = pattern_segments(pattern)
    return any(index < len(segments) for index in _reachable(pattern, directory))


def pattern_segments(pattern: str) -> tuple[str, ...]:
    return tuple(pattern.split("/"))


def _reachable(pattern: str, relative_path: str) -> set[int]:
    """Pattern positions that remain after consuming every path segment."""
    segments = pattern_segments(pattern)
    positions = _skip_recursive(segments, {0})
    for name in relative_path.split("/"):
        positions = _skip_recursive(segments, _advance(segments, positions, name))
    return positions


def _advance(segments: tuple[str, ...], positions: set[int], name: str) -> set[int]:
    following: set[int] = set()
    for index in positions:
        if index >= len(segments):
            continue
        if segments[index] == _RECURSIVE:
            following.add(index)
        elif _segment_regex(segments[index]).fullmatch(name):
            following.add(index + 1)
    return following


def _skip_recursive(segments: tuple[str, ...], positions: set[int]) -> set[int]:
    """Adds the positions reached by letting '**' match no segment."""
    expanded = set(positions)
    for index in sorted(positions):
        while index < len(segments) and segments[index] == _RECURSIVE:
            index += 1
            expanded.add(index)
    return expanded


@cache
def _segment_regex(segment: str) -> re.Pattern[str]:
    parts = []
    for char in segment:
        if char == "*":
            parts.append("[^/]*")
        elif char == "?":
            parts.append("[^/]")
        else:
            parts.append(re.escape(char))
    return re.compile("".join(parts), re.IGNORECASE | re.DOTALL)
