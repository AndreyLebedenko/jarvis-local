"""An SQL `IN` filter that stays valid for a very long value list.

SQLite caps the number of bound parameters per statement (32766 in current
builds, 999 in old ones). A project scope can name every session of a large
journal, so a long list is bound as one JSON array parameter instead of one
placeholder per value. A short list keeps plain placeholders.
"""

from __future__ import annotations

import json

JSON_ARRAY_THRESHOLD = 500


def append_in_filter(
    where_parts: list[str], column: str, values: tuple[str, ...]
) -> None:
    if not values:
        return
    if len(values) > JSON_ARRAY_THRESHOLD:
        where_parts.append(f"{column} IN (SELECT value FROM json_each(?))")
        return
    placeholders = ", ".join("?" for _ in values)
    where_parts.append(f"{column} IN ({placeholders})")


def in_filter_parameters(values: tuple[str, ...]) -> list[str]:
    if len(values) > JSON_ARRAY_THRESHOLD:
        return [json.dumps(list(values))]
    return list(values)
