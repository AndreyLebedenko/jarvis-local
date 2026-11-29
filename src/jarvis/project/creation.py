import json
import os
import shutil
import uuid
from pathlib import Path

from jarvis.core.config import app_home
from jarvis.project.errors import ProjectError
from jarvis.project.manifest import (
    IGNORE_FILE_NAME,
    LOCAL_DIR_NAME,
    MANIFEST_FILE_NAME,
    ProjectManifest,
    local_dir,
    name_problem,
    new_project_id,
)


def create_project(target: Path, name: str | None = None) -> ProjectManifest:
    """Create .jarvis.local/ in an existing directory with a fresh id.

    Never touches an existing project, and leaves nothing behind on failure.
    """
    root = _require_creatable_root(Path(target))
    project_name = root.name if name is None else name
    problem = name_problem(project_name)
    if problem is not None:
        raise ProjectError(f"project name {problem}, got {project_name!r}")
    manifest = ProjectManifest(root=root, id=new_project_id(), name=project_name)
    _write_local_dir(manifest)
    return manifest


def _require_creatable_root(target: Path) -> Path:
    root = target.resolve()
    if not root.is_dir():
        raise ProjectError(f"{root}: not an existing directory")
    home = app_home()
    if root == home or home in root.parents:
        raise ProjectError(f"{root}: inside the Jarvis installation {home}")
    return root


def _write_local_dir(manifest: ProjectManifest) -> None:
    directory = local_dir(manifest.root)
    _refuse_existing(directory)
    staging = directory.with_name(f"{LOCAL_DIR_NAME}.tmp-{uuid.uuid4().hex}")
    try:
        staging.mkdir()
        _write_files(staging, manifest)
        staging.rename(directory)
    except FileExistsError:
        shutil.rmtree(staging, ignore_errors=True)
        raise _already_exists(directory) from None
    except OSError as error:
        shutil.rmtree(staging, ignore_errors=True)
        raise ProjectError(f"{directory}: cannot be created: {error}") from None


def _refuse_existing(directory: Path) -> None:
    # lexists also catches a dangling link; a rename alone would replace an
    # empty directory on POSIX.
    if os.path.lexists(directory):
        raise _already_exists(directory)


def _already_exists(directory: Path) -> ProjectError:
    return ProjectError(
        f"{directory}: already exists, the existing project is left untouched"
    )


def _write_files(directory: Path, manifest: ProjectManifest) -> None:
    (directory / IGNORE_FILE_NAME).write_text("*\n", encoding="utf-8")
    (directory / MANIFEST_FILE_NAME).write_text(
        _manifest_text(manifest), encoding="utf-8"
    )


def _manifest_text(manifest: ProjectManifest) -> str:
    # ensure_ascii=False: the default writes non-BMP characters as surrogate
    # pair escapes, which TOML rejects.
    return (
        "[project]\n"
        f"id = {json.dumps(manifest.id)}\n"
        f"name = {json.dumps(manifest.name, ensure_ascii=False)}\n"
    )
