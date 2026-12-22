"""Where a `+` stress mark survives: only on a Silero route whose language is
ru. Every engine and the speech unit buffers are fed text with marks; the model
or voice behind them is a recorder."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
import torch

from jarvis.audio.replay import ReplayPlayer, TextReply
from jarvis.audio.tts import SingleLanguageUnitBuffer, SpeechUnitBuffer
from jarvis.audio.tts_piper import PiperEngine
from jarvis.audio.tts_silero import PackageSileroModel, SileroEngine
from jarvis.core.config import PiperTtsSettings, SileroTtsSettings, TtsSettings
from jarvis.core.runtime_paths import piper_paths
from jarvis.project.pronunciation_loading import load_pronunciation

_RU_ROUTE = {}
_EN_ROUTE = {"model": "v3_en", "language": "en", "speaker": "en_0"}


@pytest.fixture(autouse=True)
def shared_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr("jarvis.audio.tts_silero.app_home", lambda: tmp_path)
    return tmp_path / "pronunciation.toml"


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


@pytest.mark.parametrize("put_accent", [True, False])
@pytest.mark.parametrize("speaker", ["xenia", "eugene"])
async def test_unmarked_journal_replay_applies_stress_only_at_synthesis(
    shared_file: Path, speaker: str, put_accent: bool
):
    shared_file.write_text(
        '[terms]\n"Джарвис" = "Дж+арвис"\n'
        '"высоты голоса" = "высот+ы г+олоса"\n'
        '"голоса актёров" = "голос+а актёров"\n',
        encoding="utf-8",
    )
    source = (
        "Джарвис говорит чуть быстрее без изменения высоты голоса. "
        "За дверью слышны голоса актёров. Я слышу голоса."
    )
    reply = TextReply(source)
    route = SileroTtsSettings(
        model="v5_6_ru", speaker=speaker, put_accent=put_accent, put_yo=False
    )
    model = Mock()
    model.apply_tts.return_value = torch.zeros(100)
    engine = SileroEngine(route, model_loader=lambda r: PackageSileroModel(model, r))

    async def discard(wav_bytes: bytes) -> None:
        return None

    player = ReplayPlayer(TtsSettings(), engine, play=discard)
    await player.replay(reply)
    await player.wait_for_pending()

    assert reply.text == source
    sentences = [
        "Дж+арвис говорит чуть быстрее без изменения высот+ы г+олоса.",
        "За дверью слышны голос+а актёров.",
        "Я слышу голоса.",
    ]
    options = {
        "speaker": speaker,
        "sample_rate": 48000,
        "put_accent": put_accent,
        "put_yo": False,
    }
    if speaker == "xenia":
        assert model.apply_tts.call_args_list == [
            call(
                ssml_text=f'<speak><prosody rate="105%">{s}</prosody></speak>',
                **options,
            )
            for s in sentences
        ]
    else:
        assert model.apply_tts.call_args_list == [
            call(text=s, **options) for s in sentences
        ]


async def test_shared_terms_match_normalized_whole_words_longest_first(shared_file):
    shared_file.write_text(
        '[terms]\n"апи" = "ап+и"\n"пять" = "п+ять"\n'
        '"окна" = "окн+а"\n"окна дома" = "+окна д+ома"\n'
        '"окна. Дома" = "не объединять"\n',
        encoding="utf-8",
    )
    sent = await _silero_sent(
        "API, 5, ОКНА дома, окнам, (окна). Окна. Дома.", _RU_ROUTE
    )

    assert sent == "ап+и, п+ять, +окна д+ома, окнам, (окн+а). окн+а. Дома."


@pytest.mark.parametrize(
    ("prefix", "ending"), [('"', '."'), ("«", "!»"), ("(", "?)"), ("(«", "…»)")]
)
async def test_a_shared_term_cannot_span_a_quoted_sentence(shared_file, prefix, ending):
    shared_file.write_text(
        f"""[terms]
'стоп{ending} Затем' = 'замена'
'Затем' = 'Зат+ем'
""",
        encoding="utf-8",
    )
    sent = await _silero_sent(f"Он сказал {prefix}стоп{ending} Затем ушёл.", _RU_ROUTE)

    assert sent == f"Он сказал {prefix}стоп{ending} Зат+ем ушёл."


@pytest.mark.parametrize("emphasis", [True, False])
async def test_explicit_stress_protects_the_whole_word_but_not_its_neighbors(
    shared_file, emphasis
):
    shared_file.write_text(
        '[terms]\n"окна" = "окн+а"\n"Джарвис" = "Дж+арвис"\n'
        '"зам" = "з+ам"\n"ок" = "+ок"\n',
        encoding="utf-8",
    )
    sent = await _silero_sent(
        "*+окна*, Джарв+ис, зам+ок, Джарвис, C++ и 2+2.", _RU_ROUTE, emphasis=emphasis
    )

    first = "*+окна*" if emphasis else "+окна"
    assert sent == f"{first}, Джарв+ис, зам+ок, Дж+арвис, к++ и два+два."
    marked = await _silero_sent("Это *Джарвис*.", _RU_ROUTE, emphasis=emphasis)
    assert marked == ("Это *Дж+арвис*." if emphasis else "Это Дж+арвис.")


async def test_project_stress_wins_and_shared_edits_wait_for_the_next_engine(
    shared_file, tmp_path
):
    project = tmp_path / ".jarvis.local"
    project.mkdir()
    (project / "pronunciation.toml").write_text(
        '[terms]\n"окна" = "+окна"\n', encoding="utf-8"
    )
    shared_file.write_text('[terms]\n"окна" = "окн+а"\n', encoding="utf-8")
    model = _RecordingModel()
    engine = SileroEngine(SileroTtsSettings(), model_loader=lambda _: model)
    await engine.synthesize(load_pronunciation(tmp_path).apply("Это окна."))
    shared_file.write_text('[terms]\n"окна" = "+окна"\n', encoding="utf-8")
    await engine.synthesize("Это окна.")

    assert model.texts == ["Это +окна.", "Это окн+а."]
    assert await _silero_sent("Это окна.", _RU_ROUTE) == "Это +окна."


async def test_no_shared_file_is_silent_and_non_russian_routes_never_read_it(
    shared_file, caplog
):
    assert await _silero_sent("Джарвис.", _RU_ROUTE) == "Джарвис."
    shared_file.write_text("invalid TOML", encoding="utf-8")
    assert await _silero_sent("Джарвис.", _EN_ROUTE) == "Джарвис."
    assert not caplog.records


@pytest.mark.parametrize(
    "content",
    [
        None,
        b"\xff",
        b"#" * (64 * 1024 + 1),
        b"[terms",
        b'[terms]\n"private_term" = "private+value"',
        b"[terms]\nx = " + b"9" * 4500,
        b"[terms]\nx = " + b"[" * 1100 + b"0" + b"]" * 1100,
    ],
    ids=[
        "unreadable",
        "encoding",
        "size",
        "syntax",
        "invalid-term",
        "integer",
        "depth",
    ],
)
async def test_bad_shared_file_warns_once_without_disclosing_text(
    shared_file, caplog, content
):
    if content is None:
        shared_file.mkdir()
    else:
        shared_file.write_bytes(content)
    model = _RecordingModel()
    engine = SileroEngine(SileroTtsSettings(), model_loader=lambda _: model)
    await engine.synthesize("Личное.")
    await engine.synthesize("Джарвис.")

    assert model.texts == ["Личное.", "Джарвис."]
    (warning,) = caplog.records
    assert warning.levelname == "WARNING"
    assert "pronunciation.toml" in warning.getMessage()
    assert "private" not in caplog.text
    assert "Личное" not in caplog.text
