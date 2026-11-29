from pathlib import Path

import pytest
from _project_support import VALID_ID, valid_manifest_text, write_manifest_text

from jarvis.project import ProjectError, ProjectManifest, load_project


def test_valid_project_loads_with_canonical_root(tmp_path: Path) -> None:
    write_manifest_text(tmp_path, valid_manifest_text())

    manifest = load_project(tmp_path)

    assert manifest == ProjectManifest(
        root=tmp_path.resolve(), id=VALID_ID, name="Demo"
    )


def test_loaded_root_is_the_resolved_target(tmp_path: Path) -> None:
    project = tmp_path / "real"
    project.mkdir()
    write_manifest_text(project, valid_manifest_text())
    detour = tmp_path / "detour"
    detour.mkdir()

    manifest = load_project(detour / ".." / "real")

    assert manifest.root == project.resolve()


def test_load_does_not_search_parent_directories(tmp_path: Path) -> None:
    write_manifest_text(tmp_path, valid_manifest_text())
    child = tmp_path / "child"
    child.mkdir()

    with pytest.raises(ProjectError, match=r"\.jarvis\.local"):
        load_project(child)


def test_missing_project_directory_is_named(tmp_path: Path) -> None:
    with pytest.raises(ProjectError, match=r"\.jarvis\.local.*missing"):
        load_project(tmp_path)


def test_missing_root_directory_is_named(tmp_path: Path) -> None:
    absent = tmp_path / "absent"

    with pytest.raises(ProjectError, match="absent.*not an existing directory"):
        load_project(absent)


def test_missing_manifest_file_is_named(tmp_path: Path) -> None:
    (tmp_path / ".jarvis.local").mkdir()

    with pytest.raises(ProjectError, match=r"project\.toml.*missing"):
        load_project(tmp_path)


def test_malformed_toml_is_reported_with_the_file(tmp_path: Path) -> None:
    write_manifest_text(tmp_path, "[project\nid = ")

    with pytest.raises(ProjectError, match=r"project\.toml.*malformed TOML"):
        load_project(tmp_path)


def test_manifest_that_is_not_utf8_is_reported_with_the_file(tmp_path: Path) -> None:
    path = write_manifest_text(tmp_path, "")
    path.write_bytes(b'[project]\nname = "\xff\xfe"\n')

    with pytest.raises(ProjectError, match=r"project\.toml.*cannot be read"):
        load_project(tmp_path)


def test_manifest_that_is_a_directory_is_reported_as_missing_file(
    tmp_path: Path,
) -> None:
    (tmp_path / ".jarvis.local" / "project.toml").mkdir(parents=True)

    with pytest.raises(ProjectError, match=r"project\.toml.*missing"):
        load_project(tmp_path)


def test_missing_project_table_is_named(tmp_path: Path) -> None:
    write_manifest_text(tmp_path, "")

    with pytest.raises(ProjectError, match=r"project\.toml.*missing table \[project\]"):
        load_project(tmp_path)


@pytest.mark.parametrize("missing_key", ["id", "name"])
def test_missing_key_is_named(tmp_path: Path, missing_key: str) -> None:
    kept = {"id": f'id = "{VALID_ID}"', "name": 'name = "Demo"'}
    del kept[missing_key]
    write_manifest_text(tmp_path, "[project]\n" + "\n".join(kept.values()) + "\n")

    with pytest.raises(ProjectError, match=f"missing key 'project.{missing_key}'"):
        load_project(tmp_path)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ('[project]\nid = 5\nname = "Demo"\n', "project.id"),
        (f'[project]\nid = "{VALID_ID}"\nname = true\n', "project.name"),
    ],
)
def test_non_string_values_are_rejected(tmp_path: Path, text: str, key: str) -> None:
    write_manifest_text(tmp_path, text)

    with pytest.raises(ProjectError, match=f"'{key}' must be a string"):
        load_project(tmp_path)


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "0123456789abcdef0123456789abcde",
        "0123456789abcdef0123456789abcdef0",
        "0123456789ABCDEF0123456789ABCDEF",
        "0123456789abcdef0123456789abcdeg",
        "01234567-89ab-cdef-0123-456789abcdef",
        "0123456789abcdef0123456789abcdef\\n",
    ],
)
def test_malformed_id_is_rejected_naming_the_key(tmp_path: Path, bad_id: str) -> None:
    write_manifest_text(tmp_path, valid_manifest_text(project_id=bad_id))

    with pytest.raises(ProjectError, match="'project.id' must be exactly 32 lowercase"):
        load_project(tmp_path)


@pytest.mark.parametrize(
    "bad_name_literal",
    ['""', '"   "', '"a\\u0000b"', '"a\\nb"', '"a\\tb"', '"a\\u007fb"', '"a\\u0085b"'],
)
def test_empty_or_control_name_is_rejected_naming_the_key(
    tmp_path: Path, bad_name_literal: str
) -> None:
    write_manifest_text(tmp_path, valid_manifest_text(name_literal=bad_name_literal))

    with pytest.raises(ProjectError, match="'project.name' must not"):
        load_project(tmp_path)


def test_unknown_key_in_project_table_is_named(tmp_path: Path) -> None:
    write_manifest_text(tmp_path, valid_manifest_text() + 'colour = "red"\n')

    with pytest.raises(ProjectError, match="unknown key 'project.colour'"):
        load_project(tmp_path)


def test_unknown_subtable_of_project_is_named(tmp_path: Path) -> None:
    write_manifest_text(tmp_path, valid_manifest_text() + "[project.scope]\nx = 1\n")

    with pytest.raises(ProjectError, match="unknown key 'project.scope'"):
        load_project(tmp_path)


@pytest.mark.parametrize(
    ("extra", "key"), [("[scope]\nx = 1\n", "scope"), ("top = 1\n", "top")]
)
def test_unknown_top_level_key_is_named(tmp_path: Path, extra: str, key: str) -> None:
    write_manifest_text(tmp_path, extra + valid_manifest_text())

    with pytest.raises(ProjectError, match=f"unknown key '{key}'"):
        load_project(tmp_path)
