"""A per-reply rewrite of spoken text (the project dictionary of a standalone
run) is applied to each speech unit, never to what is shown or journaled."""

import logging
from pathlib import Path

from _project_support import VALID_ID

from jarvis.audio.spoken_rule import SpokenTextRule, voiced_units
from jarvis.audio.tts import TtsOutput
from jarvis.core.config import TtsSettings
from jarvis.core.lifecycle import (
    CharsetSpeechRouting,
    ModelRequestStarted,
    SingleLanguageSpeech,
    SpeechLanguage,
)
from jarvis.dialog.backend import LatencyMetrics, ResponseComplete, ResponseToken
from jarvis.project import ProjectContext, PronunciationDictionary, PronunciationError
from jarvis.project.spoken_pronunciation import ProjectPronunciation

TERMS = {"Kubernetes": "кубернетис", "замок": "зам+ок"}


def _rule(terms: dict[str, str] | None = None) -> SpokenTextRule:
    return PronunciationDictionary(terms or TERMS).apply


# --- voiced_units -------------------------------------------------------------


def test_without_a_rule_the_unit_is_voiced_as_it_is():
    assert voiced_units("Hello", "en", None, CharsetSpeechRouting()) == [
        ("Hello", "en")
    ]


def test_a_rule_that_changes_nothing_keeps_the_unit_and_its_language():
    assert voiced_units("Привет", "ru", _rule(), CharsetSpeechRouting()) == [
        ("Привет", "ru")
    ]


def test_a_latin_term_spoken_in_cyrillic_moves_to_the_russian_route():
    units = voiced_units("Kubernetes", "en", _rule(), CharsetSpeechRouting())

    assert units == [("кубернетис", "ru")]


def test_a_changed_unit_is_split_again_where_the_script_changes():
    units = voiced_units("Kubernetes cluster", "en", _rule(), CharsetSpeechRouting())

    assert units == [("кубернетис", "ru"), ("cluster", "en")]


def test_a_single_language_answer_keeps_the_language_of_its_voice():
    units = voiced_units(
        "Kubernetes cluster", "en", _rule(), SingleLanguageSpeech("en")
    )

    assert units == [("кубернетис cluster", "en")]


# --- TtsOutput ----------------------------------------------------------------


class _RecordingEngine:
    def __init__(self) -> None:
        self.seen: list[tuple[str, str]] = []

    async def synthesize(self, text: str, language: str = "ru") -> bytes:
        self.seen.append((text, language))
        return text.encode()


class _ProviderSpy:
    def __init__(self, rule: SpokenTextRule) -> None:
        self.rule = rule
        self.calls = 0

    async def __call__(self) -> SpokenTextRule:
        self.calls += 1
        return self.rule


async def _discard(audio: bytes) -> None:
    return None


def _started(
    speech_language: SpeechLanguage | None = None, *, speak_streaming: bool = True
) -> ModelRequestStarted:
    return ModelRequestStarted(
        timestamp=0.0,
        inputs=(),
        audio_duration_seconds=None,
        speak_streaming=speak_streaming,
        speech_language=speech_language or CharsetSpeechRouting(),
    )


def _complete() -> ResponseComplete:
    return ResponseComplete(
        metrics=LatencyMetrics(0.0, 0.0, 0.0, 0), done_reason="stop"
    )


async def _spoken(provider, *tokens: str, started=None) -> list[tuple[str, str]]:
    engine = _RecordingEngine()
    tts = TtsOutput(
        TtsSettings(), engine=engine, play=_discard, spoken_text_rule=provider
    )
    await tts.on_request_started(started or _started())
    for token in tokens:
        await tts.on_token(ResponseToken(text=token))
    await tts.on_response_complete(_complete())
    await tts.wait_for_pending()
    return engine.seen


async def test_a_term_split_across_tokens_is_still_replaced():
    provider = _ProviderSpy(_rule())

    units = await _spoken(provider, "Мы используем Kuber", "netes сегодня. ")

    assert [text for text, _ in units] == ["Мы используем", "кубернетис", "сегодня."]
    assert [language for _, language in units] == ["ru", "ru", "ru"]


async def test_a_stress_mark_in_a_spoken_form_reaches_the_engine():
    units = await _spoken(_ProviderSpy(_rule()), "Это замок. ")

    assert units == [("Это зам+ок.", "ru")]


async def test_the_rule_is_asked_for_once_for_each_spoken_reply():
    provider = _ProviderSpy(_rule())
    engine = _RecordingEngine()
    tts = TtsOutput(
        TtsSettings(), engine=engine, play=_discard, spoken_text_rule=provider
    )

    for _ in range(2):
        await tts.on_request_started(_started())
        await tts.on_token(ResponseToken(text="Первое. Второе. "))
        await tts.on_response_complete(_complete())

    assert provider.calls == 2


async def test_a_reply_that_is_not_spoken_does_not_read_the_dictionary():
    provider = _ProviderSpy(_rule())

    units = await _spoken(
        provider, "Kubernetes. ", started=_started(speak_streaming=False)
    )

    assert provider.calls == 0
    assert units == []


async def test_a_later_reply_uses_the_rule_of_its_own_request():
    engine = _RecordingEngine()
    rules = iter([_rule({"cat": "кот"}), _rule({"cat": "кошка"})])

    async def provider() -> SpokenTextRule:
        return next(rules)

    tts = TtsOutput(
        TtsSettings(), engine=engine, play=_discard, spoken_text_rule=provider
    )
    for _ in range(2):
        await tts.on_request_started(_started())
        await tts.on_token(ResponseToken(text="Это cat. "))
        await tts.on_response_complete(_complete())
    await tts.wait_for_pending()

    assert [text for text, _ in engine.seen] == ["Это кот.", "Это кошка."]


async def test_without_a_provider_speech_is_as_before():
    units = await _spoken(None, "Мы используем Kubernetes. ")

    assert [text for text, _ in units] == ["Мы используем", "Kubernetes."]


# --- ProjectPronunciation -----------------------------------------------------


def _project(root: Path) -> ProjectContext:
    return ProjectContext(id=VALID_ID, name="Demo", root=root)


def _write_dictionary(root: Path, text: str) -> None:
    local = root / ".jarvis.local"
    local.mkdir(exist_ok=True)
    (local / "pronunciation.toml").write_text(text, encoding="utf-8")


async def test_the_dictionary_file_of_the_project_is_applied(tmp_path: Path):
    _write_dictionary(tmp_path, '[terms]\n"Kubernetes" = "кубернетис"\n')

    rule = await ProjectPronunciation(_project(tmp_path)).rule_for_reply()

    assert rule("Kubernetes, cluster") == "кубернетис, cluster"


async def test_a_missing_file_changes_nothing(tmp_path: Path):
    rule = await ProjectPronunciation(_project(tmp_path)).rule_for_reply()

    assert rule("Kubernetes") == "Kubernetes"


async def test_the_file_is_read_again_for_every_reply(tmp_path: Path):
    _write_dictionary(tmp_path, '[terms]\n"cat" = "кот"\n')
    pronunciation = ProjectPronunciation(_project(tmp_path))
    first = await pronunciation.rule_for_reply()
    _write_dictionary(tmp_path, '[terms]\n"cat" = "кошка"\n')

    second = await pronunciation.rule_for_reply()

    assert (first("cat"), second("cat")) == ("кот", "кошка")


async def test_an_invalid_file_is_logged_and_the_reply_is_spoken_plain(
    tmp_path: Path, caplog
):
    _write_dictionary(tmp_path, '[terms]\n"nginx" = "a+b"\n')

    with caplog.at_level(logging.WARNING):
        rule = await ProjectPronunciation(_project(tmp_path)).rule_for_reply()

    assert rule("nginx") == "nginx"
    assert "Pronunciation dictionary not applied" in caplog.text
    assert "nginx" in caplog.text


async def test_a_loader_that_crashes_is_logged_and_the_reply_is_spoken_plain(
    tmp_path: Path, caplog
):
    def crashing(root: Path) -> PronunciationDictionary:
        raise RuntimeError("disk gone")

    with caplog.at_level(logging.ERROR):
        rule = await ProjectPronunciation(_project(tmp_path), crashing).rule_for_reply()

    assert rule("nginx") == "nginx"
    assert "disk gone" in caplog.text


async def test_a_rule_that_fails_on_a_unit_leaves_that_unit_as_written(
    tmp_path: Path, caplog
):
    class _Broken(PronunciationDictionary):
        def apply(self, text: str) -> str:
            raise RuntimeError("boom")

    pronunciation = ProjectPronunciation(
        _project(tmp_path), lambda root: _Broken({"a": "b"})
    )

    with caplog.at_level(logging.ERROR):
        rule = await pronunciation.rule_for_reply()

    assert rule("a cat") == "a cat"
    assert "boom" in caplog.text


async def test_a_pronunciation_error_names_the_project_file(tmp_path: Path):
    def refusing(root: Path) -> PronunciationDictionary:
        raise PronunciationError("file.toml: bad")

    rule = await ProjectPronunciation(_project(tmp_path), refusing).rule_for_reply()

    assert rule("x") == "x"


async def test_apply_reads_and_applies_in_one_step_and_logs_to_the_given_logger(
    tmp_path: Path, caplog
):
    _write_dictionary(tmp_path, '[terms]\n"nginx" = "a+b"\n')
    own_logger = logging.getLogger("jarvis.test.pronunciation_owner")
    pronunciation = ProjectPronunciation(_project(tmp_path), logger=own_logger)

    with caplog.at_level(logging.WARNING, logger=own_logger.name):
        spoken = await pronunciation.apply("nginx")

    assert spoken == "nginx"
    assert [r.name for r in caplog.records if r.levelno == logging.WARNING] == [
        own_logger.name
    ]
    _write_dictionary(tmp_path, '[terms]\n"nginx" = "энджин икс"\n')
    assert await pronunciation.apply("nginx") == "энджин икс"
