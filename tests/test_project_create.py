import shutil
import tomllib
from pathlib import Path

import pytest
from _project_support import VALID_ID, write_manifest_text

from jarvis.core.config import app_home
from jarvis.project import ProjectError, create_project, load_project
from jarvis.project import creation as creation_module


def local_files(root: Path) -> set[str]:
    return {entry.name for entry in (root / ".jarvis.local").iterdir()}


def test_create_writes_manifest_and_self_ignoring_gitignore(tmp_path: Path) -> None:
    manifest = create_project(tmp_path)

    assert local_files(tmp_path) == {"project.toml", ".gitignore"}
    assert (tmp_path / ".jarvis.local" / ".gitignore").read_text(
        encoding="utf-8"
    ).strip() == "*"
    assert load_project(tmp_path) == manifest


def test_create_returns_fresh_32_hex_id_and_canonical_root(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()

    one = create_project(first)
    two = create_project(second)

    assert len(one.id) == 32
    assert set(one.id) <= set("0123456789abcdef")
    assert one.id != two.id
    assert one.root == first.resolve()


def test_default_name_is_the_directory_name(tmp_path: Path) -> None:
    project = tmp_path / "My Project"
    project.mkdir()

    assert create_project(project).name == "My Project"


def test_explicit_name_wins_over_directory_name(tmp_path: Path) -> None:
    assert create_project(tmp_path, name="Custom").name == "Custom"


@pytest.mark.parametrize(
    "name",
    [
        'say "hi"',
        "back\\slash",
        'mix \\" of both\\\\',
        "line # not a comment",
        "key = 'value'",
        "[table]",
        "Russian Джарвис",
        "emoji \U0001f600 outside the BMP",
        "tabs are not allowed but spaces  are",
        "   padded   ",
    ],
)
def test_awkward_names_round_trip_through_the_file(tmp_path: Path, name: str) -> None:
    created = create_project(tmp_path, name=name)

    loaded = load_project(tmp_path)

    assert loaded.name == name
    assert loaded == created
    manifest_text = (tmp_path / ".jarvis.local" / "project.toml").read_text(
        encoding="utf-8"
    )
    assert tomllib.loads(manifest_text) == {"project": {"id": created.id, "name": name}}


@pytest.mark.parametrize("name", ["", "   ", "a\nb", "a\tb", "a\x00b", "a\x7fb"])
def test_invalid_name_is_refused_and_nothing_is_created(
    tmp_path: Path, name: str
) -> None:
    with pytest.raises(ProjectError, match="project name must not"):
        create_project(tmp_path, name=name)

    assert not (tmp_path / ".jarvis.local").exists()


def test_filesystem_root_without_name_asks_for_a_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    drive_root = Path(tmp_path.anchor)
    monkeypatch.setattr(creation_module, "app_home", lambda: tmp_path / "elsewhere")

    with pytest.raises(ProjectError, match="project name must not be empty"):
        create_project(drive_root)

    assert not (drive_root / ".jarvis.local").exists()


def test_second_create_fails_and_keeps_the_existing_id(tmp_path: Path) -> None:
    first = create_project(tmp_path)
    manifest_file = tmp_path / ".jarvis.local" / "project.toml"
    before = manifest_file.read_bytes()

    with pytest.raises(ProjectError, match=r"\.jarvis\.local.*already exists"):
        create_project(tmp_path, name="Other")

    assert manifest_file.read_bytes() == before
    assert load_project(tmp_path).id == first.id


def test_existing_local_directory_without_manifest_is_never_adopted(
    tmp_path: Path,
) -> None:
    (tmp_path / ".jarvis.local").mkdir()

    with pytest.raises(ProjectError, match="already exists"):
        create_project(tmp_path)

    assert local_files(tmp_path) == set()


def test_existing_invalid_project_is_left_untouched(tmp_path: Path) -> None:
    path = write_manifest_text(tmp_path, f'[project]\nid = "{VALID_ID}"\n')
    before = path.read_bytes()

    with pytest.raises(ProjectError, match="already exists"):
        create_project(tmp_path)

    assert path.read_bytes() == before


def test_missing_target_is_refused_and_not_created(tmp_path: Path) -> None:
    absent = tmp_path / "absent"

    with pytest.raises(ProjectError, match="absent.*not an existing directory"):
        create_project(absent)

    assert not absent.exists()


def test_target_that_is_a_file_is_refused(tmp_path: Path) -> None:
    file_target = tmp_path / "a_file"
    file_target.write_text("x", encoding="utf-8")

    with pytest.raises(ProjectError, match="not an existing directory"):
        create_project(file_target)

    assert not (tmp_path / ".jarvis.local").exists()


@pytest.fixture
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = (tmp_path / "home").resolve()
    (home / "inner" / "deeper").mkdir(parents=True)
    monkeypatch.setattr(creation_module, "app_home", lambda: home)
    return home


@pytest.mark.parametrize("relative", [".", "inner", "inner/deeper"])
def test_target_inside_or_equal_to_the_app_home_is_refused(
    fake_home: Path, relative: str
) -> None:
    target = fake_home / relative

    with pytest.raises(ProjectError, match="inside the Jarvis installation"):
        create_project(target)

    assert not (target / ".jarvis.local").exists()


def test_dotdot_path_into_the_app_home_is_refused(
    fake_home: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()

    with pytest.raises(ProjectError, match="inside the Jarvis installation"):
        create_project(outside / ".." / "home" / "inner")

    assert not (fake_home / "inner" / ".jarvis.local").exists()


def test_sibling_with_the_same_name_prefix_as_the_app_home_is_allowed(
    fake_home: Path, tmp_path: Path
) -> None:
    sibling = tmp_path / "home-projects"
    sibling.mkdir()

    assert create_project(sibling).root == sibling.resolve()


def leftovers(root: Path) -> list[str]:
    return sorted(
        entry.name for entry in root.iterdir() if entry.name.startswith(".jarvis.local")
    )


def test_real_app_home_is_refused_and_nothing_is_created() -> None:
    home = app_home()
    names_before = {entry.name for entry in home.glob(".jarvis.local*")}

    try:
        with pytest.raises(ProjectError, match="inside the Jarvis installation"):
            create_project(home)

        assert {entry.name for entry in home.glob(".jarvis.local*")} == names_before
    finally:
        for stray in home.glob(".jarvis.local*"):
            if stray.name not in names_before:
                shutil.rmtree(stray, ignore_errors=True)


def test_success_leaves_only_the_project_directory(tmp_path: Path) -> None:
    create_project(tmp_path)

    assert leftovers(tmp_path) == [".jarvis.local"]


def test_crash_between_the_two_writes_leaves_no_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_write_text = Path.write_text
    calls: list[Path] = []

    def crash_on_second(self: Path, *args: object, **kwargs: object) -> int:
        calls.append(self)
        if len(calls) == 2:
            raise OSError("disk full")
        return real_write_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", crash_on_second)

    with pytest.raises(ProjectError, match=r"\.jarvis\.local.*disk full"):
        create_project(tmp_path)

    assert len(calls) == 2
    assert leftovers(tmp_path) == []


def test_failed_final_rename_leaves_no_trace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: Path, target: object) -> None:
        raise PermissionError("access denied")

    monkeypatch.setattr(Path, "rename", refuse)

    with pytest.raises(ProjectError, match="cannot be created.*access denied"):
        create_project(tmp_path)

    assert leftovers(tmp_path) == []


def test_project_appearing_during_creation_wins_and_is_left_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def rival_wins(self: Path, target: Path) -> None:
        raise FileExistsError(str(target))

    monkeypatch.setattr(Path, "rename", rival_wins)

    with pytest.raises(ProjectError, match="already exists.*left untouched"):
        create_project(tmp_path)

    assert leftovers(tmp_path) == []


def test_failed_staging_mkdir_is_reported_as_a_project_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: Path, *args: object, **kwargs: object) -> None:
        raise PermissionError("access denied")

    monkeypatch.setattr(Path, "mkdir", refuse)

    with pytest.raises(ProjectError, match="cannot be created.*access denied"):
        create_project(tmp_path)


def test_existing_local_path_that_is_a_file_is_refused_and_untouched(
    tmp_path: Path,
) -> None:
    occupant = tmp_path / ".jarvis.local"
    occupant.write_text("not a directory", encoding="utf-8")

    with pytest.raises(ProjectError, match="already exists.*left untouched"):
        create_project(tmp_path)

    assert occupant.read_text(encoding="utf-8") == "not a directory"
    assert leftovers(tmp_path) == [".jarvis.local"]


def test_existing_local_path_that_is_a_dangling_link_is_refused(
    tmp_path: Path,
) -> None:
    occupant = tmp_path / ".jarvis.local"
    try:
        occupant.symlink_to(tmp_path / "nowhere", target_is_directory=True)
    except OSError:
        pytest.skip("symbolic links are not permitted here")

    with pytest.raises(ProjectError, match="already exists.*left untouched"):
        create_project(tmp_path)

    assert occupant.is_symlink()
    assert leftovers(tmp_path) == [".jarvis.local"]
