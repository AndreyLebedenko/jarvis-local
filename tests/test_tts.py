import asyncio
import io
import random
import re
import sys
import wave
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import torch
from yaml import YAMLError

from jarvis.audio.tts import (
    _ABBREVIATIONS,
    _BOUNDARY_RE,
    _LEADING_NON_WORD_RE,
    _SENTENCE_FINAL_PRONOUNS,
    BilingualTtsEngine,
    LazyAsyncLoad,
    OrderedPlayback,
    SentenceBuffer,
    SpeechUnitBuffer,
    TtsEngine,
    TtsEngineLoadError,
    TtsEngineLoadFailed,
    TtsOutput,
    _append_wav_tail_silence,
    new_speech_units,
)
from jarvis.audio.tts_factory import build_tts_engine, validate_voice_profile_models
from jarvis.audio.tts_mute import TtsMuteState
from jarvis.audio.tts_piper import (
    PiperEngine,
)
from jarvis.audio.tts_piper import (
    piper_chunks_to_wav_bytes as _piper_chunks_to_wav_bytes,
)
from jarvis.audio.tts_silero import (
    JitSileroModel as _JitSileroModel,
)
from jarvis.audio.tts_silero import (
    PackageSileroModel as _PackageSileroModel,
)
from jarvis.audio.tts_silero import (
    SileroEngine,
    TtsModelNotCachedError,
    load_silero_model,
    normalize_numbers,
    transliterate_latin,
)
from jarvis.audio.tts_silero import (
    ensure_model_cached as _ensure_model_cached,
)
from jarvis.core.bus import EventBus
from jarvis.core.config import (
    PiperTtsSettings,
    SileroTtsSettings,
    TtsSettings,
    TtsVoiceProfile,
)
from jarvis.core.lifecycle import (
    CharsetSpeechRouting,
    ModelRequestStarted,
    SingleLanguageSpeech,
)
from jarvis.core.runtime_paths import piper_paths
from jarvis.dialog.backend import LatencyMetrics, ResponseComplete, ResponseToken


class _FakeSileroModule:
    """Stands in for the real `silero` module: _ensure_model_cached only
    needs a `.__file__` attribute to derive the expected model path."""

    def __init__(self, package_dir) -> None:
        self.__file__ = str(package_dir / "__init__.py")


class _FakeEngine:
    """Echo engine: 'wav bytes' are just the sentence text, and an optional
    per-sentence delay simulates out-of-order completion of concurrent
    synthesis."""

    def __init__(self, delay_for: Callable[[str], float] | None = None) -> None:
        self.seen: list[tuple[str, str]] = []
        self._delay_for = delay_for

    async def synthesize(self, text: str, language: str = "ru") -> bytes:
        self.seen.append((text, language))
        if self._delay_for is not None:
            await asyncio.sleep(self._delay_for(text))
        return text.encode()


class _Int16Bytes:
    def __init__(self, values: list[int]) -> None:
        self._values = values

    def tobytes(self) -> bytes:
        return b"".join(
            value.to_bytes(2, "little", signed=True) for value in self._values
        )


class _FakePiperVoice:
    def __init__(self, chunks, *, num_speakers: int = 4) -> None:
        self.config = SimpleNamespace(num_speakers=num_speakers)
        self.texts: list[str] = []
        self.synthesis_configs = []
        self._chunks = chunks

    def synthesize(self, text: str, syn_config=None):
        self.texts.append(text)
        self.synthesis_configs.append(syn_config)
        return iter(self._chunks)


def _pcm_wav_bytes(sample_rate: int, frames: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(b"\x00\x00" * frames)
    return buffer.getvalue()


def _wav_frame_count(wav_bytes: bytes) -> int:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        return wav_file.getnframes()


def _fake_engine_builder(label: str, seen: list[tuple[str, str, str]]):
    class _NamedFakeEngine:
        async def synthesize(self, text: str, language: str = "ru") -> bytes:
            seen.append((label, text, language))
            return f"{label}:{text}".encode()

    return _NamedFakeEngine()


def test_silero_engine_satisfies_tts_engine_protocol():
    engine: TtsEngine = SileroEngine(SileroTtsSettings())

    assert engine is not None


def test_package_silero_model_receives_route_synthesis_parameters():
    calls = []

    class _RawModel:
        def apply_tts(self, **kwargs):
            calls.append(kwargs)
            return "audio"

    route = SileroTtsSettings(
        model="v5_ru",
        language="ru",
        speaker="eugene",
        sample_rate=24000,
        put_accent=True,
        put_yo=False,
    )

    result = _PackageSileroModel(_RawModel(), route).synthesize("Текст")

    assert result == "audio"
    assert calls == [
        {
            "text": "Текст",
            "speaker": "eugene",
            "sample_rate": 24000,
            "put_accent": True,
            "put_yo": False,
        }
    ]


def test_xenia_rate_preserves_emphasis_and_escapes_literal_markup():
    model = Mock()
    route = SileroTtsSettings(model="v5_6_ru", speaker="xenia", put_yo=True)
    adapter = _PackageSileroModel(model, route)
    adapter.synthesize("*Текст* & <break/>")
    model.apply_tts.assert_called_once_with(
        ssml_text=(
            '<speak><prosody rate="105%">*Текст* &amp; &lt;break/&gt;</prosody></speak>'
        ),
        speaker="xenia",
        sample_rate=48000,
        put_yo=True,
    )
    model.reset_mock()
    adapter.synthesize("Текст", speaker="kseniya")
    model.apply_tts.assert_called_once_with(
        text="Текст", speaker="kseniya", sample_rate=48000, put_yo=True
    )


def test_jit_silero_model_rejects_incompatible_sample_rate():
    with pytest.raises(ValueError, match="requires sample_rate 16000"):
        _JitSileroModel(
            object(),
            "symbols",
            16000,
            lambda **kwargs: [],
            SileroTtsSettings(model="baya_16khz", sample_rate=48000),
        )


def test_single_voice_silero_model_rejects_explicit_speaker_selection():
    model = _JitSileroModel(
        object(),
        "symbols",
        16000,
        lambda **kwargs: [],
        SileroTtsSettings(model="baya_16khz", sample_rate=16000),
    )

    with pytest.raises(ValueError, match="single voice"):
        model.synthesize("Привет!", speaker="eugene")


@pytest.mark.parametrize("model", ["v3_1_ru", "unknown-local-model"])
def test_profile_model_validation_keeps_actual_silero_voice_loading_lazy(model):
    tts = TtsSettings(languages={"ru": SileroTtsSettings(model=model)})
    profile = TtsVoiceProfile("Alternate", {"ru": "speaker-listed-by-model"})

    validate_voice_profile_models(tts, {"alternate": profile})


def test_profile_model_validation_leaves_a_missing_silero_manifest_to_lazy_load(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("jarvis.audio.tts_silero.app_home", lambda: tmp_path)
    tts = TtsSettings(languages={"ru": SileroTtsSettings(model="baya_16khz")})
    profile = TtsVoiceProfile("Alternate", {"ru": "eugene"})

    validate_voice_profile_models(tts, {"alternate": profile})


@pytest.mark.parametrize(
    ("manifest_text", "load_error"), [("tts_models: [", YAMLError), ("17", OSError)]
)
def test_bad_silero_manifest_warns_and_leaves_failure_to_synthesis(
    tmp_path, monkeypatch, caplog, manifest_text, load_error
):
    (tmp_path / "latest_silero_models.yml").write_text(manifest_text, encoding="utf-8")
    monkeypatch.setattr("jarvis.audio.tts_silero.app_home", lambda: tmp_path)
    route = SileroTtsSettings(model="baya_16khz")
    tts = TtsSettings(languages={"ru": route})
    profile = TtsVoiceProfile("Alternate", {"ru": "eugene"})

    validate_voice_profile_models(tts, {"alternate": profile})

    assert "could not be read for MCP voice profiles" in caplog.text
    with pytest.raises(load_error):
        _ensure_model_cached(_FakeSileroModule(tmp_path), route)


async def test_silero_engine_caches_a_terminal_load_failure():
    load_count = 0

    def fail_load(route):
        nonlocal load_count
        del route
        load_count += 1
        raise FileNotFoundError("weights missing")

    engine = SileroEngine(SileroTtsSettings(), model_loader=fail_load)

    for _ in range(2):
        with pytest.raises(TtsEngineLoadError, match="weights missing"):
            await engine.synthesize("Текст")

    assert load_count == 1


# --- LazyAsyncLoad (shared SileroEngine/PiperEngine lazy-load helper) ------


async def test_lazy_async_load_runs_loader_once_for_concurrent_callers():
    load_count = 0
    loader_started = asyncio.Event()
    release_loader = asyncio.Event()

    async def loader():
        nonlocal load_count
        load_count += 1
        loader_started.set()
        await release_loader.wait()
        return "loaded-value"

    load = LazyAsyncLoad("engine", "model")

    first = asyncio.create_task(load.get(loader))
    await loader_started.wait()
    second = asyncio.create_task(load.get(loader))
    await asyncio.sleep(0)  # let `second` reach and block on the lock
    release_loader.set()

    first_result, second_result = await asyncio.gather(first, second)

    assert load_count == 1
    assert first_result == "loaded-value"
    assert second_result is first_result


async def test_lazy_async_load_caches_and_reraises_same_error_for_concurrent_callers():
    load_count = 0
    loader_started = asyncio.Event()
    release_loader = asyncio.Event()

    async def loader():
        nonlocal load_count
        load_count += 1
        loader_started.set()
        await release_loader.wait()
        raise FileNotFoundError("weights missing")

    load = LazyAsyncLoad("engine", "model")

    first = asyncio.create_task(load.get(loader))
    await loader_started.wait()
    second = asyncio.create_task(load.get(loader))
    await asyncio.sleep(0)  # let `second` reach and block on the lock
    release_loader.set()

    first_result, second_result = await asyncio.gather(
        first, second, return_exceptions=True
    )

    assert load_count == 1
    assert isinstance(first_result, TtsEngineLoadError)
    assert second_result is first_result


def test_piper_engine_satisfies_tts_engine_protocol(tmp_path):
    model_path, config_path = _write_piper_model_pair(tmp_path)
    engine: TtsEngine = _piper_engine(
        PiperTtsSettings(model=str(model_path), config_path=str(config_path)), tmp_path
    )

    assert engine is not None


def test_bilingual_tts_engine_routes_supported_languages_to_child_engines():
    seen: list[tuple[str, str, str]] = []
    engine = BilingualTtsEngine(
        {
            "ru": _fake_engine_builder("silero", seen),
            "en": _fake_engine_builder("piper", seen),
        }
    )

    assert (
        asyncio.run(engine.synthesize("Привет", language="ru"))
        == "silero:Привет".encode()
    )
    assert asyncio.run(engine.synthesize("Hello", language="en")) == b"piper:Hello"
    assert seen == [
        ("silero", "Привет", "ru"),
        ("piper", "Hello", "en"),
    ]


async def test_bilingual_tts_engine_rejects_unsupported_language_hint():
    engine = BilingualTtsEngine({"ru": _FakeEngine()})

    with pytest.raises(ValueError, match="Unsupported TTS language"):
        await engine.synthesize("Hallo", language="de")


async def test_tts_output_keeps_order_when_bilingual_engines_finish_out_of_order():
    played = []
    ru_engine = _FakeEngine(delay_for=lambda text: 0.05)
    en_engine = _FakeEngine(delay_for=lambda text: 0.01)
    router = BilingualTtsEngine({"ru": ru_engine, "en": en_engine})

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    tts = TtsOutput(TtsSettings(), engine=router, play=fake_play)
    await tts.on_token(ResponseToken(text="Привет. "))
    await tts.on_token(ResponseToken(text="Hello. "))
    await tts.wait_for_pending()

    assert played == ["Привет.", "Hello."]


def test_build_tts_engine_preserves_default_silero_only_behavior():
    engine = build_tts_engine(TtsSettings(), {})

    assert isinstance(engine, SileroEngine)


def test_build_tts_engine_builds_configured_bilingual_route_with_injected_builders():
    seen: list[tuple[str, str]] = []
    settings = TtsSettings(
        languages={
            "ru": SileroTtsSettings(),
            "en": PiperTtsSettings(model="en.onnx"),
        }
    )

    engine = build_tts_engine(
        settings,
        {},
        engine_builders={
            "silero": lambda language, route: seen.append(("silero", route.model))
            or _FakeEngine(),
            "piper": lambda language, route: seen.append(("piper", route.model))
            or _FakeEngine(),
        },
    )

    assert isinstance(engine, BilingualTtsEngine)
    assert seen == [("silero", "v3_1_ru"), ("piper", "en.onnx")]


def test_build_tts_engine_rejects_routes_that_do_not_cover_english():
    """Charset segmentation emits 'en' for any Latin run no matter what is
    configured, so a non-default routing table without an English route
    would fail at runtime on the first English word - reject it at
    startup instead."""
    settings = TtsSettings(languages={"ru": PiperTtsSettings(model="ru.onnx")})

    with pytest.raises(ValueError, match="Missing: en"):
        build_tts_engine(
            settings,
            {},
            engine_builders={"piper": lambda language, route: _FakeEngine()},
        )


def test_build_tts_engine_accepts_non_default_silero_model():
    settings = TtsSettings(
        languages={
            "ru": SileroTtsSettings(model="future_ru_model"),
            "en": SileroTtsSettings(model="v3_en", language="en", speaker="en_0"),
        }
    )

    engine = build_tts_engine(settings, {})

    assert isinstance(engine, BilingualTtsEngine)


# --- _ensure_model_cached (offline preflight check) ------------------------
#
# The manifest and weights are looked up under the app home, via the
# injectable repo_root param (the real loader omits it and defaults to
# app_home()). The process working directory plays no part: silero_tts()
# reads the manifest from the cwd, so load_silero_model() runs it inside a
# scoped working-directory change (see the _working_directory tests below).


def _write_silero_manifest(path, model: str = "v3_1_ru") -> None:
    path.write_text(
        f"""
tts_models:
  ru:
    {model}:
      latest:
        package: https://models.example/{model}.pt
""",
        encoding="utf-8",
    )


def test_ensure_model_cached_raises_when_repo_manifest_missing(tmp_path):
    repo_root = tmp_path / "repo"
    model_dir = repo_root / "silero_pkg" / "model"
    model_dir.mkdir(parents=True)
    (model_dir / "v3_1_ru.pt").write_bytes(b"fake")
    # repo_root/latest_silero_models.yml deliberately not created

    with pytest.raises(TtsModelNotCachedError):
        _ensure_model_cached(
            _FakeSileroModule(repo_root / "silero_pkg"),
            SileroTtsSettings(),
            repo_root=repo_root,
        )


def test_ensure_model_cached_raises_when_model_weights_missing(tmp_path):
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    _write_silero_manifest(repo_root / "latest_silero_models.yml")
    (repo_root / "silero_pkg").mkdir()
    # model/v3_1_ru.pt deliberately not created

    with pytest.raises(TtsModelNotCachedError):
        _ensure_model_cached(
            _FakeSileroModule(repo_root / "silero_pkg"),
            SileroTtsSettings(),
            repo_root=repo_root,
        )


def test_ensure_model_cached_passes_when_cwd_is_not_the_app_home(tmp_path, monkeypatch):
    repo_root = tmp_path / "repo"
    model_dir = repo_root / "silero_pkg" / "model"
    model_dir.mkdir(parents=True)
    (model_dir / "v3_1_ru.pt").write_bytes(b"fake")
    _write_silero_manifest(repo_root / "latest_silero_models.yml")
    launched_from = tmp_path / "elsewhere"
    launched_from.mkdir()
    monkeypatch.chdir(launched_from)

    _ensure_model_cached(
        _FakeSileroModule(repo_root / "silero_pkg"),
        SileroTtsSettings(),
        repo_root=repo_root,
    )  # must not raise


def test_ensure_model_cached_defaults_to_the_app_home(tmp_path, monkeypatch):
    app_home_dir = tmp_path / "app_home"
    model_dir = app_home_dir / "silero_pkg" / "model"
    model_dir.mkdir(parents=True)
    (model_dir / "v3_1_ru.pt").write_bytes(b"fake")
    _write_silero_manifest(app_home_dir / "latest_silero_models.yml")
    monkeypatch.setattr("jarvis.audio.tts_silero.app_home", lambda: app_home_dir)
    monkeypatch.chdir(tmp_path)

    _ensure_model_cached(
        _FakeSileroModule(app_home_dir / "silero_pkg"), SileroTtsSettings()
    )  # must not raise


def test_ensure_model_cached_uses_manifest_asset_name(tmp_path):
    repo_root = tmp_path / "repo"
    model_dir = repo_root / "silero_pkg" / "model"
    model_dir.mkdir(parents=True)
    (model_dir / "actual-weights.pt").write_bytes(b"fake")
    (repo_root / "latest_silero_models.yml").write_text(
        """
tts_models:
  ru:
    future_model:
      latest:
        package: https://models.example/actual-weights.pt
""",
        encoding="utf-8",
    )

    _ensure_model_cached(
        _FakeSileroModule(repo_root / "silero_pkg"),
        SileroTtsSettings(model="future_model"),
        repo_root=repo_root,
    )


async def test_silero_v5_6_route_synthesizes_only_with_cached_weights(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    model = Mock()
    model.apply_tts.return_value = torch.zeros(240)
    silero_module = SimpleNamespace(
        __file__=str(tmp_path / "silero" / "__init__.py"),
        silero_tts=Mock(return_value=(model, "example")),
    )
    monkeypatch.setitem(sys.modules, "silero", silero_module)
    settings = TtsSettings(
        languages={
            "ru": SileroTtsSettings(
                model="v5_6_ru", speaker="eugene", sample_rate=24000
            ),
            "en": PiperTtsSettings(model="unused.onnx"),
        }
    )
    piper = {"en": piper_paths(tmp_path, settings.languages["en"], "[tts.en]")}

    with pytest.raises(TtsEngineLoadError, match=r"not cached: .*v5_6_ru\.pt"):
        await build_tts_engine(settings, piper).synthesize("Привет!", "ru")
    silero_module.silero_tts.assert_not_called()

    weights = tmp_path / "silero" / "model" / "v5_6_ru.pt"
    weights.parent.mkdir(parents=True)
    weights.touch()
    engine = build_tts_engine(settings, piper)
    audio = await engine.synthesize("Привет!", "ru")
    await engine.synthesize("Привет!", "ru", speaker="xenia")
    await engine.synthesize("Привет!", "ru")

    silero_module.silero_tts.assert_called_once_with(language="ru", speaker="v5_6_ru")
    first, xenia, last = model.apply_tts.call_args_list
    assert first == last
    assert first.kwargs["text"] == "Привет!"
    assert "ssml_text" not in first.kwargs
    assert "text" not in xenia.kwargs
    assert xenia.kwargs["ssml_text"] == (
        '<speak><prosody rate="105%">Привет!</prosody></speak>'
    )
    assert [call.kwargs["speaker"] for call in model.apply_tts.call_args_list] == [
        "eugene",
        "xenia",
        "eugene",
    ]
    with wave.open(io.BytesIO(audio), "rb") as wav_file:
        assert wav_file.getframerate() == 24000
        assert wav_file.getnframes() == 240


def _install_fake_silero(monkeypatch, app_home_dir, seen_cwds):
    (app_home_dir / "silero_pkg" / "model").mkdir(parents=True)
    (app_home_dir / "silero_pkg" / "model" / "v3_1_ru.pt").write_bytes(b"fake")
    _write_silero_manifest(app_home_dir / "latest_silero_models.yml")

    def silero_tts(**kwargs):
        seen_cwds.append(Path.cwd())
        return Mock(), "example"

    monkeypatch.setitem(
        sys.modules,
        "silero",
        SimpleNamespace(
            __file__=str(app_home_dir / "silero_pkg" / "__init__.py"),
            silero_tts=silero_tts,
        ),
    )
    monkeypatch.setattr("jarvis.audio.tts_silero.app_home", lambda: app_home_dir)


def test_load_silero_model_calls_silero_inside_the_app_home(tmp_path, monkeypatch):
    app_home_dir = (tmp_path / "app_home").resolve()
    launched_from = (tmp_path / "elsewhere").resolve()
    launched_from.mkdir()
    seen_cwds: list[Path] = []
    _install_fake_silero(monkeypatch, app_home_dir, seen_cwds)
    monkeypatch.chdir(launched_from)

    load_silero_model(SileroTtsSettings())

    assert seen_cwds == [app_home_dir]
    assert Path.cwd() == launched_from


def test_load_silero_model_restores_the_cwd_when_silero_fails(tmp_path, monkeypatch):
    app_home_dir = (tmp_path / "app_home").resolve()
    launched_from = (tmp_path / "elsewhere").resolve()
    launched_from.mkdir()
    _install_fake_silero(monkeypatch, app_home_dir, [])

    def failing_silero_tts(**kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(sys.modules["silero"], "silero_tts", failing_silero_tts)
    monkeypatch.chdir(launched_from)

    with pytest.raises(RuntimeError, match="boom"):
        load_silero_model(SileroTtsSettings())

    assert Path.cwd() == launched_from


def test_load_silero_model_rejects_a_missing_model_without_changing_the_cwd(
    tmp_path, monkeypatch
):
    app_home_dir = (tmp_path / "app_home").resolve()
    launched_from = (tmp_path / "elsewhere").resolve()
    launched_from.mkdir()
    seen_cwds: list[Path] = []
    _install_fake_silero(monkeypatch, app_home_dir, seen_cwds)
    (app_home_dir / "silero_pkg" / "model" / "v3_1_ru.pt").unlink()
    monkeypatch.chdir(launched_from)

    with pytest.raises(TtsModelNotCachedError):
        load_silero_model(SileroTtsSettings())

    assert seen_cwds == []
    assert Path.cwd() == launched_from


# --- PiperEngine ------------------------------------------------------------


def _piper_engine(route, root, **kwargs) -> PiperEngine:
    return PiperEngine(route, piper_paths(root, route, "[tts.test]"), **kwargs)


def _write_piper_model_pair(tmp_path):
    model_path = tmp_path / "voice.onnx"
    config_path = tmp_path / "voice.onnx.json"
    model_path.write_bytes(b"model")
    config_path.write_text("{}", encoding="utf-8")
    return model_path, config_path


def _piper_chunk(sample_rate: int, values: list[int]):
    return SimpleNamespace(
        sample_rate=sample_rate,
        audio_int16_array=_Int16Bytes(values),
    )


def test_piper_engine_constructor_does_not_probe_model_paths(tmp_path):
    route = PiperTtsSettings(
        model=str(tmp_path / "missing.onnx"),
        config_path=str(tmp_path / "missing.json"),
    )

    engine = _piper_engine(route, tmp_path)

    assert engine is not None


async def test_piper_engine_reports_missing_model_on_first_synthesis(tmp_path):
    engine = _piper_engine(
        PiperTtsSettings(model=str(tmp_path / "missing.onnx")), tmp_path
    )

    with pytest.raises(TtsEngineLoadError, match="Piper model file does not exist"):
        await engine.synthesize("hello", language="en")


async def test_piper_engine_synthesize_returns_wav_bytes_from_chunk_api(tmp_path):
    model_path, config_path = _write_piper_model_pair(tmp_path)
    voice = _FakePiperVoice([_piper_chunk(22050, [0, 100, -100, 0])])
    load_calls = []

    def load_voice(*, model_path, config_path, use_cuda, espeak_data_dir, download_dir):
        load_calls.append(
            (model_path, config_path, use_cuda, espeak_data_dir, download_dir)
        )
        return voice

    route = PiperTtsSettings(
        model=str(model_path),
        config_path=str(config_path),
        use_cuda=True,
        espeak_data_dir="espeak-data",
        download_dir="resources",
        speaker_id=3,
        length_scale=0.9,
        noise_scale=0.6,
        noise_w_scale=0.7,
        normalize_audio=False,
        volume=0.8,
    )
    engine = _piper_engine(route, tmp_path, voice_loader=load_voice)

    wav_bytes = await engine.synthesize("hello", language="en")

    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        assert wav_file.getnchannels() == 1
        assert wav_file.getsampwidth() == 2
        assert wav_file.getframerate() == 22050
        assert wav_file.readframes(4) == _Int16Bytes([0, 100, -100, 0]).tobytes()
    assert voice.texts == ["hello"]
    assert load_calls == [
        (
            model_path,
            config_path,
            True,
            tmp_path / "espeak-data",
            tmp_path / "resources",
        )
    ]
    synthesis_config = voice.synthesis_configs[0]
    assert synthesis_config.speaker_id == 3
    assert synthesis_config.length_scale == 0.9
    assert synthesis_config.noise_scale == 0.6
    assert synthesis_config.noise_w_scale == 0.7
    assert synthesis_config.normalize_audio is False
    assert synthesis_config.volume == 0.8

    await engine.synthesize("alternate", language="en", speaker=0)
    await engine.synthesize("default", language="en")

    assert len(load_calls) == 1
    assert [config.speaker_id for config in voice.synthesis_configs] == [3, 0, 3]


async def test_piper_profile_rejects_an_out_of_range_id_for_a_single_voice(tmp_path):
    model_path, config_path = _write_piper_model_pair(tmp_path)
    voice = _FakePiperVoice([_piper_chunk(22050, [0])], num_speakers=1)
    route = PiperTtsSettings(model=str(model_path), config_path=str(config_path))
    engine = _piper_engine(route, tmp_path, voice_loader=lambda **kwargs: voice)

    with pytest.raises(ValueError, match="speaker ID 1 is unavailable"):
        await engine.synthesize("This must fail.", language="en", speaker=1)

    assert voice.texts == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("It is *very* good.", "It is very good."),
        ("This is **important**.", "This is important."),
        ("*Unpaired marker?", "Unpaired marker?"),
    ],
    ids=["marker", "markdown-bold", "stray-asterisk"],
)
async def test_piper_engine_never_receives_an_asterisk(tmp_path, text, expected):
    model_path, config_path = _write_piper_model_pair(tmp_path)
    voice = _FakePiperVoice([_piper_chunk(22050, [0])])
    engine = _piper_engine(
        PiperTtsSettings(model=str(model_path), config_path=str(config_path)),
        tmp_path,
        voice_loader=lambda **kwargs: voice,
    )

    await engine.synthesize(text, language="en")

    assert voice.texts == [expected]


async def test_piper_engine_loads_voice_only_once(tmp_path):
    model_path, config_path = _write_piper_model_pair(tmp_path)
    voice = _FakePiperVoice([_piper_chunk(22050, [0])])
    load_count = 0

    def load_voice(*, model_path, config_path, use_cuda, espeak_data_dir, download_dir):
        nonlocal load_count
        del model_path, config_path, use_cuda, espeak_data_dir, download_dir
        load_count += 1
        return voice

    engine = _piper_engine(
        PiperTtsSettings(model=str(model_path), config_path=str(config_path)),
        tmp_path,
        voice_loader=load_voice,
    )
    await engine.synthesize("one", language="en")
    await engine.synthesize("two", language="en")

    assert load_count == 1


def test_piper_chunks_are_encoded_as_readable_wav_bytes():
    wav_bytes = _piper_chunks_to_wav_bytes([_piper_chunk(22050, [0, 100, -100, 0])])

    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        assert wav_file.getnchannels() == 1
        assert wav_file.getsampwidth() == 2
        assert wav_file.getframerate() == 22050
        assert wav_file.readframes(4) == _Int16Bytes([0, 100, -100, 0]).tobytes()


def test_piper_chunks_reject_empty_output():
    with pytest.raises(RuntimeError, match="no audio chunks"):
        _piper_chunks_to_wav_bytes([])


def test_piper_chunks_reject_mixed_sample_rates():
    chunks = [
        _piper_chunk(22050, [0]),
        _piper_chunk(16000, [0]),
    ]

    with pytest.raises(RuntimeError, match="mixed sample rates"):
        _piper_chunks_to_wav_bytes(chunks)


# --- normalize_numbers -----------------------------------------------------


def test_normalize_numbers_converts_decimal_to_words():
    assert (
        normalize_numbers("число 3.14 и всё")
        == "число три целых четырнадцать сотых и всё"
    )


def test_normalize_numbers_converts_decimal_with_comma_to_words():
    assert (
        normalize_numbers("число 3,14 и всё")
        == "число три целых четырнадцать сотых и всё"
    )


def test_normalize_numbers_converts_integer_to_words():
    assert normalize_numbers("у меня 5 яблок") == "у меня пять яблок"


def test_normalize_numbers_leaves_text_without_digits_unchanged():
    text = "тут нет цифр вообще"
    assert normalize_numbers(text) == text


# --- transliterate_latin -----------------------------------------------------


def test_transliterate_latin_converts_a_simple_word():
    """Regression test for a real bug (task-07 manual handoff): asked to
    say the English word "gemma4" aloud, Silero spoke the digit ("four",
    via normalize_numbers) but silently dropped "gemma" entirely - its
    v3_1_ru symbol set has no Latin characters at all, same root cause
    class as the earlier digit-stripping bug."""
    assert transliterate_latin("gemma") == "гемма"


def test_transliterate_latin_handles_common_digraphs():
    assert transliterate_latin("sushi") == "суши"
    assert transliterate_latin("photo") == "фото"


def test_transliterate_latin_is_case_insensitive():
    assert transliterate_latin("GEMMA") == "гемма"


def test_transliterate_latin_leaves_cyrillic_and_digits_unchanged():
    assert transliterate_latin("привет 42") == "привет 42"


def test_transliterate_latin_only_touches_latin_runs_within_a_sentence():
    assert transliterate_latin("модель gemma работает") == "модель гемма работает"


# --- SentenceBuffer -----------------------------------------------------


def test_feed_returns_complete_sentence_with_trailing_whitespace():
    buffer = SentenceBuffer()

    sentences = buffer.feed("Привет, как дела? Продолжение.")

    assert sentences == ["Привет, как дела?"]


def test_feed_handles_incremental_tokens_across_calls():
    buffer = SentenceBuffer()

    assert buffer.feed("Привет") == []
    assert buffer.feed(", как ") == []
    assert buffer.feed("дела?") == []
    assert buffer.feed(" Дальше.") == ["Привет, как дела?"]


def test_feed_does_not_split_on_decimal_number():
    buffer = SentenceBuffer()

    sentences = buffer.feed("Значение равно 3.14 и это важно. Дальше текст.")

    assert sentences == ["Значение равно 3.14 и это важно."]


def test_feed_does_not_split_on_known_abbreviation():
    buffer = SentenceBuffer()

    # trailing space after the last sentence: a boundary is only ever
    # recognized once it is followed by whitespace already in the buffer
    # (see module docstring - avoids splitting on a token boundary that
    # might turn out to be a decimal point once more text arrives).
    sentences = buffer.feed("Он пришёл, т.е. опоздал. Все ждали. ")

    assert sentences == ["Он пришёл, т.е. опоздал.", "Все ждали."]


def test_feed_treats_ellipsis_as_a_boundary():
    buffer = SentenceBuffer()

    sentences = buffer.feed("Хм... даже не знаю. Ладно. ")

    assert sentences == ["Хм...", "даже не знаю.", "Ладно."]


def test_feed_does_not_emit_a_final_sentence_without_trailing_whitespace():
    """A boundary is only recognized once followed by whitespace already
    in the buffer - the dot at the very end of a feed() call might still
    turn out to be a decimal point once more text arrives. flush() is
    what closes out a response's final sentence."""
    buffer = SentenceBuffer()

    sentences = buffer.feed("Первое. Последнее без пробела в конце.")

    assert sentences == ["Первое."]


def test_flush_returns_trailing_partial_sentence():
    buffer = SentenceBuffer()
    buffer.feed("Незаконченная мысль без точки")

    assert buffer.flush() == "Незаконченная мысль без точки"


def test_flush_returns_none_for_empty_buffer():
    buffer = SentenceBuffer()
    buffer.feed("Готово. ")
    buffer.feed("")

    # the complete sentence was already returned by feed(); nothing left
    assert buffer.flush() is None


def _sentences_fed_at_once(text: str) -> list[str | None]:
    buffer = SentenceBuffer()
    return [*buffer.feed(text), buffer.flush()]


def _sentences_fed_in_chunks(chunks: list[str]) -> list[str | None]:
    buffer = SentenceBuffer()
    sentences: list[str | None] = []
    for chunk in chunks:
        sentences.extend(buffer.feed(chunk))
    return [*sentences, buffer.flush()]


# Regression for tasks/bug_reports/done/
# 2026-09-27-sentence-buffer-splits-spaced-russian-abbreviations.md:
# a spaced abbreviation or initials must stay inside one sentence.
_ABBREVIATION_CASES = [
    pytest.param(
        "Это так, т. е. нужно помнить. Дальше",
        ["Это так, т. е. нужно помнить.", "Дальше"],
        id="t-e",
    ),
    pytest.param(
        "Книги, тетради и т. д. лежат тут. Дальше",
        ["Книги, тетради и т. д. лежат тут.", "Дальше"],
        id="t-d",
    ),
    pytest.param(
        "Ручки, карандаши и т. п. нужны всем. Дальше",
        ["Ручки, карандаши и т. п. нужны всем.", "Дальше"],
        id="t-p",
    ),
    pytest.param(
        "Как в т. ч. и тут. Дальше",
        ["Как в т. ч. и тут.", "Дальше"],
        id="t-ch",
    ),
    pytest.param(
        "Он ушёл, т. к. устал. Дальше",
        ["Он ушёл, т. к. устал.", "Дальше"],
        id="t-k",
    ),
    pytest.param(
        "Это так, т. е. нужно помнить. Дальше",
        ["Это так, т. е. нужно помнить.", "Дальше"],
        id="non-breaking-space",
    ),
    pytest.param(
        "А. С. Пушкин родился. Он поэт. Дальше",
        ["А. С. Пушкин родился.", "Он поэт.", "Дальше"],
        id="russian-initials",
    ),
    pytest.param(
        "J. R. R. Tolkien wrote it. Then he rested. Next",
        ["J. R. R. Tolkien wrote it.", "Then he rested.", "Next"],
        id="latin-initials",
    ),
    pytest.param(
        "Это (т. е. так) верно. Далее",
        ["Это (т. е. так) верно.", "Далее"],
        id="parenthesized-spaced-t-e",
    ),
    pytest.param(
        "Это (т.е. так) верно. Далее",
        ["Это (т.е. так) верно.", "Далее"],
        id="parenthesized-unspaced-t-e",
    ),
    pytest.param(
        "Автор «А. Б. Иванов» пишет. Далее",
        ["Автор «А. Б. Иванов» пишет.", "Далее"],
        id="guillemet-quoted-initials",
    ),
    pytest.param(
        'Сказал: "А. Б. Иванов" пришёл. Далее',
        ['Сказал: "А. Б. Иванов" пришёл.', "Далее"],
        id="double-quoted-initials",
    ),
]


@pytest.mark.parametrize(("text", "expected"), _ABBREVIATION_CASES)
def test_feed_keeps_abbreviations_and_initials_inside_one_sentence(text, expected):
    assert _sentences_fed_at_once(text) == expected


@pytest.mark.parametrize(("text", "expected"), _ABBREVIATION_CASES)
def test_feeding_char_by_char_yields_the_same_sentences_as_feeding_at_once(
    text, expected
):
    assert _sentences_fed_in_chunks(list(text)) == expected


def test_arbitrary_token_splits_keep_a_spaced_abbreviation_whole():
    sentences = _sentences_fed_in_chunks(["Это так, т", ". е", ". нужно", " помнить. "])

    assert sentences == ["Это так, т. е. нужно помнить.", None]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Он ушёл, т.к. устал. Дальше", ["Он ушёл, т.к. устал.", "Дальше"]),
        ("Как в т.ч. и тут. Дальше", ["Как в т.ч. и тут.", "Дальше"]),
    ],
    ids=["t.k", "t.ch"],
)
def test_feed_does_not_split_on_unspaced_t_k_and_t_ch(text, expected):
    assert _sentences_fed_at_once(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Вариант Б? Да. ", ["Вариант Б?", "Да.", None]),
        ("Вариант Б! Да. ", ["Вариант Б!", "Да.", None]),
        ("Вариант Б... Да. ", ["Вариант Б...", "Да.", None]),
    ],
    ids=["question", "exclamation", "ellipsis"],
)
def test_feed_still_splits_after_single_letter_before_other_punctuation(text, expected):
    assert _sentences_fed_at_once(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "Кто это? Это я. Потом ушёл. ",
            ["Кто это?", "Это я.", "Потом ушёл.", None],
        ),
        (
            "Neither am I. Then we left. ",
            ["Neither am I.", "Then we left.", None],
        ),
    ],
    ids=["russian-ya", "english-i"],
)
def test_feed_still_splits_after_a_one_letter_pronoun(text, expected):
    assert _sentences_fed_at_once(text) == expected


def test_feed_still_splits_after_a_digit_followed_by_a_period():
    assert _sentences_fed_at_once("1. Первый пункт. ") == [
        "1.",
        "Первый пункт.",
        None,
    ]


def test_feed_still_splits_after_multi_letter_words():
    assert _sentences_fed_at_once("Это дом. Там сад. ") == [
        "Это дом.",
        "Там сад.",
        None,
    ]


def test_flush_returns_a_single_letter_with_period_at_the_end_of_the_stream():
    buffer = SentenceBuffer()

    assert buffer.feed("Правильный ответ Б. ") == []
    assert buffer.flush() == "Правильный ответ Б."


def test_speech_unit_buffer_keeps_a_spaced_abbreviation_in_one_unit():
    # Regression for tasks/bug_reports/done/
    # 2026-09-27-sentence-buffer-splits-spaced-russian-abbreviations.md
    buffer = SpeechUnitBuffer()

    units = buffer.feed("Это так, т. е. нужно помнить. Дальше. ") + buffer.flush()

    assert units == [("Это так, т. е. нужно помнить.", "ru"), ("Дальше.", "ru")]


# --- OrderedPlayback -----------------------------------------------------


async def test_playback_plays_in_order_when_submitted_in_order():
    played = []

    async def player(index: int, audio: bytes) -> None:
        played.append(audio)

    playback = OrderedPlayback(player)
    await playback.submit(0, b"A")
    await playback.submit(1, b"B")

    assert played == [b"A", b"B"]


async def test_playback_reorders_when_submitted_out_of_order():
    played = []

    async def player(index: int, audio: bytes) -> None:
        played.append(audio)

    playback = OrderedPlayback(player)
    await playback.submit(1, b"B")
    assert played == []  # buffered, waiting for index 0

    await playback.submit(0, b"A")

    assert played == [b"A", b"B"]


async def test_playback_passes_the_unit_index_to_the_player():
    played = []

    async def player(index: int, audio: bytes) -> None:
        played.append((index, audio))

    playback = OrderedPlayback(player)
    await playback.submit(0, b"A")
    await playback.submit(1, b"B")

    assert played == [(0, b"A"), (1, b"B")]


async def test_playback_skips_none_audio_without_stalling_later_units():
    """A failed synthesis submits None for its index; playback must
    advance past it instead of buffering every later unit forever."""
    played = []

    async def player(index: int, audio: bytes) -> None:
        played.append(audio)

    playback = OrderedPlayback(player)
    await playback.submit(1, b"B")
    assert played == []  # buffered, waiting for index 0

    await playback.submit(0, None)

    assert played == [b"B"]


async def test_playback_reorders_under_concurrent_completion():
    played = []

    async def player(index: int, audio: bytes) -> None:
        played.append(audio)

    playback = OrderedPlayback(player)

    async def submit_after_delay(index: int, audio: bytes, delay: float) -> None:
        await asyncio.sleep(delay)
        await playback.submit(index, audio)

    # sentence 0 "finishes synthesizing" after sentence 1, out of order
    await asyncio.gather(
        submit_after_delay(1, b"B", delay=0.01),
        submit_after_delay(0, b"A", delay=0.05),
    )

    assert played == [b"A", b"B"]


async def test_cancel_stops_a_unit_still_queued_behind_the_playing_one():
    played = []
    started = asyncio.Event()
    release = asyncio.Event()

    async def player(index: int, audio: bytes) -> None:
        started.set()
        await release.wait()
        played.append(audio)

    playback = OrderedPlayback(player)
    playing_task = asyncio.create_task(playback.submit(0, b"A"))
    await started.wait()

    # unit 1 arrives while unit 0 is still "playing" (blocked in player());
    # submit(1, ...) blocks on the same lock, so it must be its own task.
    queued_task = asyncio.create_task(playback.submit(1, b"B"))
    await asyncio.sleep(0)
    playback.cancel()
    release.set()
    await playing_task
    await queued_task

    # unit 0 was already inside player() when cancel() ran, so it finishes;
    # unit 1 was only queued and must not start.
    assert played == [b"A"]


async def test_cancel_before_any_submit_prevents_all_future_playback():
    played = []

    async def player(index: int, audio: bytes) -> None:
        played.append(audio)

    playback = OrderedPlayback(player)
    playback.cancel()

    await playback.submit(0, b"A")
    await playback.submit(1, b"B")

    assert played == []


# --- TtsOutput ------------------------------------------------------------


async def test_on_token_schedules_sentences_and_plays_them_in_order():
    played = []
    engine = _FakeEngine(
        delay_for=lambda sentence: 0.05 if sentence.startswith("Первое") else 0.01
    )

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    tts = TtsOutput(TtsSettings(), engine=engine, play=fake_play)

    await tts.on_token(ResponseToken(text="Первое предложение. "))
    await tts.on_token(ResponseToken(text="Второе предложение. "))
    await tts.wait_for_pending()

    assert played == ["Первое предложение.", "Второе предложение."]


async def test_on_token_never_sends_an_asterisk_to_the_engine():
    engine = _FakeEngine()

    async def fake_play(audio: bytes) -> None:
        return None

    tts = TtsOutput(TtsSettings(), engine=engine, play=fake_play)

    for chunk in ("Это *ва", "жно*. Ещё **раз**", " и *точно*. "):
        await tts.on_token(ResponseToken(text=chunk))
    await tts.wait_for_pending()

    assert [text for text, _ in engine.seen] == ["Это важно.", "Ещё раз и точно."]


async def test_on_response_complete_flushes_and_schedules_trailing_sentence():
    played = []

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    tts = TtsOutput(TtsSettings(), engine=_FakeEngine(), play=fake_play)

    await tts.on_token(ResponseToken(text="Без точки в конце"))
    await tts.on_response_complete(
        ResponseComplete(
            metrics=LatencyMetrics(
                load_seconds=0.0,
                prompt_eval_seconds=0.0,
                eval_seconds=0.0,
                eval_count=0,
            ),
            done_reason="stop",
        )
    )
    await tts.wait_for_pending()

    assert played == ["Без точки в конце"]


async def test_on_token_schedules_no_synthesis_while_muted():
    played = []
    engine = _FakeEngine()

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    bus = EventBus()
    mute_state = TtsMuteState(bus, enabled=False)
    tts = TtsOutput(TtsSettings(), engine=engine, play=fake_play, mute_state=mute_state)

    await tts.on_token(ResponseToken(text="Первое предложение. "))
    await tts.wait_for_pending()

    assert played == []


async def test_on_response_complete_schedules_no_synthesis_while_muted():
    played = []

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    bus = EventBus()
    mute_state = TtsMuteState(bus, enabled=False)
    tts = TtsOutput(
        TtsSettings(), engine=_FakeEngine(), play=fake_play, mute_state=mute_state
    )

    await tts.on_token(ResponseToken(text="Без точки в конце"))
    await tts.on_response_complete(
        ResponseComplete(
            metrics=LatencyMetrics(
                load_seconds=0.0,
                prompt_eval_seconds=0.0,
                eval_seconds=0.0,
                eval_count=0,
            ),
            done_reason="stop",
        )
    )
    await tts.wait_for_pending()

    assert played == []


async def _request_started(*, speak_streaming: bool) -> ModelRequestStarted:
    return ModelRequestStarted(
        timestamp=0.0,
        inputs=(),
        audio_duration_seconds=None,
        speak_streaming=speak_streaming,
    )


async def test_on_token_schedules_no_synthesis_when_directive_says_do_not_speak():
    """Mode 3's muted first pass (story-v1.9.0 task 3): latched from the
    most recent ModelRequestStarted, the same single-entry-gate shape as
    mute_state above but per-turn rather than global."""
    played = []

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    tts = TtsOutput(TtsSettings(), engine=_FakeEngine(), play=fake_play)

    await tts.on_request_started(await _request_started(speak_streaming=False))
    await tts.on_token(ResponseToken(text="Первое предложение. "))
    await tts.wait_for_pending()

    assert played == []


async def test_on_response_complete_schedules_none_when_directive_says_do_not_speak():
    played = []

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    tts = TtsOutput(TtsSettings(), engine=_FakeEngine(), play=fake_play)

    await tts.on_request_started(await _request_started(speak_streaming=False))
    await tts.on_token(ResponseToken(text="Без точки в конце"))
    await tts.on_response_complete(
        ResponseComplete(
            metrics=LatencyMetrics(
                load_seconds=0.0,
                prompt_eval_seconds=0.0,
                eval_seconds=0.0,
                eval_count=0,
            ),
            done_reason="stop",
        )
    )
    await tts.wait_for_pending()

    assert played == []


async def test_a_later_directive_speaks_again_after_a_muted_pass():
    """Mode 3's derivative pass (story-v1.9.0 task 3): its own
    ModelRequestStarted carries speak_streaming=True, so the very next
    on_token() speaks - the muted first pass leaves no residue in the
    sentence buffer for the flush to pick up later (on_token's own gate
    sits before SpeechUnitBuffer.feed(), not just before scheduling)."""
    played = []

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    tts = TtsOutput(TtsSettings(), engine=_FakeEngine(), play=fake_play)

    await tts.on_request_started(await _request_started(speak_streaming=False))
    await tts.on_token(ResponseToken(text="Muted first pass. "))
    await tts.on_request_started(await _request_started(speak_streaming=True))
    await tts.on_token(ResponseToken(text="Второе предложение. "))
    await tts.wait_for_pending()

    assert played == ["Второе предложение."]


async def test_on_token_speaks_again_once_unmuted():
    played = []
    engine = _FakeEngine()

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    bus = EventBus()
    mute_state = TtsMuteState(bus, enabled=False)
    tts = TtsOutput(TtsSettings(), engine=engine, play=fake_play, mute_state=mute_state)

    await tts.on_token(ResponseToken(text="Заглушено. "))
    await mute_state.set_enabled(True)
    await tts.on_token(ResponseToken(text="Услышано. "))
    await tts.wait_for_pending()

    assert played == ["Услышано."]


async def _discard_play(_audio: bytes) -> None:
    return None


def _speech_started(speech_language) -> ModelRequestStarted:
    return ModelRequestStarted(
        timestamp=0.0,
        inputs=(),
        audio_duration_seconds=None,
        speech_language=speech_language,
    )


def _response_complete() -> ResponseComplete:
    return ResponseComplete(
        metrics=LatencyMetrics(
            load_seconds=0.0,
            prompt_eval_seconds=0.0,
            eval_seconds=0.0,
            eval_count=0,
        ),
        done_reason="stop",
    )


async def _voiced_units(speech_language, *tokens: str) -> list[tuple[str, str]]:
    engine = _FakeEngine()
    tts = TtsOutput(TtsSettings(), engine=engine, play=_discard_play)
    await tts.on_request_started(_speech_started(speech_language))
    for token in tokens:
        await tts.on_token(ResponseToken(text=token))
    await tts.on_response_complete(_response_complete())
    await tts.wait_for_pending()
    return engine.seen


async def test_charset_routing_splits_a_sentence_at_each_language_switch():
    units = await _voiced_units(
        CharsetSpeechRouting(), "Функция parse_user_id готова. "
    )

    assert [language for _text, language in units] == ["ru", "en", "ru"]


@pytest.mark.parametrize("expected_language", ["ru", "en", None])
async def test_a_single_language_pass_voices_a_mixed_sentence_whole(
    expected_language,
):
    units = await _voiced_units(
        SingleLanguageSpeech(expected_language), "Функция parse_user_id готова. "
    )

    assert units == [("Функция parse_user_id готова.", "ru")]


async def test_the_answers_first_sentence_decides_the_language_for_the_whole_answer():
    """The expected language is only what the model was told: a user asking
    for another language outranks that directive, and the voice must follow
    the answer the model actually wrote."""
    units = await _voiced_units(
        SingleLanguageSpeech("ru"), "Sure, in English. ", "Потом по-русски. И хвост"
    )

    assert units == [
        ("Sure, in English.", "en"),
        ("Потом по-русски.", "en"),
        ("И хвост", "en"),
    ]


@pytest.mark.parametrize(
    ("expected_language", "fallback"), [("en", "en"), ("ru", "ru"), (None, "ru")]
)
async def test_a_first_sentence_without_letters_is_voiced_in_the_expected_language(
    expected_language, fallback
):
    units = await _voiced_units(
        SingleLanguageSpeech(expected_language), "42. The answer. "
    )

    assert units == [("42.", fallback), ("The answer.", "en")]


def _units_of(units, text: str) -> list[tuple[str, str]]:
    return units.feed(text) + units.flush()


def test_new_speech_units_for_charset_routing_split_at_each_language_switch():
    units = new_speech_units(CharsetSpeechRouting(), TtsSettings())

    assert _units_of(units, "Привет, это WebSocket.") == [
        ("Привет, это", "ru"),
        ("WebSocket.", "en"),
    ]


def test_new_speech_units_keep_connectives_apart_when_engines_differ():
    bilingual_settings = TtsSettings(
        languages={
            "ru": SileroTtsSettings(),
            "en": PiperTtsSettings(model="en.onnx"),
        }
    )
    units = new_speech_units(CharsetSpeechRouting(), bilingual_settings)

    assert _units_of(units, "Для APIClient важны latency.") == [
        ("Для", "ru"),
        ("APIClient", "en"),
        ("важны", "ru"),
        ("latency.", "en"),
    ]


@pytest.mark.parametrize(
    ("expected_language", "fallback"), [("en", "en"), ("ru", "ru")]
)
def test_new_speech_units_for_a_single_language_voice_the_reply_in_one_language(
    expected_language, fallback
):
    units = new_speech_units(SingleLanguageSpeech(expected_language), TtsSettings())

    assert _units_of(units, "42. Привет, это WebSocket.") == [
        ("42.", fallback),
        ("Привет, это WebSocket.", "ru"),
    ]


async def test_the_answer_language_is_decided_again_for_the_next_answer():
    engine = _FakeEngine()
    tts = TtsOutput(TtsSettings(), engine=engine, play=_discard_play)

    await tts.on_request_started(_speech_started(SingleLanguageSpeech()))
    await tts.on_token(ResponseToken(text="In English. "))
    await tts.on_response_complete(_response_complete())
    await tts.on_request_started(_speech_started(SingleLanguageSpeech()))
    await tts.on_token(ResponseToken(text="По-русски. "))
    await tts.wait_for_pending()

    assert engine.seen == [("In English.", "en"), ("По-русски.", "ru")]


async def test_a_later_charset_directive_routes_by_charset_again():
    engine = _FakeEngine()
    tts = TtsOutput(TtsSettings(), engine=engine, play=_discard_play)

    await tts.on_request_started(_speech_started(SingleLanguageSpeech("ru")))
    await tts.on_request_started(_speech_started(CharsetSpeechRouting()))
    await tts.on_token(ResponseToken(text="Функция parse_user_id готова. "))
    await tts.wait_for_pending()

    assert [language for _text, language in engine.seen] == ["ru", "en", "ru"]


async def test_an_unflushed_partial_sentence_does_not_leak_into_the_next_pass():
    """A pass that never reached ResponseComplete (a backend failure mid-
    stream) leaves text in the unit buffer; the next pass starts clean."""
    engine = _FakeEngine()
    tts = TtsOutput(TtsSettings(), engine=engine, play=_discard_play)

    await tts.on_request_started(_speech_started(CharsetSpeechRouting()))
    await tts.on_token(ResponseToken(text="Недосказанное"))
    await tts.on_request_started(_speech_started(CharsetSpeechRouting()))
    await tts.on_token(ResponseToken(text="Новый ответ. "))
    await tts.wait_for_pending()

    assert engine.seen == [("Новый ответ.", "ru")]


def test_append_wav_tail_silence_extends_audio_duration():
    wav_bytes = _pcm_wav_bytes(sample_rate=10, frames=2)

    padded = _append_wav_tail_silence(wav_bytes, seconds=0.3)

    assert _wav_frame_count(padded) == 5


class _TinyWavEngine:
    """Returns a 2-frame wav at a tiny sample rate, so the 1.0 s tail guard
    adds exactly sample_rate frames and frame counts stay assertable."""

    def __init__(self, sample_rate: int = 10) -> None:
        self.sample_rate = sample_rate

    async def synthesize(self, text: str, language: str = "ru") -> bytes:
        del text, language
        await asyncio.sleep(0)
        return _pcm_wav_bytes(sample_rate=self.sample_rate, frames=2)


def _default_playback_tts_with_captured_audio(
    engine, captured: list[bytes]
) -> TtsOutput:
    """TtsOutput on the default-playback path (play=None, so the tail
    guard is active) with the hardware sounddevice call stubbed out."""
    tts = TtsOutput(TtsSettings(), engine=engine)

    async def capture(audio: bytes) -> None:
        captured.append(audio)

    tts._play = capture
    return tts


async def test_on_response_complete_pads_the_final_default_playback_unit():
    captured: list[bytes] = []
    tts = _default_playback_tts_with_captured_audio(_TinyWavEngine(), captured)

    await tts.on_token(ResponseToken(text="Финальная фраза."))
    await tts.on_response_complete(
        ResponseComplete(
            metrics=LatencyMetrics(
                load_seconds=0.0,
                prompt_eval_seconds=0.0,
                eval_seconds=0.0,
                eval_count=0,
            ),
            done_reason="stop",
        )
    )
    await tts.wait_for_pending()

    assert len(captured) == 1
    assert _wav_frame_count(captured[0]) == 12


async def test_tail_guard_pads_currently_last_unit_even_before_response_complete():
    """Regression for the live-observed race: the final sentence can be
    flushed mid-stream by on_token and finish synthesis before
    ResponseComplete arrives, so finality cannot be decided against state
    recorded by on_response_complete. The guard decides at play time
    instead: a unit with no later unit scheduled yet gets the tail."""
    captured: list[bytes] = []
    tts = _default_playback_tts_with_captured_audio(_TinyWavEngine(), captured)

    await tts.on_token(ResponseToken(text="Фраза целиком. "))
    await tts.wait_for_pending()  # played before any ResponseComplete

    assert len(captured) == 1
    assert _wav_frame_count(captured[0]) == 12


async def test_tail_guard_skips_units_with_a_later_unit_already_scheduled():
    captured: list[bytes] = []
    tts = _default_playback_tts_with_captured_audio(_TinyWavEngine(), captured)

    await tts.on_token(ResponseToken(text="Первая фраза. Вторая фраза. "))
    await tts.wait_for_pending()

    assert [_wav_frame_count(audio) for audio in captured] == [2, 12]


async def test_tail_guard_does_not_touch_injected_playback():
    played = []

    async def fake_play(audio: bytes) -> None:
        played.append(audio)

    tts = TtsOutput(TtsSettings(), engine=_TinyWavEngine(), play=fake_play)

    await tts.on_token(ResponseToken(text="Фраза целиком. "))
    await tts.wait_for_pending()

    assert [_wav_frame_count(audio) for audio in played] == [2]


async def test_failed_synthesis_is_skipped_and_later_units_still_play(caplog):
    """Regression for the silent-stall risk: an engine exception must not
    leave OrderedPlayback waiting forever on the failed index, killing all
    speech for the rest of the session. The failed unit is logged and
    skipped; every later unit still plays."""

    class _FlakyEngine:
        async def synthesize(self, text: str, language: str = "ru") -> bytes:
            if text.startswith("Первая"):
                raise RuntimeError("Piper returned no audio chunks")
            return text.encode()

    played = []

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    tts = TtsOutput(TtsSettings(), engine=_FlakyEngine(), play=fake_play)

    with caplog.at_level("ERROR", logger="tts"):
        await tts.on_token(ResponseToken(text="Первая фраза. Вторая фраза. "))
        await tts.wait_for_pending()

    assert played == ["Вторая фраза."]
    assert "TTS synthesis failed" in caplog.text


async def test_engine_load_failure_is_published_once_with_route_context(caplog):
    class _UnavailableEngine:
        async def synthesize(self, text: str, language: str = "ru") -> bytes:
            del text, language
            raise TtsEngineLoadError("silero", "future_ru", "weights missing")

    bus = EventBus()
    failures: list[TtsEngineLoadFailed] = []

    async def record(event: TtsEngineLoadFailed) -> None:
        failures.append(event)

    bus.subscribe(TtsEngineLoadFailed, record)
    tts = TtsOutput(
        TtsSettings(), engine=_UnavailableEngine(), play=_silent_play, bus=bus
    )

    with caplog.at_level("ERROR", logger="tts"):
        await tts.on_token(ResponseToken(text="Первая фраза. Вторая фраза. "))
        await tts.wait_for_pending()

    assert failures == [
        TtsEngineLoadFailed(
            language="ru",
            engine="silero",
            model="future_ru",
            message="weights missing",
        )
    ]
    assert caplog.text.count("TTS engine load failed") == 1


async def test_tts_output_uses_injected_engine_for_synthesis():
    played = []
    engine = _FakeEngine()

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    tts = TtsOutput(TtsSettings(), engine=engine, play=fake_play)

    await tts.on_token(ResponseToken(text="Фраза готова. "))
    await tts.wait_for_pending()

    assert engine.seen == [("Фраза готова.", "ru")]
    assert played == ["Фраза готова."]


# --- TtsOutput.cancel() (task-v1.7.0-2 interrupt) ---------------------------


async def test_cancel_cancels_in_flight_synthesis():
    never_returns = asyncio.Event()

    class _HangingEngine:
        async def synthesize(self, text: str, language: str = "ru") -> bytes:
            await never_returns.wait()
            raise AssertionError("should have been cancelled first")

    async def fake_play(audio: bytes) -> None:
        pass

    tts = TtsOutput(TtsSettings(), engine=_HangingEngine(), play=fake_play)
    await tts.on_token(ResponseToken(text="Никогда не договорит. "))
    await asyncio.sleep(0)  # let the synthesis task actually start
    [in_flight_task] = tts._pending_tasks

    tts.cancel()
    await asyncio.sleep(0)

    assert in_flight_task.cancelled()
    # cancel() also drops the task from tracking outright (see its own
    # docstring) - wait_for_pending() must not gather this stale task and
    # raise a CancelledError that has nothing to do with a later turn.
    assert tts._pending_tasks == set()


async def test_cancel_prevents_an_already_synthesized_unit_from_playing():
    played = []
    release = asyncio.Event()

    class _ControlledEngine:
        def __init__(self) -> None:
            self.calls = 0

        async def synthesize(self, text: str, language: str = "ru") -> bytes:
            self.calls += 1
            if self.calls == 1:
                await release.wait()  # first unit: hold the playback lock open
            return text.encode()

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    tts = TtsOutput(TtsSettings(), engine=_ControlledEngine(), play=fake_play)
    await tts.on_token(ResponseToken(text="Первое. Второе. "))
    await asyncio.sleep(0)  # both synthesis tasks start; unit 1 finishes first

    tts.cancel()
    release.set()
    await asyncio.sleep(0.05)

    # unit 0 was cancelled before finishing synthesis, unit 1 (already
    # synthesized, queued behind it) must not play either
    assert played == []


async def test_cancel_does_not_wedge_a_later_turns_playback():
    """Regression test: if a cancelled unit's index is never submitted,
    OrderedPlayback waits for it forever and every later turn's speech -
    scheduled at ever-increasing indices - stays buffered and silent.
    cancel() must leave TtsOutput able to actually play the next turn."""
    played = []
    stuck = asyncio.Event()

    class _EngineThatHangsOnce:
        def __init__(self) -> None:
            self.calls = 0

        async def synthesize(self, text: str, language: str = "ru") -> bytes:
            self.calls += 1
            if self.calls == 1:
                await stuck.wait()  # this call is the one that gets cancelled
            return text.encode()

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    tts = TtsOutput(TtsSettings(), engine=_EngineThatHangsOnce(), play=fake_play)
    await tts.on_token(ResponseToken(text="Первый ход. "))
    await asyncio.sleep(0)

    tts.cancel()
    await asyncio.sleep(0)

    # a new turn's speech, scheduled after cancel(), must still play
    await tts.on_token(ResponseToken(text="Второй ход. "))
    await tts.wait_for_pending()

    assert played == ["Второй ход."]


async def test_cancel_stops_the_default_output_device(monkeypatch):
    stopped = []
    monkeypatch.setattr("jarvis.audio.tts.sd.stop", lambda: stopped.append(True))
    tts = TtsOutput(TtsSettings(), engine=_FakeEngine())

    tts.cancel()

    assert stopped == [True]


async def test_cancel_does_not_touch_the_device_when_play_is_injected(monkeypatch):
    stopped = []
    monkeypatch.setattr("jarvis.audio.tts.sd.stop", lambda: stopped.append(True))

    async def fake_play(audio: bytes) -> None:
        pass

    tts = TtsOutput(TtsSettings(), engine=_FakeEngine(), play=fake_play)

    tts.cancel()

    assert stopped == []


async def test_cancel_resets_the_speech_unit_buffer():
    """Regression for review finding 3: SpeechUnitBuffer carries a
    partial, unterminated sentence across on_token() calls by design (so
    a sentence split across streamed tokens still buffers correctly) -
    but an interrupt means that partial text was abandoned, not merely
    paused. Without resetting it, the next turn's first tokens would be
    concatenated onto the interrupted turn's leftover fragment and spoken
    as one unit."""
    played = []

    async def fake_play(audio: bytes) -> None:
        played.append(audio.decode())

    tts = TtsOutput(TtsSettings(), engine=_FakeEngine(), play=fake_play)

    await tts.on_token(ResponseToken(text="Незаконченная мысль без точки"))
    await tts.wait_for_pending()
    assert played == []  # no sentence boundary yet, nothing scheduled

    tts.cancel()

    await tts.on_token(ResponseToken(text="Новая фраза. "))
    await tts.wait_for_pending()

    assert played == ["Новая фраза."]


# --- charset language segmentation (story-v1.2.8 pivot) ---------------------
#
# Language segmentation now happens deterministically from character sets
# before sentence buffering. The model emits plain text; Jarvis splits
# Cyrillic as Russian and Latin-script runs as English.


async def _speak_tokens(engine, *tokens: str) -> None:
    tts = TtsOutput(TtsSettings(), engine=engine, play=_silent_play)
    for token in tokens:
        await tts.on_token(ResponseToken(text=token))
    await tts.on_response_complete(
        ResponseComplete(
            metrics=LatencyMetrics(
                load_seconds=0.0,
                prompt_eval_seconds=0.0,
                eval_seconds=0.0,
                eval_count=0,
            ),
            done_reason="stop",
        )
    )
    await tts.wait_for_pending()


async def _silent_play(audio: bytes) -> None:
    del audio


async def test_plain_russian_text_routes_to_russian():
    engine = _FakeEngine()

    await _speak_tokens(engine, "Привет. Как дела?")

    assert engine.seen == [("Привет.", "ru"), ("Как дела?", "ru")]


async def test_plain_mixed_language_text_decomposes_into_ordered_language_units():
    engine = _FakeEngine()

    await _speak_tokens(
        engine,
        "Ответ: blank verse без рифмы.",
    )

    assert engine.seen == [
        ("Ответ:", "ru"),
        ("blank verse", "en"),
        ("без рифмы.", "ru"),
    ]


async def test_latin_identifier_survives_token_split():
    engine = _FakeEngine()

    await _speak_tokens(engine, "Функция par", "se_user_id готова.")

    assert engine.seen == [
        ("Функция", "ru"),
        ("parse_user_id", "en"),
        ("готова.", "ru"),
    ]


async def test_english_span_crossing_a_sentence_boundary_keeps_its_language():
    engine = _FakeEngine()

    await _speak_tokens(
        engine,
        "First one. Second one.",
    )

    assert engine.seen == [("First one.", "en"), ("Second one.", "en")]


async def test_http_terms_with_punctuation_stay_in_english_unit():
    engine = _FakeEngine()

    await _speak_tokens(
        engine,
        "HTTP/2, WebSocket, REST: когда что выбрать?",
    )

    assert engine.seen == [
        ("HTTP/2, WebSocket, REST:", "en"),
        ("когда что выбрать?", "ru"),
    ]


async def test_short_russian_connective_between_english_words_is_carried():
    """Single-engine (default Silero-only) settings: prosody wins, the
    short connective rides along into the next unit - Silero's
    transliteration can voice either language."""
    engine = _FakeEngine()

    await _speak_tokens(engine, "Love и Dove.")

    assert engine.seen == [("Love", "en"), ("и Dove.", "en")]


async def test_connectives_stay_in_their_own_language_when_engines_differ():
    """Regression for the v1.2.9 task-4 live finding: with distinct
    per-language engines, a carried Russian connective ("Для", "и",
    "без") lands in Piper, which has no Cyrillic phonemes and spells it
    out letter by letter. With multi-engine routes every language run
    must reach its own engine, even a short one."""
    bilingual_settings = TtsSettings(
        languages={
            "ru": SileroTtsSettings(),
            "en": PiperTtsSettings(model="en.onnx"),
        }
    )
    ru_engine = _FakeEngine()
    en_engine = _FakeEngine()
    router = BilingualTtsEngine({"ru": ru_engine, "en": en_engine})
    tts = TtsOutput(bilingual_settings, engine=router, play=_silent_play)

    await tts.on_token(ResponseToken(text="Для APIClient важны latency."))
    await tts.on_response_complete(
        ResponseComplete(
            metrics=LatencyMetrics(
                load_seconds=0.0,
                prompt_eval_seconds=0.0,
                eval_seconds=0.0,
                eval_count=0,
            ),
            done_reason="stop",
        )
    )
    await tts.wait_for_pending()

    assert ru_engine.seen == [("Для", "ru"), ("важны", "ru")]
    assert en_engine.seen == [("APIClient", "en"), ("latency.", "en")]


async def test_second_turn_starts_fresh_after_english_text():
    engine = _FakeEngine()
    tts = TtsOutput(TtsSettings(), engine=engine, play=_silent_play)

    await tts.on_token(ResponseToken(text="Unclosed tail"))
    await tts.on_response_complete(
        ResponseComplete(
            metrics=LatencyMetrics(
                load_seconds=0.0,
                prompt_eval_seconds=0.0,
                eval_seconds=0.0,
                eval_count=0,
            ),
            done_reason="stop",
        )
    )
    await tts.on_token(ResponseToken(text="Снова по-русски."))
    await tts.on_response_complete(
        ResponseComplete(
            metrics=LatencyMetrics(
                load_seconds=0.0,
                prompt_eval_seconds=0.0,
                eval_seconds=0.0,
                eval_count=0,
            ),
            done_reason="stop",
        )
    )
    await tts.wait_for_pending()

    assert engine.seen == [("Unclosed tail", "en"), ("Снова по-русски.", "ru")]


# --- SentenceBuffer: behaviour of the original implementation -------------

_ORIGINAL_TRAILING_WORD_RE = re.compile(r"\S+$")


class _OriginalSentenceBuffer:
    """The SentenceBuffer as it was before its rescans were made incremental."""

    def __init__(self) -> None:
        self._buffer = ""

    def feed(self, text: str) -> list[str]:
        self._buffer += text
        sentences = []
        search_start = 0
        while True:
            match = _BOUNDARY_RE.search(self._buffer, search_start)
            if match is None:
                break
            if self._is_abbreviation(match):
                search_start = match.end()
                continue
            sentences.append(self._buffer[: match.end()].strip())
            self._buffer = self._buffer[match.end() :]
            search_start = 0
        return sentences

    def flush(self) -> str | None:
        sentence = self._buffer.strip()
        self._buffer = ""
        return sentence or None

    def _is_abbreviation(self, punctuation: re.Match[str]) -> bool:
        word = self._word_before(punctuation.start())
        if word in _ABBREVIATIONS:
            return True
        return (
            punctuation.group() == "."
            and len(word) == 1
            and word.isalpha()
            and word not in _SENTENCE_FINAL_PRONOUNS
        )

    def _word_before(self, punctuation_start: int) -> str:
        word_match = _ORIGINAL_TRAILING_WORD_RE.search(self._buffer[:punctuation_start])
        if word_match is None:
            return ""
        word = _LEADING_NON_WORD_RE.sub("", word_match.group())
        return word.strip(".").lower()


def _fed(buffer_class, chunks):
    buffer = buffer_class()
    return [buffer.feed(chunk) for chunk in chunks], buffer.flush()


def test_the_word_before_a_trailing_newline_still_counts_as_the_word_before():
    # The original `\S+$` matches before one final newline: that word stays an
    # abbreviation, so the ellipsis after it is not a boundary.
    buffer = SentenceBuffer()

    assert buffer.feed("Итого руб.\n... дальше ") == []
    assert buffer.flush() == "Итого руб.\n... дальше"


def test_an_abbreviation_split_across_chunks_with_a_newline_is_not_a_boundary():
    assert _fed(SentenceBuffer, ["им", ".\n", "? "]) == ([[], [], []], "им.\n?")


def test_a_dot_after_an_abbreviation_and_a_newline_stays_pending():
    buffer = SentenceBuffer()

    assert buffer.feed("см.\n.") == []
    assert buffer.flush() == "см.\n."


def test_the_sentence_buffer_matches_the_original_on_random_chunks():
    pieces = [
        "им", "см", "руб", "г", "я", "Привет", "дальше", "x", " ", "  ", ".", "..",
        "!", "?", "\n", "\t", ".\n", " \n", "\n\n", ". ", "? ", "т.е", "3.14",
    ]  # fmt: skip
    rng = random.Random(20261022)

    for _ in range(3000):
        chunks = [
            "".join(rng.choice(pieces) for _ in range(rng.randint(1, 4)))
            for _ in range(rng.randint(1, 8))
        ]
        assert _fed(SentenceBuffer, chunks) == _fed(_OriginalSentenceBuffer, chunks), (
            chunks
        )
