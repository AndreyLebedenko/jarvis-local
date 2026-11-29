import os
from dataclasses import fields, replace
from pathlib import Path

import pytest

from jarvis.core import config as config_module
from jarvis.core.config import (
    ConfigError,
    JournalSettings,
    LoggingSettings,
    McpModeSettings,
    MemorySettings,
    PersonalProxySettings,
    PiperTtsSettings,
    Settings,
    SileroTtsSettings,
    SoundCueSettings,
    TtsSettings,
    app_home,
    load_settings,
    write_ui_config,
)
from jarvis.core.runtime_paths import runtime_paths

PIPER_ROUTE = PiperTtsSettings(
    model="voices/en.onnx",
    config_path="voices/en.onnx.json",
    espeak_data_dir="espeak",
    download_dir="downloads",
)


@pytest.fixture
def decoy_cwd(tmp_path, monkeypatch):
    cwd = tmp_path / "unrelated-cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    return cwd


def _settings_in(config_dir: Path, **sections) -> Settings:
    return replace(Settings(), config_dir=config_dir, **sections)


def test_app_home_is_the_checkout_that_holds_the_package():
    home = app_home()

    assert (home / "pyproject.toml").is_file()
    assert (home / "src" / "jarvis" / "core" / "config.py").is_file()


def test_settings_built_in_code_are_anchored_at_the_app_home():
    assert Settings().config_dir == app_home()


def test_loaded_settings_are_anchored_at_the_config_file_directory(tmp_path):
    config_file = tmp_path / "config.toml"
    config_file.write_text("", encoding="utf-8")

    assert load_settings(config_file).config_dir == tmp_path.resolve()


def test_default_load_reads_the_app_home_config_not_the_cwd(
    tmp_path, decoy_cwd, monkeypatch
):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.toml").write_text(
        '[backend]\nmodel = "from-home"\n', encoding="utf-8"
    )
    (decoy_cwd / "config.toml").write_text(
        '[backend]\nmodel = "from-cwd"\n', encoding="utf-8"
    )
    monkeypatch.setattr(config_module, "app_home", lambda: home)

    settings = load_settings()

    assert settings.backend.model == "from-home"
    assert settings.config_dir == home.resolve()


def test_relative_paths_resolve_against_the_config_directory(tmp_path, decoy_cwd):
    paths = runtime_paths(_settings_in(tmp_path))

    assert paths.ui_config_file == tmp_path / "config.ui.toml"
    assert paths.journal_root == tmp_path / "journal"
    assert paths.memory_root == tmp_path / "memory"
    assert paths.log_directory == tmp_path / "logs"
    assert paths.mcp_token_file == tmp_path / "mcp_mode.token"
    assert paths.project_grants_file == tmp_path / "project_grants.json"
    assert paths.personal_proxy_topics_file == (tmp_path / "personal_proxy_topics.txt")
    assert paths.personal_proxy_public_names_file == (
        tmp_path / "personal_proxy_public_names.txt"
    )


def test_every_sound_cue_resolves_against_the_config_directory(tmp_path, decoy_cwd):
    paths = runtime_paths(_settings_in(tmp_path))

    assert paths.sound_cues == {
        field.name: tmp_path / getattr(SoundCueSettings(), field.name)
        for field in fields(SoundCueSettings)
    }


def test_piper_route_paths_resolve_against_the_config_directory(tmp_path, decoy_cwd):
    tts = TtsSettings(languages={"ru": SileroTtsSettings(), "en": PIPER_ROUTE})

    paths = runtime_paths(_settings_in(tmp_path, tts=tts))

    assert set(paths.piper) == {"en"}
    assert paths.piper["en"].model == tmp_path / "voices" / "en.onnx"
    assert paths.piper["en"].config_path == tmp_path / "voices" / "en.onnx.json"
    assert paths.piper["en"].espeak_data_dir == tmp_path / "espeak"
    assert paths.piper["en"].download_dir == tmp_path / "downloads"


def test_unset_optional_piper_paths_stay_unset(tmp_path):
    route = PiperTtsSettings(model="en.onnx")
    tts = TtsSettings(languages={"ru": SileroTtsSettings(), "en": route})

    piper = runtime_paths(_settings_in(tmp_path, tts=tts)).piper["en"]

    assert piper.config_path is None
    assert piper.espeak_data_dir is None
    assert piper.download_dir is None


def test_absolute_paths_are_used_as_given(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    settings = _settings_in(
        tmp_path / "config-dir",
        journal=JournalSettings(root=str(elsewhere / "journal")),
        memory=MemorySettings(root=str(elsewhere / "memory")),
        logging=LoggingSettings(directory=str(elsewhere / "logs")),
        mcp_mode=McpModeSettings(token_file=str(elsewhere / "token")),
        personal_proxy=PersonalProxySettings(
            topics_file=str(elsewhere / "topics.txt"),
            public_names_file=str(elsewhere / "names.txt"),
        ),
        sound_cues=SoundCueSettings(listening=str(elsewhere / "listening.wav")),
    )

    paths = runtime_paths(settings)

    assert paths.journal_root == elsewhere / "journal"
    assert paths.memory_root == elsewhere / "memory"
    assert paths.log_directory == elsewhere / "logs"
    assert paths.mcp_token_file == elsewhere / "token"
    assert paths.personal_proxy_topics_file == elsewhere / "topics.txt"
    assert paths.personal_proxy_public_names_file == elsewhere / "names.txt"
    assert paths.sound_cues["listening"] == elsewhere / "listening.wav"


@pytest.mark.skipif(os.name != "nt", reason="Windows path semantics")
@pytest.mark.parametrize("ambiguous", ["C:journal", "\\journal"])
def test_an_ambiguous_windows_path_is_rejected_with_its_key(tmp_path, ambiguous):
    settings = _settings_in(tmp_path, journal=JournalSettings(root=ambiguous))

    with pytest.raises(ConfigError, match=r"\[journal\]\.root"):
        runtime_paths(settings)


@pytest.mark.skipif(os.name != "nt", reason="Windows path semantics")
def test_an_ambiguous_piper_path_names_its_route(tmp_path):
    route = PiperTtsSettings(model="C:en.onnx")
    tts = TtsSettings(languages={"ru": SileroTtsSettings(), "en": route})

    with pytest.raises(ConfigError, match=r"\[tts\.languages\.en\]\.model"):
        runtime_paths(_settings_in(tmp_path, tts=tts))


def test_saving_ui_settings_keeps_relative_paths_relative(tmp_path, decoy_cwd):
    config_file = tmp_path / "config.toml"
    config_file.write_text(
        "\n".join(
            [
                "[tts.languages.ru]",
                'engine = "silero"',
                "[tts.languages.en]",
                'engine = "piper"',
                'model = "voices/en.onnx"',
                'config_path = "voices/en.onnx.json"',
                "",
            ]
        ),
        encoding="utf-8",
    )
    settings = load_settings(config_file)
    ui_file = runtime_paths(settings).ui_config_file

    write_ui_config(
        ui_file,
        model=settings.backend.model,
        microphone_device="",
        tts_routes=settings.tts.languages,
    )

    saved = load_settings(config_file).tts.languages["en"]
    assert saved.model == "voices/en.onnx"
    assert saved.config_path == "voices/en.onnx.json"
    assert str(tmp_path) not in ui_file.read_text(encoding="utf-8")
