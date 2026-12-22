"""Silero-specific TTS loading, preprocessing, and synthesis adapter."""

import asyncio
import logging
import os
import re
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Protocol
from xml.sax.saxutils import escape

import torch
from num2words import num2words

from jarvis.audio.speech_emphasis import (
    normalize_emphasis,
    strip_emphasis,
    strip_stress_marks,
)
from jarvis.audio.tts import LazyAsyncLoad
from jarvis.audio.utils import samples_to_wav_bytes
from jarvis.core.config import SileroTtsSettings, TtsSpeaker, app_home
from jarvis.project.pronunciation import PronunciationDictionary
from jarvis.project.pronunciation_loading import load_shared_pronunciation

if TYPE_CHECKING:
    from omegaconf import DictConfig

logger = logging.getLogger(__name__)

_MODELS_MANIFEST_FILENAME = "latest_silero_models.yml"
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_STRESS_BOUNDARY = re.compile(r"""((?<!\w)\w*\+[\w+]*|[.!?…]["'»“”’)\]}]*(?=\s))""")
_LATIN_RUN_RE = re.compile(r"[a-zA-Z]+")
_LATIN_DIGRAPHS = {"sh": "ш", "ch": "ч", "ck": "к", "ph": "ф", "qu": "кв", "th": "т"}
_LATIN_LETTERS = {
    "a": "а",
    "b": "б",
    "c": "к",
    "d": "д",
    "e": "е",
    "f": "ф",
    "g": "г",
    "h": "х",
    "i": "и",
    "j": "дж",
    "k": "к",
    "l": "л",
    "m": "м",
    "n": "н",
    "o": "о",
    "p": "п",
    "q": "к",
    "r": "р",
    "s": "с",
    "t": "т",
    "u": "у",
    "v": "в",
    "w": "в",
    "x": "кс",
    "y": "й",
    "z": "з",
}


class TtsModelNotCachedError(RuntimeError):
    pass


class LoadedSileroModel(Protocol):
    def synthesize(self, text: str, *, speaker: str | None = None) -> torch.Tensor: ...


class SileroModelLoader(Protocol):
    def __call__(self, route: SileroTtsSettings) -> LoadedSileroModel: ...


def _manifest_model_config(
    manifest_path: Path, route: SileroTtsSettings
) -> "DictConfig | None":
    from omegaconf import DictConfig, OmegaConf

    manifest = OmegaConf.load(manifest_path)
    try:
        entry = manifest.tts_models[route.language][route.model].latest
    except (AttributeError, KeyError, TypeError):
        return None
    return entry if isinstance(entry, DictConfig) else None


def is_known_single_speaker_silero_model(route: SileroTtsSettings) -> bool:
    """Identify JIT-only routes from local metadata without probing weights.

    Missing, unknown, or unreadable metadata leaves validation to lazy load.
    """
    from omegaconf.errors import GrammarParseError
    from yaml import YAMLError

    manifest_path = app_home() / _MODELS_MANIFEST_FILENAME
    try:
        if not manifest_path.is_file():
            return False
        config = _manifest_model_config(manifest_path, route)
        return (
            config is not None and not config.get("package") and bool(config.get("jit"))
        )
    except (OSError, ValueError, YAMLError, GrammarParseError) as error:
        # OmegaConf uses ValueError for invalid YAML document types and
        # interpolation resolution, and UTF-8 decoding can raise it too.
        logger.warning(
            "Silero manifest %s could not be read for MCP voice profiles (%s). "
            "Synthesis will check it again.",
            manifest_path,
            type(error).__name__,
        )
        return False


def ensure_model_cached(
    silero_module,
    route: SileroTtsSettings,
    repo_root: Path | None = None,
) -> None:
    """Reject a missing local model before Silero can download it."""
    repo_root = repo_root or app_home()
    repo_manifest = repo_root / _MODELS_MANIFEST_FILENAME
    if not repo_manifest.is_file():
        raise TtsModelNotCachedError(
            f"Silero model manifest is missing: {repo_manifest}. Run "
            "`python setup_tts_model.py` once "
            "(requires network) before starting the offline runtime."
        )

    model_config = _manifest_model_config(repo_manifest, route)
    if model_config is None:
        raise TtsModelNotCachedError(
            f"Silero model {route.model!r} for language {route.language!r} is "
            f"not present in {repo_manifest}"
        )
    model_url = model_config.get("package") or model_config.get("jit")
    if not model_url:
        raise TtsModelNotCachedError(
            f"Silero model {route.model!r} has no package or jit asset in "
            f"{repo_manifest}"
        )
    model_path = Path(silero_module.__file__).parent / "model" / Path(model_url).name
    if not model_path.is_file():
        raise TtsModelNotCachedError(
            f"Silero TTS model not cached: {model_path}. Run "
            f"`python setup_tts_model.py --language {route.language} "
            f"--model {route.model}` once (requires network) before starting "
            "the offline runtime."
        )


def normalize_numbers(text: str) -> str:
    """Convert numeric runs to Russian words for models without digits."""

    def replace(match: re.Match) -> str:
        token = match.group().replace(",", ".")
        value = float(token) if "." in token else int(token)
        return num2words(value, lang="ru")

    return _NUMBER_RE.sub(replace, text)


def transliterate_latin(text: str) -> str:
    """Best-effort phonetic transliteration for Russian-only models."""

    def replace(match: re.Match) -> str:
        word = match.group().lower()
        pieces = []
        i = 0
        while i < len(word):
            digraph = word[i : i + 2]
            if digraph in _LATIN_DIGRAPHS:
                pieces.append(_LATIN_DIGRAPHS[digraph])
                i += 2
                continue
            pieces.append(_LATIN_LETTERS.get(word[i], word[i]))
            i += 1
        return "".join(pieces)

    return _LATIN_RUN_RE.sub(replace, text)


class PackageSileroModel:
    def __init__(self, model, route: SileroTtsSettings) -> None:
        self._model = model
        self._route = route

    def synthesize(self, text: str, *, speaker: str | None = None):
        selected = self._route.speaker if speaker is None else speaker
        kwargs = {"speaker": selected, "sample_rate": self._route.sample_rate}
        if self._route.model == "v5_6_ru" and selected == "xenia":
            kwargs["ssml_text"] = (
                f'<speak><prosody rate="105%">{escape(text)}</prosody></speak>'
            )
        else:
            kwargs["text"] = text
        if self._route.put_accent is not None:
            kwargs["put_accent"] = self._route.put_accent
        if self._route.put_yo is not None:
            kwargs["put_yo"] = self._route.put_yo
        return self._model.apply_tts(**kwargs)


class JitSileroModel:
    def __init__(
        self,
        model,
        symbols: str,
        native_sample_rate: int,
        apply_tts: Callable,
        route: SileroTtsSettings,
    ) -> None:
        if route.sample_rate != native_sample_rate:
            raise ValueError(
                f"Silero JIT model {route.model!r} requires sample_rate "
                f"{native_sample_rate}, got {route.sample_rate}"
            )
        self._model = model
        self._symbols = symbols
        self._sample_rate = native_sample_rate
        self._apply_tts = apply_tts

    def synthesize(self, text: str, *, speaker: str | None = None):
        if speaker is not None:
            raise ValueError("Silero JIT models use a single voice")
        import torch

        audios = self._apply_tts(
            texts=[text],
            model=self._model,
            sample_rate=self._sample_rate,
            symbols=self._symbols,
            device=torch.device("cpu"),
        )
        if not audios:
            raise RuntimeError("Silero returned no audio")
        return audios[0]


_working_directory_lock = threading.Lock()


@contextmanager
def _working_directory(path: Path) -> Iterator[None]:
    """Scoped on purpose: silero_tts() offers no manifest path and reads
    `latest_silero_models.yml` from the working directory, so the change is
    confined to that one call and serialized; a process-wide chdir would
    hide any cwd-relative path that escaped the resolution contract."""
    with _working_directory_lock:
        previous = Path.cwd()
        os.chdir(path)
        try:
            yield
        finally:
            os.chdir(previous)


def load_silero_model(route: SileroTtsSettings) -> LoadedSileroModel:
    import silero

    ensure_model_cached(silero, route)
    with _working_directory(app_home()):
        loaded = silero.silero_tts(language=route.language, speaker=route.model)
    if len(loaded) == 2:
        model, _metadata = loaded
        return PackageSileroModel(model, route)
    if len(loaded) == 5:
        model, symbols, native_sample_rate, _example, apply_tts = loaded
        return JitSileroModel(model, symbols, native_sample_rate, apply_tts, route)
    raise RuntimeError(
        f"Silero returned an unsupported loader result for {route.model!r}"
    )


def _apply_shared_stress(text: str, dictionary: PronunciationDictionary) -> str:
    if not dictionary:
        return text
    # A plus is a word boundary to the term matcher. Keep the entire marked
    # word (including an initial plus), literal pluses and sentence breaks intact.
    parts = _STRESS_BOUNDARY.split(text)
    for index in range(0, len(parts), 2):
        parts[index] = dictionary.apply(parts[index])
    return "".join(parts)


class SileroEngine:
    def __init__(
        self,
        route: SileroTtsSettings,
        *,
        model_loader: SileroModelLoader = load_silero_model,
    ) -> None:
        self._route = route
        self._model_loader = model_loader
        self._pronunciation = (
            load_shared_pronunciation(app_home())
            if route.language == "ru"
            else PronunciationDictionary({})
        )
        self._load: LazyAsyncLoad[LoadedSileroModel] = LazyAsyncLoad(
            route.engine, route.model
        )

    async def synthesize(
        self, text: str, language: str = "ru", *, speaker: TtsSpeaker | None = None
    ) -> bytes:
        del language
        if speaker is not None and not isinstance(speaker, str):
            raise ValueError("Silero requires a speaker name")
        model = await self._ensure_model()
        if self._route.language == "ru":
            prepared = transliterate_latin(normalize_numbers(text))
            prepared = _apply_shared_stress(prepared, self._pronunciation)
        else:
            prepared = strip_stress_marks(text)
        prepared = self._apply_emphasis_policy(prepared)
        if speaker is None:
            audio_tensor = await asyncio.to_thread(model.synthesize, prepared)
        else:
            audio_tensor = await asyncio.to_thread(
                model.synthesize, prepared, speaker=speaker
            )
        return samples_to_wav_bytes(audio_tensor, self._route.sample_rate)

    def _apply_emphasis_policy(self, text: str) -> str:
        if self._route.emphasis:
            return normalize_emphasis(text)
        return strip_emphasis(text)

    async def _ensure_model(self) -> LoadedSileroModel:
        return await self._load.get(
            lambda: asyncio.to_thread(self._model_loader, self._route)
        )
