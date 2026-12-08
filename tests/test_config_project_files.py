import pytest

from jarvis.core.config import (
    ConfigError,
    ProjectFilesSettings,
    Settings,
    load_settings,
)


def _load(tmp_path, body: str) -> Settings:
    path = tmp_path / "config.toml"
    path.write_text(body, encoding="utf-8")
    return load_settings(path, ui_path=tmp_path / "no-such.ui.toml")


def test_the_defaults_are_the_documented_limits(tmp_path):
    settings = _load(tmp_path, "")

    assert settings.project_files == ProjectFilesSettings(
        max_read_chars=16000, max_file_bytes=1048576, max_piece_lines=60
    )


def test_the_keys_are_parsed(tmp_path):
    settings = _load(
        tmp_path,
        "[project_files]\n"
        "max_read_chars = 500\n"
        "max_file_bytes = 2048\n"
        "max_piece_lines = 10\n",
    )

    assert settings.project_files == ProjectFilesSettings(500, 2048, 10)


def test_a_key_left_out_keeps_its_default(tmp_path):
    settings = _load(tmp_path, "[project_files]\nmax_piece_lines = 10\n")

    assert settings.project_files.max_read_chars == 16000
    assert settings.project_files.max_piece_lines == 10


@pytest.mark.parametrize("key", ["max_read_chars", "max_file_bytes", "max_piece_lines"])
@pytest.mark.parametrize("value", ["0", "-5"])
def test_a_value_that_is_not_positive_is_refused_naming_the_key(tmp_path, key, value):
    with pytest.raises(ConfigError, match=rf"\[project_files\]\.{key} must be a pos"):
        _load(tmp_path, f"[project_files]\n{key} = {value}\n")


@pytest.mark.parametrize("value", ['"many"', "1.5", "true"])
def test_a_value_that_is_not_an_integer_is_refused(tmp_path, value):
    with pytest.raises(ConfigError, match=r"\[project_files\]\.max_read_chars must be"):
        _load(tmp_path, f"[project_files]\nmax_read_chars = {value}\n")


def test_an_unknown_key_is_refused(tmp_path):
    with pytest.raises(ConfigError, match=r"Unknown key\(s\) in \[project_files\]"):
        _load(tmp_path, "[project_files]\nmax_hits = 5\n")
