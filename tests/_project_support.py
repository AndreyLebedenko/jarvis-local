import os
from pathlib import Path

import pytest

VALID_ID = "0123456789abcdef0123456789abcdef"


def write_manifest_text(root: Path, text: str) -> Path:
    local = root / ".jarvis.local"
    local.mkdir(exist_ok=True)
    path = local / "project.toml"
    path.write_text(text, encoding="utf-8")
    return path


def valid_manifest_text(
    project_id: str = VALID_ID, name_literal: str = '"Demo"'
) -> str:
    return f'[project]\nid = "{project_id}"\nname = {name_literal}\n'


def write_project(root: Path, scope_text: str = "") -> Path:
    write_manifest_text(root, valid_manifest_text() + scope_text)
    return root


def write_files(root: Path, *relative_paths: str) -> None:
    for relative in relative_paths:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("text", encoding="utf-8")


def make_symlink(link: Path, target: Path) -> None:
    """Skips the test when this environment may not create symbolic links."""
    try:
        os.symlink(target, link, target_is_directory=target.is_dir())
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"symbolic links cannot be created here: {error}")


def make_junction(link: Path, target: Path) -> None:
    """Skips the test where directory junctions do not exist (not Windows)."""
    if os.name != "nt":
        pytest.skip("directory junctions exist only on Windows")
    import _winapi

    _winapi.CreateJunction(str(target), str(link))
