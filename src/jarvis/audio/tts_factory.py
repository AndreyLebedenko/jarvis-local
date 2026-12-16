"""Composition root for configured TTS engine routes."""

from collections.abc import Mapping
from typing import Protocol

from jarvis.audio.language_segments import DEFAULT_LANGUAGE, ENGLISH
from jarvis.audio.tts import BilingualTtsEngine, TtsEngine
from jarvis.audio.tts_piper import PiperEngine
from jarvis.audio.tts_silero import SileroEngine, is_known_single_speaker_silero_model
from jarvis.core.config import (
    ConfigError,
    PiperTtsSettings,
    SileroTtsSettings,
    TtsLanguageSettings,
    TtsSettings,
    TtsVoiceProfile,
)
from jarvis.core.runtime_paths import PiperPaths

_ROUTED_LANGUAGES = (DEFAULT_LANGUAGE, ENGLISH)


def validate_voice_profile_models(
    settings: TtsSettings, profiles: Mapping[str, TtsVoiceProfile]
) -> None:
    overridden_languages = {
        lang for profile in profiles.values() for lang in profile.speakers
    }
    for language in sorted(overridden_languages):
        route = settings.languages[language]
        if isinstance(
            route, SileroTtsSettings
        ) and is_known_single_speaker_silero_model(route):
            raise ConfigError(
                f"[mcp_mode.voice_profiles] cannot select a {language} speaker "
                f"with single-voice Silero JIT model {route.model!r}"
            )


class EngineBuilder(Protocol):
    def __call__(self, language: str, route: TtsLanguageSettings) -> TtsEngine: ...


def _build_silero(language: str, route: TtsLanguageSettings) -> TtsEngine:
    if not isinstance(route, SileroTtsSettings):
        raise TypeError("Silero builder requires SileroTtsSettings")
    return SileroEngine(route)


def default_engine_builders(
    piper_paths: Mapping[str, PiperPaths],
) -> dict[str, EngineBuilder]:
    def build_piper(language: str, route: TtsLanguageSettings) -> TtsEngine:
        if not isinstance(route, PiperTtsSettings):
            raise TypeError("Piper builder requires PiperTtsSettings")
        return PiperEngine(route, piper_paths[language])

    return {
        "silero": _build_silero,
        "piper": build_piper,
    }


def build_tts_engine(
    settings: TtsSettings,
    piper_paths: Mapping[str, PiperPaths],
    engine_builders: dict[str, EngineBuilder] | None = None,
) -> TtsEngine:
    if settings.languages == {DEFAULT_LANGUAGE: SileroTtsSettings()}:
        return SileroEngine(SileroTtsSettings())

    missing = [
        language for language in _ROUTED_LANGUAGES if language not in settings.languages
    ]
    if missing:
        raise ValueError(
            "Configured TTS language routes must cover "
            f"{', '.join(_ROUTED_LANGUAGES)}: charset segmentation emits all "
            f"of them regardless of configuration. Missing: {', '.join(missing)}. "
            "Add the missing [tts.languages.*] route or remove the section to "
            "use the Silero-only default."
        )

    builders = engine_builders or default_engine_builders(piper_paths)
    engines: dict[str, TtsEngine] = {}
    for language, route in settings.languages.items():
        try:
            builder = builders[route.engine]
        except KeyError as exc:
            available = ", ".join(sorted(builders))
            raise ValueError(
                f"Unsupported TTS engine for configured routing: {route.engine!r}. "
                f"Available builders: {available}"
            ) from exc
        engines[language] = builder(language, route)
    return BilingualTtsEngine(engines)
