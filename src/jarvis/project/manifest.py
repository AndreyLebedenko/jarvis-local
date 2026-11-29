import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from jarvis.project.scope import RequestedScope

LOCAL_DIR_NAME = ".jarvis.local"
MANIFEST_FILE_NAME = "project.toml"
IGNORE_FILE_NAME = ".gitignore"

_PROJECT_ID = re.compile(r"[0-9a-f]{32}")
_FORBIDDEN_NAME_CATEGORIES = frozenset({"Cc", "Cs"})


@dataclass(frozen=True)
class ProjectManifest:
    """A validated project. root is the canonical project directory (links
    resolved). requested_scope is only a request: it grants nothing."""

    root: Path
    id: str
    name: str
    requested_scope: RequestedScope = field(default_factory=RequestedScope)


def local_dir(root: Path) -> Path:
    return root / LOCAL_DIR_NAME


def manifest_file(root: Path) -> Path:
    return local_dir(root) / MANIFEST_FILE_NAME


def new_project_id() -> str:
    return uuid.uuid4().hex


def id_problem(value: str) -> str | None:
    if _PROJECT_ID.fullmatch(value):
        return None
    return "must be exactly 32 lowercase hex characters"


def name_problem(value: str) -> str | None:
    if not value.strip():
        return "must not be empty"
    if any(unicodedata.category(char) in _FORBIDDEN_NAME_CATEGORIES for char in value):
        return "must not contain control characters"
    return None
