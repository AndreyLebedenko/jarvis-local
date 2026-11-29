from pathlib import Path

import pytest

from jarvis.project import load_project
from jarvis.project.__main__ import main


def test_init_creates_the_project_and_confirms_root_and_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["init", str(tmp_path)])

    out = capsys.readouterr()
    manifest = load_project(tmp_path)
    assert exit_code == 0
    assert out.err == ""
    assert out.out.count("\n") == 1
    assert str(tmp_path.resolve()) in out.out
    assert manifest.id in out.out
    assert manifest.name == tmp_path.name


def test_init_name_option_sets_the_display_name(tmp_path: Path) -> None:
    assert main(["init", str(tmp_path), "--name", "Display Name"]) == 0

    assert load_project(tmp_path).name == "Display Name"


def test_init_twice_fails_on_stderr_and_keeps_the_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["init", str(tmp_path)])
    first_id = load_project(tmp_path).id
    capsys.readouterr()

    exit_code = main(["init", str(tmp_path)])

    out = capsys.readouterr()
    assert exit_code != 0
    assert out.out == ""
    assert "already exists" in out.err
    assert load_project(tmp_path).id == first_id


def test_init_on_missing_directory_fails_and_creates_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    absent = tmp_path / "absent"

    exit_code = main(["init", str(absent)])

    out = capsys.readouterr()
    assert exit_code != 0
    assert "not an existing directory" in out.err
    assert not absent.exists()


def test_init_with_invalid_name_fails_on_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = main(["init", str(tmp_path), "--name", "  "])

    out = capsys.readouterr()
    assert exit_code != 0
    assert "project name must not be empty" in out.err
    assert not (tmp_path / ".jarvis.local").exists()


def test_missing_directory_argument_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as raised:
        main(["init"])

    assert raised.value.code == 2


def test_unknown_command_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as raised:
        main(["delete", "."])

    assert raised.value.code == 2
