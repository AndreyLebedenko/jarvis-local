"""Filesystem locations of one loaded configuration, resolved once.

A relative value resolves against `Settings.config_dir`, never against the
process working directory; an absolute value is used as given.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path

from jarvis.core.config import (
    DEFAULT_UI_CONFIG_PATH,
    ConfigError,
    PiperTtsSettings,
    Settings,
    SoundCueSettings,
)

PROJECT_GRANTS_FILE_NAME = "project_grants.json"


@dataclass(frozen=True)
class PiperPaths:
    model: Path
    config_path: Path | None
    espeak_data_dir: Path | None
    download_dir: Path | None


@dataclass(frozen=True)
class RuntimePaths:
    ui_config_file: Path
    journal_root: Path
    memory_root: Path
    log_directory: Path
    mcp_token_file: Path
    project_grants_file: Path
    personal_proxy_topics_file: Path
    personal_proxy_public_names_file: Path
    sound_cues: Mapping[str, Path]
    piper: Mapping[str, PiperPaths]


def resolve_path(root: Path, value: str, key: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    if path.anchor:
        raise ConfigError(f"{key} uses an ambiguous Windows path: {value!r}")
    return root / path


def piper_paths(root: Path, route: PiperTtsSettings, section: str) -> PiperPaths:
    def optional(name: str) -> Path | None:
        value = getattr(route, name)
        return None if value is None else resolve_path(root, value, f"{section}.{name}")

    return PiperPaths(
        model=resolve_path(root, route.model, f"{section}.model"),
        config_path=optional("config_path"),
        espeak_data_dir=optional("espeak_data_dir"),
        download_dir=optional("download_dir"),
    )


def runtime_paths(settings: Settings) -> RuntimePaths:
    root = settings.config_dir
    proxy = settings.personal_proxy
    return RuntimePaths(
        ui_config_file=root / DEFAULT_UI_CONFIG_PATH,
        journal_root=resolve_path(root, settings.journal.root, "[journal].root"),
        memory_root=resolve_path(root, settings.memory.root, "[memory].root"),
        log_directory=resolve_path(
            root, settings.logging.directory, "[logging].directory"
        ),
        mcp_token_file=resolve_path(
            root, settings.mcp_mode.token_file, "[mcp_mode].token_file"
        ),
        project_grants_file=root / PROJECT_GRANTS_FILE_NAME,
        personal_proxy_topics_file=resolve_path(
            root, proxy.topics_file, "[personal_proxy].topics_file"
        ),
        personal_proxy_public_names_file=resolve_path(
            root, proxy.public_names_file, "[personal_proxy].public_names_file"
        ),
        sound_cues={
            field.name: resolve_path(
                root,
                getattr(settings.sound_cues, field.name),
                f"[sound_cues].{field.name}",
            )
            for field in fields(SoundCueSettings)
        },
        piper={
            language: piper_paths(root, route, f"[tts.languages.{language}]")
            for language, route in settings.tts.languages.items()
            if isinstance(route, PiperTtsSettings)
        },
    )
