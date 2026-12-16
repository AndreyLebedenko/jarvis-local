"""Piper-specific model loading, synthesis settings, and WAV encoding."""

import asyncio
import io
import wave
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from jarvis.audio.speech_emphasis import strip_emphasis, strip_stress_marks
from jarvis.audio.tts import LazyAsyncLoad
from jarvis.core.config import PiperTtsSettings, TtsSpeaker
from jarvis.core.runtime_paths import PiperPaths

if TYPE_CHECKING:
    # Type-only: piper stays a lazily-imported runtime dependency (see
    # load_piper_voice()/_load_voice() below). This import never executes.
    from piper.config import PiperConfig, SynthesisConfig


class LoadedPiperVoice(Protocol):
    config: "PiperConfig"

    def synthesize(
        self, text: str, synthesis_config: "SynthesisConfig", /
    ) -> object: ...


class VoiceLoader(Protocol):
    def __call__(
        self,
        *,
        model_path: Path,
        config_path: Path,
        use_cuda: bool,
        espeak_data_dir: Path | None,
        download_dir: Path | None,
    ) -> LoadedPiperVoice: ...


def require_existing_file(path: Path, description: str) -> Path:
    if not path.exists():
        raise FileNotFoundError(f"{description} does not exist: {path}")
    if not path.is_file():
        raise FileNotFoundError(f"{description} is not a file: {path}")
    return path


def resolve_piper_config(model_path: Path, config_path: Path | None) -> Path:
    if config_path is not None:
        return require_existing_file(config_path, "Piper config file")

    derived = Path(f"{model_path}.json")
    if derived.exists() and derived.is_file():
        return derived
    raise FileNotFoundError(
        f"No Piper config file was supplied and the default {derived} was not found."
    )


def load_piper_voice(
    *,
    model_path: Path,
    config_path: Path,
    use_cuda: bool,
    espeak_data_dir: Path | None,
    download_dir: Path | None,
):
    from piper.voice import PiperVoice

    kwargs = {
        "model_path": str(model_path),
        "config_path": str(config_path),
        "use_cuda": use_cuda,
    }
    if espeak_data_dir is not None:
        kwargs["espeak_data_dir"] = str(espeak_data_dir)
    if download_dir is not None:
        kwargs["download_dir"] = str(download_dir)
    return PiperVoice.load(**kwargs)


def piper_chunks_to_wav_bytes(chunks) -> bytes:
    chunk_list = list(chunks)
    if not chunk_list:
        raise RuntimeError("Piper returned no audio chunks")

    buffer = io.BytesIO()
    sample_rate: int | None = None
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        for chunk in chunk_list:
            current_sample_rate = int(chunk.sample_rate)
            if sample_rate is None:
                sample_rate = current_sample_rate
                wav_file.setframerate(sample_rate)
            elif current_sample_rate != sample_rate:
                raise RuntimeError(
                    f"Piper returned mixed sample rates: {sample_rate} and "
                    f"{current_sample_rate}"
                )
            wav_file.writeframes(chunk.audio_int16_array.tobytes())
    return buffer.getvalue()


class PiperEngine:
    def __init__(
        self,
        route: PiperTtsSettings,
        paths: PiperPaths,
        *,
        voice_loader: VoiceLoader = load_piper_voice,
    ) -> None:
        self._route = route
        self._paths = paths
        self._voice_loader = voice_loader
        self._load: LazyAsyncLoad[tuple[LoadedPiperVoice, SynthesisConfig]] = (
            LazyAsyncLoad(route.engine, route.model)
        )

    async def synthesize(
        self, text: str, language: str = "ru", *, speaker: TtsSpeaker | None = None
    ) -> bytes:
        del language
        voice, synthesis_config = await self._ensure_voice()
        if speaker is not None:
            if type(speaker) is not int:
                raise ValueError("Piper requires an integer speaker ID")
            if not 0 <= speaker < voice.config.num_speakers:
                raise ValueError(
                    f"Piper speaker ID {speaker} is unavailable in the model"
                )
            synthesis_config = replace(synthesis_config, speaker_id=speaker)
        spoken = strip_emphasis(strip_stress_marks(text))
        return await asyncio.to_thread(
            piper_chunks_to_wav_bytes, voice.synthesize(spoken, synthesis_config)
        )

    async def _ensure_voice(self) -> tuple[LoadedPiperVoice, "SynthesisConfig"]:
        return await self._load.get(lambda: asyncio.to_thread(self._load_voice))

    def _load_voice(self) -> tuple[LoadedPiperVoice, "SynthesisConfig"]:
        from piper.config import SynthesisConfig

        model_path = require_existing_file(self._paths.model, "Piper model file")
        config_path = resolve_piper_config(model_path, self._paths.config_path)
        voice = self._voice_loader(
            model_path=model_path,
            config_path=config_path,
            use_cuda=self._route.use_cuda,
            espeak_data_dir=self._paths.espeak_data_dir,
            download_dir=self._paths.download_dir,
        )
        synthesis_config = SynthesisConfig(
            speaker_id=self._route.speaker_id,
            length_scale=self._route.length_scale,
            noise_scale=self._route.noise_scale,
            noise_w_scale=self._route.noise_w_scale,
            normalize_audio=self._route.normalize_audio,
            volume=self._route.volume,
        )
        return voice, synthesis_config
