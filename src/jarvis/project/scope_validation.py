import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

from jarvis.project.errors import ProjectError
from jarvis.project.scope import RequestedScope

MAX_PATTERN_CHARS = 260
MAX_PATTERNS = 200
MAX_TOOL_NAME_CHARS = 128
MAX_TOOLS = 100

_SCOPE_KEYS = ("read", "tools")
_FORBIDDEN_CATEGORIES = frozenset({"Cc", "Cs"})
_TOOL_NAME = re.compile(r"[A-Za-z0-9_.-]+")


def parse_scope(table: Any, path: Path) -> RequestedScope:
    """Validates the [scope] table of the project file at path (None when the
    file has no such table) and returns it normalized."""
    if table is None:
        return RequestedScope()
    if not isinstance(table, dict):
        raise ProjectError(f"{path}: key 'scope' must be a table")
    for key in table:
        if key not in _SCOPE_KEYS:
            raise ProjectError(f"{path}: unknown key 'scope.{key}'")
    return RequestedScope(
        read=_entries(table, "read", MAX_PATTERNS, pattern_problem, path),
        tools=_entries(table, "tools", MAX_TOOLS, tool_name_problem, path),
    )


def pattern_problem(value: str) -> str | None:
    if not value:
        return "must not be empty"
    if len(value) > MAX_PATTERN_CHARS:
        return f"must be at most {MAX_PATTERN_CHARS} characters"
    if _has_control_character(value):
        return "must not contain control characters"
    if "\\" in value:
        return "must not contain a backslash, use '/'"
    if ":" in value:
        return "must not contain ':' (no drive letters)"
    if value.startswith("/"):
        return "must be relative, not start with '/'"
    return _segments_problem(value.split("/"))


def tool_name_problem(value: str) -> str | None:
    if not value:
        return "must not be empty"
    if len(value) > MAX_TOOL_NAME_CHARS:
        return f"must be at most {MAX_TOOL_NAME_CHARS} characters"
    if not _TOOL_NAME.fullmatch(value):
        return "must contain only the characters A-Z a-z 0-9 _ . -"
    return None


def _segments_problem(segments: list[str]) -> str | None:
    for segment in segments:
        if not segment:
            return "must not have an empty segment (double or trailing '/')"
        if segment in (".", ".."):
            return f"must not have a '{segment}' segment"
        if "**" in segment and segment != "**":
            return "'**' must be a whole segment"
    return None


def _has_control_character(value: str) -> bool:
    return any(unicodedata.category(char) in _FORBIDDEN_CATEGORIES for char in value)


def _entries(
    table: dict[str, Any],
    key: str,
    limit: int,
    problem_of: Callable[[str], str | None],
    path: Path,
) -> tuple[str, ...]:
    if key not in table:
        return ()
    values = table[key]
    name = f"scope.{key}"
    if not isinstance(values, list):
        raise ProjectError(f"{path}: key '{name}' must be an array of strings")
    if len(values) > limit:
        raise ProjectError(
            f"{path}: key '{name}' has {len(values)} entries, "
            f"at most {limit} are allowed"
        )
    first_seen: dict[str, int] = {}
    for index, value in enumerate(values):
        entry = f"{name}[{index}]"
        if not isinstance(value, str):
            raise ProjectError(f"{path}: key '{entry}' must be a string")
        problem = problem_of(value)
        if problem is not None:
            raise ProjectError(f"{path}: key '{entry}' {problem}, got {value!r}")
        if value in first_seen:
            raise ProjectError(
                f"{path}: key '{entry}' repeats '{name}[{first_seen[value]}]', "
                f"got {value!r}"
            )
        first_seen[value] = index
    return tuple(sorted(first_seen))
