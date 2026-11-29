import tomllib
from pathlib import Path
from typing import Any

from jarvis.project.errors import ProjectError
from jarvis.project.manifest import (
    ProjectManifest,
    id_problem,
    local_dir,
    manifest_file,
    name_problem,
)
from jarvis.project.scope_validation import parse_scope

_TOP_LEVEL_KEYS = ("project", "scope")
_PROJECT_KEYS = ("id", "name")


def load_project(root: Path) -> ProjectManifest:
    """Strictly load the project that lives exactly at root, never searching
    parent directories (see find_project for that)."""
    root = Path(root).resolve()
    path = _require_manifest_file(root)
    document = _read_document(path)
    project = _project_table(document, path)
    project_id = _string_key(project, "id", path)
    name = _string_key(project, "name", path)
    _require_valid(path, "project.id", project_id, id_problem(project_id))
    _require_valid(path, "project.name", name, name_problem(name))
    scope = parse_scope(document.get("scope"), path)
    return ProjectManifest(root=root, id=project_id, name=name, requested_scope=scope)


def _require_manifest_file(root: Path) -> Path:
    if not root.is_dir():
        raise ProjectError(f"{root}: not an existing directory")
    directory = local_dir(root)
    if not directory.is_dir():
        raise ProjectError(f"{directory}: not a Jarvis project, directory is missing")
    path = manifest_file(root)
    if not path.is_file():
        raise ProjectError(f"{path}: project file is missing")
    return path


def _read_document(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        raise ProjectError(f"{path}: malformed TOML: {error}") from None
    except (OSError, UnicodeDecodeError) as error:
        raise ProjectError(f"{path}: cannot be read: {error}") from None


def _project_table(document: dict[str, Any], path: Path) -> dict[str, Any]:
    for key in document:
        if key not in _TOP_LEVEL_KEYS:
            raise ProjectError(f"{path}: unknown key '{key}'")
    project = document.get("project")
    if not isinstance(project, dict):
        raise ProjectError(f"{path}: missing table [project]")
    for key in project:
        if key not in _PROJECT_KEYS:
            raise ProjectError(f"{path}: unknown key 'project.{key}'")
    return project


def _string_key(project: dict[str, Any], key: str, path: Path) -> str:
    if key not in project:
        raise ProjectError(f"{path}: missing key 'project.{key}'")
    value = project[key]
    if not isinstance(value, str):
        raise ProjectError(f"{path}: key 'project.{key}' must be a string")
    return value


def _require_valid(path: Path, key: str, value: str, problem: str | None) -> None:
    if problem is not None:
        raise ProjectError(f"{path}: key '{key}' {problem}, got {value!r}")
