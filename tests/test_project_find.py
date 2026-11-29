from pathlib import Path

from jarvis.project import create_project, find_project


def test_start_that_is_the_project_root_finds_itself(tmp_path: Path) -> None:
    create_project(tmp_path)

    assert find_project(tmp_path) == tmp_path.resolve()


def test_nested_directory_finds_the_enclosing_project(tmp_path: Path) -> None:
    create_project(tmp_path)
    nested = tmp_path / "a" / "b" / "c"
    nested.mkdir(parents=True)

    assert find_project(nested) == tmp_path.resolve()


def test_nearest_project_wins_over_an_outer_one(tmp_path: Path) -> None:
    create_project(tmp_path)
    inner = tmp_path / "inner"
    inner.mkdir()
    create_project(inner)
    below = inner / "src"
    below.mkdir()

    assert find_project(below) == inner.resolve()


def test_start_without_any_project_above_returns_none(tmp_path: Path) -> None:
    start = tmp_path / "plain"
    start.mkdir()

    assert find_project(start) is None


def test_start_that_does_not_exist_still_finds_the_enclosing_project(
    tmp_path: Path,
) -> None:
    create_project(tmp_path)

    assert find_project(tmp_path / "not" / "yet") == tmp_path.resolve()


def test_start_that_is_a_file_finds_the_enclosing_project(tmp_path: Path) -> None:
    create_project(tmp_path)
    file_start = tmp_path / "notes.txt"
    file_start.write_text("x", encoding="utf-8")

    assert find_project(file_start) == tmp_path.resolve()


def test_relative_dotdot_start_is_resolved_before_walking(tmp_path: Path) -> None:
    create_project(tmp_path)
    child = tmp_path / "child"
    child.mkdir()

    assert find_project(child / ".." / "child") == tmp_path.resolve()


def test_a_file_named_like_the_local_directory_is_not_a_project(
    tmp_path: Path,
) -> None:
    (tmp_path / ".jarvis.local").write_text("x", encoding="utf-8")

    assert find_project(tmp_path) is None


def test_lookup_returns_a_directory_even_when_the_manifest_is_invalid(
    tmp_path: Path,
) -> None:
    (tmp_path / ".jarvis.local").mkdir()

    assert find_project(tmp_path) == tmp_path.resolve()
