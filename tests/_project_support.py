from pathlib import Path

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
