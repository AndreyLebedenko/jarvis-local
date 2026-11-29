"""The approvals the owner has given, as plain data and its JSON form.

One record per project id. A record binds the approval to the canonical
project root and to the hash of the request that was approved; reading and
writing the file is grant_store_file's job.
"""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from jarvis.project.manifest import id_problem
from jarvis.project.scope import RequestedScope
from jarvis.project.scope_hash import request_hash
from jarvis.project.scope_validation import (
    MAX_PATTERNS,
    MAX_TOOLS,
    pattern_problem,
    tool_name_problem,
)

STORE_FORMAT_VERSION = 1

_RECORD_KEYS = frozenset({"root", "request_hash", "read", "tools", "approved_at"})
_SHA256_HEX = re.compile(r"[0-9a-f]{64}")


class GrantStoreFormatError(Exception):
    """The stored document is not a valid grant store."""


@dataclass(frozen=True)
class GrantRecord:
    """An approval: the scope that was approved, for this project at this
    canonical root, together with the hash of the request it answered."""

    project_id: str
    root: Path
    request_hash: str
    approved: RequestedScope
    approved_at: str


@dataclass(frozen=True)
class GrantStore:
    records: Mapping[str, GrantRecord] = field(default_factory=dict)

    def get(self, project_id: str) -> GrantRecord | None:
        return self.records.get(project_id)

    def with_record(self, record: GrantRecord) -> "GrantStore":
        return GrantStore({**self.records, record.project_id: record})

    def without(self, project_id: str) -> "GrantStore":
        return GrantStore(
            {key: value for key, value in self.records.items() if key != project_id}
        )


def new_record(
    project_id: str, root: Path, approved: RequestedScope, approved_at: str
) -> GrantRecord:
    return GrantRecord(
        project_id=project_id,
        root=root,
        request_hash=request_hash(approved),
        approved=approved,
        approved_at=approved_at,
    )


def serialize_store(store: GrantStore) -> str:
    projects = {
        record.project_id: {
            "root": str(record.root),
            "request_hash": record.request_hash,
            "read": list(record.approved.read),
            "tools": list(record.approved.tools),
            "approved_at": record.approved_at,
        }
        for record in sorted(store.records.values(), key=lambda r: r.project_id)
    }
    document = {"version": STORE_FORMAT_VERSION, "projects": projects}
    return json.dumps(document, indent=2, ensure_ascii=False) + "\n"


def parse_store(text: str) -> GrantStore:
    """Strictly parses a stored document; raises GrantStoreFormatError."""
    try:
        document = json.loads(text)
    except json.JSONDecodeError as error:
        raise GrantStoreFormatError(f"malformed JSON: {error}") from None
    if not isinstance(document, dict) or set(document) != {"version", "projects"}:
        raise GrantStoreFormatError("expected an object with 'version' and 'projects'")
    if document["version"] != STORE_FORMAT_VERSION:
        raise GrantStoreFormatError(
            f"unsupported version {document['version']!r}, "
            f"expected {STORE_FORMAT_VERSION}"
        )
    projects = document["projects"]
    if not isinstance(projects, dict):
        raise GrantStoreFormatError("'projects' must be an object")
    return GrantStore(
        {key: _parse_record(key, value) for key, value in projects.items()}
    )


def _parse_record(project_id: str, value: Any) -> GrantRecord:
    where = f"project {project_id!r}"
    problem = id_problem(project_id)
    if problem is not None:
        raise GrantStoreFormatError(f"{where}: the id {problem}")
    if not isinstance(value, dict) or set(value) != _RECORD_KEYS:
        raise GrantStoreFormatError(
            f"{where}: expected exactly the keys {sorted(_RECORD_KEYS)}"
        )
    approved = RequestedScope(
        read=_strings(value["read"], "read", MAX_PATTERNS, pattern_problem, where),
        tools=_strings(value["tools"], "tools", MAX_TOOLS, tool_name_problem, where),
    )
    record = GrantRecord(
        project_id=project_id,
        root=_root(value["root"], where),
        request_hash=_hash(value["request_hash"], where),
        approved=approved,
        approved_at=_timestamp(value["approved_at"], where),
    )
    if record.request_hash != request_hash(approved):
        raise GrantStoreFormatError(
            f"{where}: 'request_hash' does not match the approved 'read' and 'tools'"
        )
    return record


def _strings(
    value: Any,
    key: str,
    limit: int,
    problem_of: Callable[[str], str | None],
    where: str,
) -> tuple[str, ...]:
    if not isinstance(value, list) or len(value) > limit:
        raise GrantStoreFormatError(
            f"{where}: '{key}' must be a list of at most {limit} strings"
        )
    for entry in value:
        problem = problem_of(entry) if isinstance(entry, str) else "must be a string"
        if problem is not None:
            raise GrantStoreFormatError(f"{where}: '{key}' entry {entry!r} {problem}")
    if value != sorted(set(value)):
        raise GrantStoreFormatError(
            f"{where}: '{key}' must be sorted and without repeats"
        )
    return tuple(value)


def _root(value: Any, where: str) -> Path:
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise GrantStoreFormatError(f"{where}: 'root' must be an absolute path")
    return Path(value)


def _hash(value: Any, where: str) -> str:
    if not isinstance(value, str) or not _SHA256_HEX.fullmatch(value):
        raise GrantStoreFormatError(
            f"{where}: 'request_hash' must be 64 lowercase hex characters"
        )
    return value


def _timestamp(value: Any, where: str) -> str:
    try:
        datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise GrantStoreFormatError(
            f"{where}: 'approved_at' must be an ISO 8601 time"
        ) from None
    return value
