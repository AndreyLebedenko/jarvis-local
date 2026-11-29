"""Where a `+` stress mark survives: only on a Silero route whose language is
ru. Every engine and the speech unit buffers are fed text with marks; the model
or voice behind them is a recorder."""

from types import SimpleNamespace

import pytest
import torch

from jarvis.audio.replay import ReplayPlayer, TextReply
from jarvis.audio.tts import SingleLanguageUnitBuffer, SpeechUnitBuffer
from jarvis.audio.tts_piper import PiperEngine
from jarvis.audio.tts_silero import SileroEngine
from jarvis.core.config import PiperTtsSettings, SileroTtsSettings, TtsSettings
from jarvis.core.runtime_paths import piper_paths

_RU_ROUTE = {}
_EN_ROUTE = {"model": "v3_en", "language": "en", "speaker": "en_0"}


class _RecordingModel:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def synthesize(self, text: str) -> torch.Tensor:
        self.texts.append(text)
        return torch.zeros(100)


class _RecordingVoice:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def synthesize(self, text: str, synthesis_config):
        self.texts.append(text)
        return iter(
            [
                SimpleNamespace(
                    sample_rate=22050,
                    audio_int16_array=SimpleNamespace(tobytes=lambda: b"\0\0"),
                )
            ]
        )


async def _silero_sent(text: str, route: dict, **settings) -> str:
    model = _RecordingModel()
    engine = SileroEngine(
        SileroTtsSettings(**route, **settings), model_loader=lambda _: model
    )
    await engine.synthesize(text)
    (sent,) = model.texts
    return sent


async def _piper_sent(text: str, tmp_path) -> str:
    (tmp_path / "voice.onnx").write_bytes(b"model")
    (tmp_path / "voice.onnx.json").write_text("{}", encoding="utf-8")
    voice = _RecordingVoice()
    route = PiperTtsSettings(model=str(tmp_path / "voice.onnx"))
    engine = PiperEngine(
        route,
        piper_paths(tmp_path, route, "[tts.test]"),
        voice_loader=lambda **_: voice,
    )
    await engine.synthesize(text)
    (sent,) = voice.texts
    return sent


async def test_the_silero_russian_route_passes_a_stress_mark_to_the_model():
    assert await _silero_sent("Это зам+ок на двери.", _RU_ROUTE) == (
        "Это зам+ок на двери."
    )


async def test_the_silero_russian_route_passes_a_word_initial_stress_mark():
    assert await _silero_sent("Это +окна.", _RU_ROUTE) == "Это +окна."


async def test_a_stress_mark_survives_latin_transliteration_and_numbers_on_ru():
    sent = await _silero_sent("Kubernetes и 5 зам+ков, зам+ок.", _RU_ROUTE)

    assert sent == "кубернетес и пять зам+ков, зам+ок."


async def test_a_stress_mark_inside_an_emphasis_marker_reaches_the_model():
    sent = await _silero_sent("Это *зам+ок*.", _RU_ROUTE, emphasis=True)

    assert sent == "Это *зам+ок*."


async def test_a_stress_mark_inside_an_emphasis_marker_loses_only_the_asterisks():
    sent = await _silero_sent("Это *зам+ок*.", _RU_ROUTE, emphasis=False)

    assert sent == "Это зам+ок."


async def test_a_non_russian_silero_route_removes_stress_marks():
    assert await _silero_sent("Это зам+ок и +окна.", _EN_ROUTE) == "Это замок и окна."


async def test_a_non_russian_silero_route_keeps_every_other_plus():
    text = "C++ and 2+2 and a+b"

    assert await _silero_sent(text, _EN_ROUTE) == text


async def test_the_russian_silero_route_does_not_strip_other_plus_signs():
    sent = await _silero_sent("C++ и a+b", _RU_ROUTE)

    assert sent == "к++ и а+б"


async def test_piper_removes_stress_marks(tmp_path):
    assert await _piper_sent("Это зам+ок и +окна.", tmp_path) == "Это замок и окна."


async def test_piper_keeps_every_other_plus(tmp_path):
    text = "C++ and 2+2 and a+b"

    assert await _piper_sent(text, tmp_path) == text


async def test_piper_removes_a_stress_mark_inside_an_emphasis_marker(tmp_path):
    assert await _piper_sent("Это *зам+ок*.", tmp_path) == "Это замок."


async def test_a_replayed_text_reaches_the_russian_silero_route_with_its_mark():
    model = _RecordingModel()
    engine = SileroEngine(SileroTtsSettings(), model_loader=lambda _: model)

    async def discard(wav_bytes: bytes) -> None:
        return None

    player = ReplayPlayer(TtsSettings(), engine, play=discard)
    await player.replay(TextReply("Это зам+ок на двери."))
    await player.wait_for_pending()

    assert model.texts == ["Это зам+ок на двери."]


@pytest.mark.parametrize(
    "buffer",
    [SpeechUnitBuffer(), SingleLanguageUnitBuffer("ru")],
    ids=["charset", "single-language"],
)
def test_a_stress_mark_neither_splits_a_word_nor_a_sentence(buffer):
    units = buffer.feed("Это зам+ок на двери. А это +окна и з+амок.")
    units.extend(buffer.flush())

    assert [text for text, _ in units] == [
        "Это зам+ок на двери.",
        "А это +окна и з+амок.",
    ]
    assert {language for _, language in units} == {"ru"}
