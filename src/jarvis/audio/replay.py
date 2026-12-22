"""On-demand replay of a past assistant reply (story-v1.8.2, task 1).

Re-synthesizes stored reply text through the TTS engine when the user asks
to hear it again - no audio is stored. The playback path is a sibling of
TtsOutput, not a reuse of its token-stream entry points: TtsOutput.cancel()
resets per-turn OrderedPlayback/buffer state for a live streaming turn, and
routing replay through that would entangle replay with turn semantics. What
they deliberately share is the process-wide playback_lock (so replay can
never physically overlap live speech or a sound cue on the output device)
and the TtsMuteState (a global TTS-off must silence replay too).

Whether a live turn is currently speaking is not decided here - it is the
Orchestrator's is_busy, checked by the app-level caller. This class only
guards against a second concurrent replay of its own.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum
from functools import partial
from pathlib import Path
from typing import Protocol

import numpy as np
import sounddevice as sd
import soundfile as sf

from jarvis.audio.language_segments import text_language
from jarvis.audio.speech_emphasis import strip_emphasis
from jarvis.audio.speech_language import TtsLanguageMode, resolve_speech_language
from jarvis.audio.tts import SentenceBuffer, TtsEngine, new_speech_units
from jarvis.audio.tts_mute import TtsMuteState
from jarvis.core.config import TtsSettings, TtsVoiceProfile
from jarvis.core.lifecycle import CharsetSpeechRouting, SpeechLanguage
from jarvis.journal.corpus import SPOKEN_DERIVATIVE_METADATA_KEY
from jarvis.journal.events import JournalEvent, JournalEventRef
from jarvis.journal.store import JournalStore

logger = logging.getLogger(__name__)

_SENTENCE_PAUSE_MS = 150


@dataclass(frozen=True)
class TextReply:
    """A playable segment synthesized from stored text (an assistant reply,
    story-v1.8.3), segmented for the speech language it is voiced in."""

    text: str
    speech_language: SpeechLanguage = field(default_factory=CharsetSpeechRouting)
    emphasis_trusted: bool = False
    voice_profile: TtsVoiceProfile | None = None
    lead_in_ms: int = 500
    tail_ms: int = 100


@dataclass(frozen=True)
class VoiceReply:
    """A playable segment decoded from a stored .wav (a voice user turn plays
    its own recording, not a re-synthesis - story-v1.8.3 task 3)."""

    wav_path: Path


PlayItem = TextReply | VoiceReply


@dataclass(frozen=True)
class ReplayProgress:
    """Which reply a running sequence is now playing, or None when the
    sequence has ended or been stopped (story-v1.8.3 task 2). The UI moves the
    now-playing highlight to this reference, or clears it on None."""

    reference: JournalEventRef | None


class ReplayOutcome(Enum):
    STARTED = "started"
    DISABLED = "disabled"
    BUSY = "busy"
    EMPTY = "empty"


def assistant_reply_speech(
    event: JournalEvent, language_mode: TtsLanguageMode
) -> TextReply:
    """What replay speaks for an assistant reply: the stored mode-3 spoken
    derivative when there is one (a partial derivative as stored), else the
    reply text. The expected language comes from the reply text, as in the
    live derivative pass, and the given mode decides the speech language."""
    derivative = event.metadata.get(SPOKEN_DERIVATIVE_METADATA_KEY)
    text = derivative if isinstance(derivative, str) else event.text
    speech_language = resolve_speech_language(language_mode, text_language(event.text))
    return TextReply(text, speech_language)


def reply_speech(
    store: JournalStore, reference: JournalEventRef, language_mode: TtsLanguageMode
) -> TextReply | None:
    """The single 'speech for this turn' accessor (story-v1.8.2 forward
    seam): a past assistant reply's speech for an arbitrary turn, or None
    when the reference is not an assistant reply or its session does not
    exist."""
    replay = store.read_session(reference.session_id)
    for record in replay.records:
        if record.reference == reference:
            if record.event.role != "assistant":
                return None
            return assistant_reply_speech(record.event, language_mode)
    return None


class _OutputStream(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def abort(self) -> None: ...
    def close(self) -> None: ...


StreamFactory = Callable[
    [int, int, Callable[..., None], Callable[[], None]], _OutputStream
]


def _default_stream_factory(
    samplerate: int,
    channels: int,
    callback: Callable[..., None],
    finished_callback: Callable[[], None],
) -> _OutputStream:
    return sd.OutputStream(
        samplerate=samplerate,
        channels=channels,
        dtype="float32",
        callback=callback,
        finished_callback=finished_callback,
    )


FrameLoader = Callable[[], Awaitable[np.ndarray]]


class PausablePlayback:
    """One output stream per reply. The audio thread consumes one PCM
    buffer at a time. The event loop fills one lookahead slot, then waits
    until the callback takes it before starting any more synthesis.
    """

    def __init__(
        self,
        frames: np.ndarray,
        samplerate: int,
        playback_lock: asyncio.Lock,
        stream_factory: StreamFactory | None = None,
    ) -> None:
        self._frames: np.ndarray | None = frames
        self._offset = 0
        self._last = True
        self._pending: tuple[np.ndarray, bool] | None = None
        self._taken = asyncio.Event()
        self._samplerate = int(samplerate)
        self._channels = 1 if frames.ndim == 1 else int(frames.shape[1])
        self._lock = playback_lock
        self._stream_factory = stream_factory or _default_stream_factory
        self._pos = 0
        self._paused = False
        self._stopped = False
        self._underflows = 0
        self._first_underflow_frame = 0
        self._stream: _OutputStream | None = None
        self._finished = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def position(self) -> int:
        return self._pos

    @property
    def is_paused(self) -> bool:
        return self._paused

    async def play_to_completion(self, following: tuple[FrameLoader, ...] = ()) -> None:
        self._last = not following
        self._loop = asyncio.get_running_loop()
        async with self._lock:
            self._stream = self._stream_factory(
                self._samplerate, self._channels, self._callback, self._on_finished
            )
            self._stream.start()
            try:
                if following:
                    await self._play_with_lookahead(following)
                else:
                    await self._finished.wait()
            finally:
                self._stream.close()
                self._stream = None
                if self._underflows:
                    logger.warning(
                        "Playback output_underflow count=%d first_frame=%d rate=%d",
                        self._underflows,
                        self._first_underflow_frame,
                        self._samplerate,
                    )

    async def _play_with_lookahead(self, following: tuple[FrameLoader, ...]) -> None:
        producer = asyncio.create_task(self._prefetch(following))
        try:
            await self._finished.wait()
            if producer.done():
                producer.result()
        finally:
            producer.cancel()
            await asyncio.gather(producer, return_exceptions=True)

    async def _prefetch(self, following: tuple[FrameLoader, ...]) -> None:
        for index, load in enumerate(following, start=1):
            try:
                data = await load()
            except Exception:
                # Drain the current sentence before reporting a synthesis error.
                self._pending = (np.empty(0, dtype="float32"), True)
                raise
            last = index == len(following)
            self._pending = (data, last)
            if not last:
                await self._taken.wait()
                self._taken.clear()

    def pause(self) -> None:
        if self._stream is not None and not self._paused and not self._stopped:
            self._paused = True
            self._stream.stop()

    def resume(self) -> None:
        if self._stream is not None and self._paused and not self._stopped:
            self._paused = False
            self._stream.start()

    def stop(self) -> None:
        self._stopped = True
        if self._stream is not None:
            self._stream.abort()
        self._on_finished()

    def _callback(
        self,
        outdata: np.ndarray,
        frames: int,
        _time: object,
        status: sd.CallbackFlags | None,
    ) -> None:
        if status is not None and status.output_underflow:
            if not self._underflows:
                self._first_underflow_frame = self._pos
            self._underflows += 1
        if self._stopped:
            raise sd.CallbackStop
        written = 0
        while written < frames:
            if self._frames is None and not self._advance():
                outdata[written:] = 0
                return
            written += self._copy_frames(outdata[written:], frames - written)
            if self._frames is None and self._last:
                outdata[written:] = 0
                raise sd.CallbackStop

    def _advance(self) -> bool:
        pending = self._pending
        if pending is None:
            return False
        self._frames, self._last = pending
        self._pending = None
        if not self._last:
            assert self._loop is not None
            self._loop.call_soon_threadsafe(self._taken.set)
        return True

    def _copy_frames(self, outdata: np.ndarray, frames: int) -> int:
        data = self._frames
        assert data is not None
        take = min(frames, len(data) - self._offset)
        if take:
            chunk = data[self._offset : self._offset + take]
            if self._channels == 1:
                outdata[:take, 0] = chunk
            else:
                outdata[:take] = chunk
            self._pos += take
            self._offset += take
        if self._offset == len(data):
            self._frames = None
            self._offset = 0
        return take

    def _on_finished(self) -> None:
        if (
            self._paused
            and not self._stopped
            and (self._frames is not None or not self._last)
        ):
            return
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._finished.set)
        else:
            self._finished.set()


class ReplayRun:
    """One started replay run, told apart from any run that follows it. Waiting
    on it, asking whether it was cancelled, and cancelling, pausing, or
    resuming it all concern this run only, however soon the player starts
    another."""

    def __init__(self, task: asyncio.Task, player: ReplayPlayer) -> None:
        self._task = task
        self._player = player

    @property
    def cancelled(self) -> bool:
        """Whether the run ended by cancellation, whoever cancelled it: this
        handle or the player-wide cancel()."""
        return self._task.cancelled()

    async def wait(self) -> None:
        """Returns when the run has ended, cancelled or not; raises the
        failure of a run that failed. Cancelling the waiter never cancels the
        run."""
        await asyncio.wait({self._task})
        if not self._task.cancelled():
            self._task.result()

    def cancel(self) -> bool:
        """Stops this run. Returns whether there was a running run to stop."""
        return self._player._cancel_run(self._task)

    def pause(self) -> bool:
        """Suspends this run's current clip. Returns whether there was a
        playing clip of this run to pause."""
        return self._player._pause_run(self._task)

    def resume(self) -> bool:
        """Continues this run's paused clip. Returns whether there was a paused
        clip of this run to resume."""
        return self._player._resume_run(self._task)


class ReplayRunSlot:
    """The run one owner started last, so controls that arrive later as
    separate requests (the Journal's Stop, Pause, Resume) reach that run only,
    never whatever the shared player is playing by then."""

    def __init__(self) -> None:
        self._run: ReplayRun | None = None

    def hold(self, run: ReplayRun) -> None:
        self._run = run

    def cancel(self) -> bool:
        return self._run is not None and self._run.cancel()

    def pause(self) -> bool:
        return self._run is not None and self._run.pause()

    def resume(self) -> bool:
        return self._run is not None and self._run.resume()


class ReplayPlayer:
    def __init__(
        self,
        settings: TtsSettings,
        engine: TtsEngine,
        play: Callable[[bytes], Awaitable[None]] | None = None,
        playback_lock: asyncio.Lock | None = None,
        mute_state: TtsMuteState | None = None,
        stream_factory: StreamFactory | None = None,
    ) -> None:
        self._settings = settings
        self._engine = engine
        self._playback_lock = playback_lock or asyncio.Lock()
        self._mute_state = mute_state
        self._custom_play = play
        self._stream_factory = stream_factory
        self._current_playback: PausablePlayback | None = None
        self._task: asyncio.Task | None = None

    @property
    def is_active(self) -> bool:
        return self._task is not None and not self._task.done()

    async def replay(self, reply: TextReply) -> ReplayOutcome:
        return await self.replay_items([reply])

    async def replay_many(
        self,
        texts: list[str],
        on_reply_start: Callable[[int], Awaitable[None]] | None = None,
    ) -> ReplayOutcome:
        return await self.replay_items(
            [TextReply(text) for text in texts], on_reply_start
        )

    async def replay_items(
        self,
        items: list[PlayItem],
        on_reply_start: Callable[[int], Awaitable[None]] | None = None,
    ) -> ReplayOutcome:
        started = self.start_run(items, on_reply_start)
        if isinstance(started, ReplayRun):
            return ReplayOutcome.STARTED
        return started

    def start_run(
        self,
        items: list[PlayItem],
        on_reply_start: Callable[[int], Awaitable[None]] | None = None,
    ) -> ReplayRun | ReplayOutcome:
        """Plays a heterogeneous run of replies back to back as one logical
        replay (a single task, so is_active spans the whole run and cancel()
        ends all of it - story-v1.8.3). A TextReply is synthesized (segmented
        on its own so speech units never carry across a boundary); a VoiceReply
        plays its stored .wav directly. on_reply_start(index) is awaited just
        before a reply's audio starts, where index is that reply's position in
        items, so a caller can follow which reply is now playing. A VoiceReply
        whose wav is unreadable is skipped (no on_reply_start) and the run
        continues.

        Returns a ReplayRun bound to the started run, or the ReplayOutcome
        that says why nothing started. A caller that must tell its own run
        from a later one (another replay may start the moment this ends)
        holds the handle instead of asking the player."""
        if self._mute_state is not None and not self._mute_state.enabled:
            return ReplayOutcome.DISABLED
        if self.is_active:
            return ReplayOutcome.BUSY
        groups: list[tuple[int, PlayItem, list[tuple[str, str]]]] = []
        for index, item in enumerate(items):
            if isinstance(item, TextReply):
                units = self._segment(item)
                if units:
                    groups.append((index, item, units))
            else:
                groups.append((index, item, []))
        if not groups:
            return ReplayOutcome.EMPTY
        task = asyncio.create_task(self._run(groups, on_reply_start))
        self._task = task
        return ReplayRun(task, self)

    @property
    def is_paused(self) -> bool:
        return self._current_playback is not None and self._current_playback.is_paused

    def cancel(self) -> bool:
        """Stops an in-progress replay. Wired to the same Ctrl+Alt+I
        interrupt path that stops a live turn (story-v1.8.2). Returns
        whether there was a replay to cancel; safe to call when idle."""
        if self._task is None:
            return False
        return self._cancel_run(self._task)

    def _cancel_run(self, task: asyncio.Task) -> bool:
        # A task that is not done is the player's current run, so its
        # playback is the one playing; a finished run's handle lands here too
        # and must not touch whatever runs now.
        if task.done():
            return False
        if self._current_playback is not None:
            self._current_playback.stop()
        task.cancel()
        return True

    def _is_current_run(self, task: asyncio.Task) -> bool:
        return task is self._task and not task.done()

    def _pause_run(self, task: asyncio.Task) -> bool:
        return self._is_current_run(task) and self.pause()

    def _resume_run(self, task: asyncio.Task) -> bool:
        return self._is_current_run(task) and self.resume()

    def pause(self) -> bool:
        """Suspends the current clip at its playback position (story-v1.8.3).
        Returns whether there was a playing clip to pause."""
        if self._current_playback is None or self._current_playback.is_paused:
            return False
        self._current_playback.pause()
        return True

    def resume(self) -> bool:
        """Continues a paused clip from its held position (story-v1.8.3).
        Returns whether there was a paused clip to resume."""
        if self._current_playback is None or not self._current_playback.is_paused:
            return False
        self._current_playback.resume()
        return True

    async def wait_for_pending(self) -> None:
        if self._task is None:
            return
        with contextlib.suppress(asyncio.CancelledError):
            await self._task

    async def _run(
        self,
        groups: list[tuple[int, PlayItem, list[tuple[str, str]]]],
        on_reply_start: Callable[[int], Awaitable[None]] | None,
    ) -> None:
        for index, item, units in groups:
            if isinstance(item, VoiceReply):
                audio = self._read_voice_wav(item.wav_path)
                if audio is None:
                    continue
                if on_reply_start is not None:
                    await on_reply_start(index)
                await self._play(audio)
                continue
            if on_reply_start is not None:
                await on_reply_start(index)
            await self._play_reply(item, units)

    async def _synthesize(self, item: TextReply, unit: tuple[str, str]) -> bytes:
        text, language = unit
        profile = item.voice_profile
        speaker = profile.speakers.get(language) if profile else None
        if speaker is None:
            return await self._engine.synthesize(text, language)
        return await self._engine.synthesize(text, language, speaker=speaker)

    async def _play_reply(self, item: TextReply, units: list[tuple[str, str]]) -> None:
        if self._custom_play is not None:
            for unit in units:
                await self._custom_play(await self._synthesize(item, unit))
            return
        wav = await self._synthesize(item, units[0])
        data, rate = sf.read(io.BytesIO(wav), dtype="float32")
        if len({language for _, language in units}) > 1:
            # A bilingual reply may switch between Piper and Silero.
            rate_out = 48000
            data = _speech_frames(data, rate, rate_out)
            rate = rate_out
        following = tuple(
            partial(self._next_frames, item, unit, rate, index == len(units) - 1)
            for index, unit in enumerate(units[1:], start=1)
        )
        data = _pad_frames(
            data, rate, item.lead_in_ms, _tail_ms(item, units[0][0], not following)
        )
        await self._play_frames(data, rate, following)

    async def _next_frames(
        self, item: TextReply, unit: tuple[str, str], rate: int, last: bool
    ) -> np.ndarray:
        wav = await self._synthesize(item, unit)
        data, source_rate = sf.read(io.BytesIO(wav), dtype="float32")
        data = _speech_frames(data, source_rate, rate)
        tail_ms = _tail_ms(item, unit[0], last)
        return _pad_frames(data, rate, 0, tail_ms) if tail_ms else data

    def _read_voice_wav(self, path: Path) -> bytes | None:
        """Reads a voice turn's stored wav for direct playback, validating it
        decodes. A missing or corrupt file is skipped (logged), not fatal, so
        the sequence continues (story-v1.8.3 task 3)."""
        try:
            data = path.read_bytes()
            sf.read(io.BytesIO(data), dtype="float32")
        except (OSError, sf.SoundFileError) as error:
            logger.warning("Skipping unplayable voice reply %s: %s", path, error)
            return None
        return data

    def _segment(self, reply: TextReply) -> list[tuple[str, str]]:
        buffer = new_speech_units(reply.speech_language, self._settings)
        text = reply.text if reply.emphasis_trusted else strip_emphasis(reply.text)
        units = buffer.feed(text)
        units.extend(buffer.flush())
        return units

    async def _play(self, wav_bytes: bytes) -> None:
        if self._custom_play is not None:
            await self._custom_play(wav_bytes)
            return
        data, sample_rate = sf.read(io.BytesIO(wav_bytes), dtype="float32")
        await self._play_frames(data, sample_rate, ())

    async def _play_frames(
        self, data: np.ndarray, sample_rate: int, following: tuple[FrameLoader, ...]
    ) -> None:
        playback = PausablePlayback(
            data, sample_rate, self._playback_lock, stream_factory=self._stream_factory
        )
        self._current_playback = playback
        try:
            await playback.play_to_completion(following)
        finally:
            self._current_playback = None


def _tail_ms(item: TextReply, text: str, last: bool) -> int:
    if last:
        return item.tail_ms
    # Language switches also split speech units. Use the sentence buffer's
    # punctuation and abbreviation rules with a trailing word boundary.
    return _SENTENCE_PAUSE_MS if SentenceBuffer().feed(text + " ") else 0


def _pad_frames(data: np.ndarray, rate: int, lead_ms: int, tail_ms: int) -> np.ndarray:
    before = round(rate * lead_ms / 1000)
    after = round(rate * tail_ms / 1000)
    return np.pad(data, [(before, after)] + [(0, 0)] * (data.ndim - 1))


def _speech_frames(data: np.ndarray, source_rate: int, rate: int) -> np.ndarray:
    if source_rate == rate:
        return data
    import torch
    import torchaudio

    samples = torch.from_numpy(data.T)
    return torchaudio.functional.resample(samples, source_rate, rate).numpy().T


class SequencePlayer:
    """Plays a session's playable turns from a chosen event forward: assistant
    replies (re-synthesized) and voice user turns (their stored .wav played
    directly) interleaved in journal order (story-v1.8.3 tasks 2-3). It knows
    the journal; the ReplayPlayer owns the single-task playback loop so
    pause/resume/cancel and busy rejection keep their v1.8.2 semantics at the
    grain of the whole sequence."""

    def __init__(
        self,
        store: JournalStore,
        player: ReplayPlayer,
        language_mode: TtsLanguageMode,
    ) -> None:
        self._store = store
        self._player = player
        self._language_mode = language_mode

    def _play_item(self, event: JournalEvent) -> PlayItem | None:
        """The playable source for one event (story-v1.8.3 task 3 accessor):
        an assistant reply's speech to synthesize (see
        assistant_reply_speech), a voice user turn's stored wav to play
        directly, or None for a typed-user or system event."""
        if event.role == "assistant":
            return assistant_reply_speech(event, self._language_mode)
        if event.role == "user" and event.source == "voice":
            wav = next(
                (name for name in event.media if name.lower().endswith(".wav")), None
            )
            if wav is None:
                return None
            try:
                return VoiceReply(self._store.media_path(event.session_id, wav))
            except ValueError:
                return None
        return None

    async def play_from(
        self,
        start: JournalEventRef,
        on_segment: Callable[[JournalEventRef], Awaitable[None]] | None = None,
    ) -> ReplayOutcome:
        """Plays every playable turn from start forward. on_segment(ref) is
        awaited as each turn begins so the UI can move the now-playing
        highlight across rows before its audio starts (story-v1.8.3)."""
        started = self.start_from(start, on_segment)
        if isinstance(started, ReplayRun):
            return ReplayOutcome.STARTED
        return started

    def start_from(
        self,
        start: JournalEventRef,
        on_segment: Callable[[JournalEventRef], Awaitable[None]] | None = None,
    ) -> ReplayRun | ReplayOutcome:
        """play_from() that hands back the started run (see
        ReplayPlayer.start_run)."""
        replay = self._store.read_session(start.session_id)
        items: list[PlayItem] = []
        refs: list[JournalEventRef] = []
        for record in replay.records:
            if record.reference.event_position < start.event_position:
                continue
            item = self._play_item(record.event)
            if item is None:
                continue
            items.append(item)
            refs.append(record.reference)
        on_reply_start = None
        if on_segment is not None:

            async def on_reply_start(index: int) -> None:
                await on_segment(refs[index])

        return self._player.start_run(items, on_reply_start=on_reply_start)
