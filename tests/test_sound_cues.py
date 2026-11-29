import logging
from pathlib import Path

import soundfile as sf

from jarvis.audio.sound_cues import SoundCuePlayer, ensure_generated

CUES = (
    "listening",
    "thinking",
    "speaking",
    "error",
    "clipboard",
    "input_error",
    "mic_sleep",
    "mic_wake",
)


def _paths_in(tmp_path) -> dict[str, Path]:
    return {cue: tmp_path / f"{cue}.wav" for cue in CUES}


def test_ensure_generated_creates_all_missing_cue_files(tmp_path):
    paths = _paths_in(tmp_path)

    ensure_generated(paths)

    for path in paths.values():
        data, sample_rate = sf.read(path)
        assert sample_rate > 0
        assert len(data) > 0


def test_ensure_generated_does_not_overwrite_existing_file(tmp_path):
    (tmp_path / "listening.wav").write_bytes(b"not-really-a-wav-but-untouched")

    ensure_generated(_paths_in(tmp_path))

    assert (
        tmp_path / "listening.wav"
    ).read_bytes() == b"not-really-a-wav-but-untouched"


async def test_play_calls_play_file_with_configured_path(tmp_path):
    paths = _paths_in(tmp_path)
    calls = []

    async def fake_play_file(path: Path) -> None:
        calls.append(path)

    player = SoundCuePlayer(paths, play_file=fake_play_file)

    await player.play("thinking")
    await player.wait_for_pending()  # play() is fire-and-forget - see module docstring

    assert calls == [paths["thinking"]]


async def test_play_calls_play_file_for_each_v1_1_cue(tmp_path):
    paths = _paths_in(tmp_path)
    calls = []

    async def fake_play_file(path: Path) -> None:
        calls.append(path)

    player = SoundCuePlayer(paths, play_file=fake_play_file)

    for cue in ("clipboard", "input_error", "mic_sleep", "mic_wake"):
        await player.play(cue)
    await player.wait_for_pending()

    assert set(calls) == {
        paths["clipboard"],
        paths["input_error"],
        paths["mic_sleep"],
        paths["mic_wake"],
    }


async def test_play_skips_unknown_cue_without_raising():
    calls = []

    async def fake_play_file(path: Path) -> None:
        calls.append(path)

    player = SoundCuePlayer({}, play_file=fake_play_file)

    await player.play("not-a-real-cue")

    assert calls == []


# --- observability (task-10 human review: INFO-level logging was silently
# dropped process-wide - nothing configured a handler for it) --------------


async def test_play_logs_an_info_message_naming_the_cue(tmp_path, caplog):
    async def fake_play_file(path: Path) -> None:
        pass

    player = SoundCuePlayer(_paths_in(tmp_path), play_file=fake_play_file)

    with caplog.at_level(logging.INFO, logger="jarvis.audio.sound_cues"):
        await player.play("input_error")
        await player.wait_for_pending()

    assert any("input_error" in record.message for record in caplog.records)


def test_input_error_cue_is_not_a_single_short_blip(tmp_path):
    """Regression for a human-reported perceptibility issue: the original
    input_error cue was a single 0.1s tone that was not reliably audible
    during manual testing, unlike every other v1.1 cue (all multi-segment
    with a longer total duration). Asserts the regenerated cue is
    meaningfully longer, without pinning down an exact waveform."""
    paths = _paths_in(tmp_path)

    ensure_generated(paths)

    data, sample_rate = sf.read(paths["input_error"])
    assert len(data) / sample_rate > 0.15
