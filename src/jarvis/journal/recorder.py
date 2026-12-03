from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime

from jarvis.core.bus import EventBus
from jarvis.journal.corpus import (
    SPOKEN_DERIVATIVE_INTERRUPTED_METADATA_KEY,
    SPOKEN_DERIVATIVE_METADATA_KEY,
    SPOKEN_DERIVATIVE_TRUNCATED_METADATA_KEY,
)
from jarvis.journal.events import (
    JournalEvent,
    JournalEventAppended,
    JSONValue,
    TurnOutcome,
    new_session_id,
)
from jarvis.journal.external_canvas import (
    CALLER_METADATA_KEY,
    GUIDANCE_METADATA_KEY,
    MCP_CANVAS_SOURCE,
    SPEECH_ORIGIN_METADATA_KEY,
    SPEECH_STATUS_METADATA_KEY,
    ExternalCanvasCaller,
    SpeechOrigin,
    SpeechStatus,
)
from jarvis.journal.fork import ForkSeedDropReport
from jarvis.journal.gate_refusal import (
    BLOCKED_TOOL_METADATA_KEY,
    GATE_SOURCE,
    TAINTING_TOOL_METADATA_KEY,
    gate_refusal_text,
)
from jarvis.journal.proxy_exchange import (
    DECISION_METADATA_KEY,
    DOUBT_KINDS_METADATA_KEY,
    FORCED_METADATA_KEY,
    INCOMPLETE_METADATA_KEY,
    METHODS_METADATA_KEY,
    NOTICE_DETAIL_METADATA_KEY,
    NOTICE_KIND_METADATA_KEY,
    ORIGIN_METADATA_KEY,
    ORIGIN_TYPED,
    ORIGIN_VOICE,
    PROXY_ANSWER_SOURCE,
    PROXY_HEARD_SOURCE,
    PROXY_NOTICE_SOURCE,
    PROXY_SENT_SOURCE,
    RAW_TRANSCRIPT_METADATA_KEY,
    RESPONSE_MODE_METADATA_KEY,
    UNRESOLVED_METADATA_KEY,
)
from jarvis.journal.session_project import SessionProjectLabeled
from jarvis.journal.store import JournalStore
from jarvis.project import ProjectContext


class JournalRecorder:
    def __init__(
        self,
        store: JournalStore,
        *,
        enabled: bool = True,
        bus: EventBus | None = None,
        clock: Callable[[], datetime] | None = None,
        logger: logging.Logger | None = None,
        process_project_id: str | None = None,
    ) -> None:
        """process_project_id is the project a whole standalone run works in:
        every session this recorder starts is labelled with it before its
        first event. A fork whose source session carries a label keeps that
        label."""
        self._store = store
        self._enabled = enabled
        self._bus = bus
        self._clock = clock or (lambda: datetime.now().astimezone())
        self._logger = logger or logging.getLogger(__name__)
        self._session_id: str | None = None
        self._session_project_id: str | None = None
        self._process_project_id = process_project_id
        self._awaiting_process_label: set[str] = set()
        self._session_routing_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()
        self._tail: asyncio.Task[None] | None = None
        self._media_counter = 0

    @property
    def session_id(self) -> str | None:
        return self._session_id

    async def record_voice_user(
        self, wav_bytes: bytes, *, screenshot_png_bytes: bytes | None = None
    ) -> None:
        if not self._enabled:
            return
        timestamp = self._now()
        session_id = self._session(timestamp)
        media_name = self._next_media_name(timestamp, ".wav")
        screenshot_name = (
            self._next_media_name(timestamp, ".png")
            if screenshot_png_bytes is not None
            else None
        )
        self._schedule(
            self._write_voice_user(
                session_id=session_id,
                timestamp=timestamp,
                media_name=media_name,
                wav_bytes=bytes(wav_bytes),
                screenshot_name=screenshot_name,
                screenshot_png_bytes=(
                    bytes(screenshot_png_bytes)
                    if screenshot_png_bytes is not None
                    else None
                ),
            )
        )

    async def record_text_user(self, text: str, *, source: str = "text") -> None:
        if not self._enabled:
            return
        timestamp = self._now()
        session_id = self._session(timestamp)
        self._schedule(
            self._append_event(
                session_id=session_id,
                timestamp=timestamp,
                source=source,
                role="user",
                text=text,
                media=(),
            )
        )

    async def record_assistant(
        self,
        text: str,
        *,
        outcome: TurnOutcome | None = None,
        spoken_derivative: str | None = None,
        spoken_derivative_interrupted: bool = False,
        spoken_derivative_truncated: bool = False,
    ) -> None:
        if not self._enabled:
            return
        timestamp = self._now()
        session_id = self._session(timestamp)
        metadata: dict[str, JSONValue] = (
            {"outcome": outcome.value} if outcome is not None else {}
        )
        # Additive, same event: a spoken derivative is a rendering of this
        # turn, not a second assistant turn - metadata, not a new
        # JournalEvent, keeps the append-only invariant and keeps it out of
        # the retrieval corpus, which indexes event.text only (see
        # HistoryCorpusRepository._effective_text) - same reason "outcome"
        # above is metadata and not text.
        if spoken_derivative is not None:
            metadata[SPOKEN_DERIVATIVE_METADATA_KEY] = spoken_derivative
        # Deliberately not folded into `outcome`: outcome describes `text`
        # (the turn's own answer), which is complete here regardless - only
        # the derivative rendering was cut short. Reusing outcome for that
        # would make every consumer that does not know about this narrower
        # case misreport a complete answer as unfinished. The same holds
        # for a derivative cut at its own length cap.
        if spoken_derivative_interrupted:
            metadata[SPOKEN_DERIVATIVE_INTERRUPTED_METADATA_KEY] = True
        if spoken_derivative_truncated:
            metadata[SPOKEN_DERIVATIVE_TRUNCATED_METADATA_KEY] = True
        self._schedule(
            self._append_event(
                session_id=session_id,
                timestamp=timestamp,
                source="assistant",
                role="assistant",
                text=text,
                media=(),
                metadata=metadata,
            )
        )

    async def record_external_canvas(
        self,
        canvas: str,
        *,
        speech_origin: SpeechOrigin,
        speech_status: SpeechStatus,
        caller: ExternalCanvasCaller | None = None,
        guidance: str | None = None,
        spoken_derivative: str | None = None,
        spoken_derivative_truncated: bool = False,
        project: ProjectContext | None = None,
    ) -> None:
        """Journals one external canvas. It goes to the current session when
        that session belongs to the canvas's project (no project counts as a
        project of its own); otherwise it opens a new session, labelled with
        the project before its first event."""
        if speech_origin is SpeechOrigin.VERBATIM and spoken_derivative is not None:
            raise ValueError(
                "a verbatim canvas has no spoken derivative: it would duplicate "
                "the canonical text in the locator index"
            )
        if spoken_derivative_truncated and spoken_derivative is None:
            raise ValueError("a truncation flag needs a spoken derivative to describe")
        if not self._enabled:
            return
        timestamp = self._now()
        session_id = await self._session_of_project(
            timestamp, project.id if project is not None else None
        )
        metadata: dict[str, JSONValue] = {
            CALLER_METADATA_KEY: (caller or ExternalCanvasCaller()).to_metadata(),
            SPEECH_ORIGIN_METADATA_KEY: speech_origin.value,
            # Not folded into a turn outcome, for the reason record_assistant()
            # documents: the canvas is complete whatever happened to its speech.
            SPEECH_STATUS_METADATA_KEY: speech_status.value,
        }
        if guidance is not None:
            metadata[GUIDANCE_METADATA_KEY] = guidance
        # Same key record_assistant() uses, so the locator index and replay
        # read an external canvas's derivative exactly like Jarvis's own.
        if spoken_derivative is not None:
            metadata[SPOKEN_DERIVATIVE_METADATA_KEY] = spoken_derivative
        if spoken_derivative_truncated:
            metadata[SPOKEN_DERIVATIVE_TRUNCATED_METADATA_KEY] = True
        self._schedule(
            self._append_event(
                session_id=session_id,
                timestamp=timestamp,
                source=MCP_CANVAS_SOURCE,
                role="assistant",
                text=canvas,
                media=(),
                metadata=metadata,
            )
        )

    async def record_proxy_heard(
        self,
        text: str,
        *,
        decision: str,
        doubt_kinds: tuple[str, ...],
        wav_bytes: bytes | None = None,
        raw_transcript: str | None = None,
    ) -> None:
        if not self._enabled:
            return
        timestamp = self._now()
        session_id = self._session(timestamp)
        metadata: dict[str, JSONValue] = {
            ORIGIN_METADATA_KEY: ORIGIN_TYPED if wav_bytes is None else ORIGIN_VOICE,
            DECISION_METADATA_KEY: decision,
            DOUBT_KINDS_METADATA_KEY: list(doubt_kinds),
        }
        if raw_transcript is not None:
            metadata[RAW_TRANSCRIPT_METADATA_KEY] = raw_transcript
        media_name = (
            self._next_media_name(timestamp, ".wav") if wav_bytes is not None else None
        )
        self._schedule(
            self._write_proxy_heard(
                session_id=session_id,
                timestamp=timestamp,
                text=text,
                metadata=metadata,
                media_name=media_name,
                wav_bytes=bytes(wav_bytes) if wav_bytes is not None else None,
            )
        )

    async def record_proxy_sent(
        self, text: str, *, message_count: int, forced: bool = False
    ) -> None:
        metadata: dict[str, JSONValue] = {"message_count": message_count}
        if forced:
            metadata[FORCED_METADATA_KEY] = True
        await self._record_proxy_event(
            source=PROXY_SENT_SOURCE, role="system", text=text, metadata=metadata
        )

    async def record_proxy_answer(
        self,
        text: str,
        *,
        methods: tuple[str, ...],
        unresolved_placeholders: bool,
        incomplete: bool,
        response_mode: str,
        spoken_derivative: str | None = None,
    ) -> None:
        metadata: dict[str, JSONValue] = {
            METHODS_METADATA_KEY: list(methods),
            UNRESOLVED_METADATA_KEY: unresolved_placeholders,
            INCOMPLETE_METADATA_KEY: incomplete,
            RESPONSE_MODE_METADATA_KEY: response_mode,
        }
        if spoken_derivative is not None:
            metadata[SPOKEN_DERIVATIVE_METADATA_KEY] = spoken_derivative
        await self._record_proxy_event(
            source=PROXY_ANSWER_SOURCE,
            role="assistant",
            text=text,
            metadata=metadata,
        )

    async def record_proxy_notice(self, kind: str, detail: JSONValue) -> None:
        await self._record_proxy_event(
            source=PROXY_NOTICE_SOURCE,
            role="system",
            text="",
            metadata={
                NOTICE_KIND_METADATA_KEY: kind,
                NOTICE_DETAIL_METADATA_KEY: detail,
            },
        )

    async def record_gate_refusal(
        self, *, blocked_tool: str, tainting_tool: str
    ) -> None:
        """Marks, in the current session, a tool call the untrusted-text gate
        refused. Names both tools and nothing of the call's arguments."""
        if not self._enabled:
            return
        timestamp = self._now()
        self._schedule(
            self._append_event(
                session_id=self._session(timestamp),
                timestamp=timestamp,
                source=GATE_SOURCE,
                role="system",
                text=gate_refusal_text(blocked_tool, tainting_tool),
                media=(),
                metadata={
                    BLOCKED_TOOL_METADATA_KEY: blocked_tool,
                    TAINTING_TOOL_METADATA_KEY: tainting_tool,
                },
            )
        )

    async def _record_proxy_event(
        self,
        *,
        source: str,
        role: str,
        text: str,
        metadata: dict[str, JSONValue],
    ) -> None:
        if not self._enabled:
            return
        timestamp = self._now()
        self._schedule(
            self._append_event(
                session_id=self._session(timestamp),
                timestamp=timestamp,
                source=source,
                role=role,
                text=text,
                media=(),
                metadata=metadata,
            )
        )

    async def start_fork_session(
        self,
        *,
        source_session_id: str,
        provenance_text: str,
        seed_drop_report: ForkSeedDropReport,
    ) -> str | None:
        if not self._enabled:
            return None
        timestamp = self._now()
        session_id = self._begin_session(new_session_id(timestamp))
        inherited_project = await asyncio.to_thread(
            self._source_project, source_session_id
        )
        if inherited_project is not None:
            await self._label_current_session(session_id, inherited_project)
        await self._append_event(
            session_id=session_id,
            timestamp=timestamp,
            source="fork",
            role="system",
            text=provenance_text,
            media=(),
            metadata={
                "continued_from": source_session_id,
                "seed": {
                    "dropped_turns": seed_drop_report.dropped_turns,
                    "skipped_events": seed_drop_report.skipped_events,
                    "excluded_events": seed_drop_report.excluded_events,
                    "truncated": seed_drop_report.truncated,
                },
            },
        )
        return session_id

    async def start_blank_session(self, *, provenance_text: str) -> str | None:
        if not self._enabled:
            return None
        timestamp = self._now()
        session_id = self._begin_session(new_session_id(timestamp))
        await self._append_event(
            session_id=session_id,
            timestamp=timestamp,
            source="context",
            role="system",
            text=provenance_text,
            media=(),
            metadata={"kind": "new_context"},
        )
        return session_id

    async def label_session(self, project_id: str) -> None:
        """Labels the current session with its project, starting the session
        when none is current. A label is set once: a different project for an
        already labelled session raises SessionProjectError."""
        if not self._enabled:
            return
        session_id = self._session(self._now())
        await self._label_current_session(session_id, project_id)

    def end_session(self) -> None:
        """The next event opens a new session; events already scheduled keep
        the session id they were scheduled with."""
        self._forget_label_wait_after_pending_events(self._session_id)
        self._session_id = None
        self._session_project_id = None
        self._media_counter = 0

    async def wait_for_pending(self) -> None:
        while self._tasks:
            await asyncio.gather(*tuple(self._tasks), return_exceptions=True)

    def _now(self) -> datetime:
        timestamp = self._clock()
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("journal recorder clock must return an aware datetime")
        return timestamp

    def _session(self, timestamp: datetime) -> str:
        if self._session_id is None:
            return self._begin_session(new_session_id(timestamp))
        return self._session_id

    def _forget_label_wait_after_pending_events(self, session_id: str | None) -> None:
        """A left session stops waiting for its label once the events already
        scheduled for it have run (they still write the label first), so a
        session whose label cannot be written is not remembered forever."""
        if session_id in self._awaiting_process_label:

            async def forget() -> None:
                self._awaiting_process_label.discard(session_id)

            self._schedule(forget())

    def _begin_session(self, session_id: str) -> str:
        self._forget_label_wait_after_pending_events(self._session_id)
        self._session_id = session_id
        self._session_project_id = None
        self._media_counter = 0
        if self._process_project_id is not None:
            self._awaiting_process_label.add(session_id)
        return session_id

    async def _session_of_project(
        self, timestamp: datetime, project_id: str | None
    ) -> str:
        async with self._session_routing_lock:
            if self._session_id is not None and self._session_project_id != project_id:
                self.end_session()
            session_id = self._session(timestamp)
            if project_id is not None and self._session_project_id != project_id:
                try:
                    await self._label_current_session(session_id, project_id)
                except BaseException:
                    if self._session_id == session_id:
                        self.end_session()
                    raise
            return session_id

    async def _label_current_session(self, session_id: str, project_id: str) -> None:
        await self._label_session(session_id, project_id)
        self._awaiting_process_label.discard(session_id)
        if self._session_id == session_id:
            self._session_project_id = project_id

    async def _label_session(self, session_id: str, project_id: str) -> None:
        written = await asyncio.to_thread(
            self._store.label_session_project, session_id, project_id
        )
        if written and self._bus is not None:
            await self._bus.publish(
                SessionProjectLabeled,
                SessionProjectLabeled(session_id=session_id, project_id=project_id),
            )

    def _source_project(self, source_session_id: str) -> str | None:
        return self._store.read_session_metadata(source_session_id).project

    def _next_media_name(self, timestamp: datetime, suffix: str) -> str:
        self._media_counter += 1
        stamp = timestamp.strftime("%Y%m%d-%H%M%S")
        return f"utterance-{stamp}-{self._media_counter:04d}{suffix}"

    def _schedule(self, coroutine: Awaitable[None]) -> None:
        previous = self._tail

        async def run_after_previous() -> None:
            if previous is not None:
                await asyncio.gather(previous, return_exceptions=True)
            await coroutine

        task = asyncio.create_task(run_after_previous())
        self._tail = task
        self._tasks.add(task)
        task.add_done_callback(self._on_task_done)

    def _on_task_done(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        try:
            task.result()
        except Exception:
            self._logger.warning("Journal write failed", exc_info=True)

    async def _write_voice_user(
        self,
        *,
        session_id: str,
        timestamp: datetime,
        media_name: str,
        wav_bytes: bytes,
        screenshot_name: str | None,
        screenshot_png_bytes: bytes | None,
    ) -> None:
        await asyncio.to_thread(
            self._store.write_media,
            session_id=session_id,
            name=media_name,
            contents=wav_bytes,
        )
        media = [media_name]
        if screenshot_name is not None and screenshot_png_bytes is not None:
            await asyncio.to_thread(
                self._store.write_media,
                session_id=session_id,
                name=screenshot_name,
                contents=screenshot_png_bytes,
            )
            media.append(screenshot_name)
        await self._append_event(
            session_id=session_id,
            timestamp=timestamp,
            source="voice",
            role="user",
            text="",
            media=tuple(media),
        )

    async def _write_proxy_heard(
        self,
        *,
        session_id: str,
        timestamp: datetime,
        text: str,
        metadata: dict[str, JSONValue],
        media_name: str | None,
        wav_bytes: bytes | None,
    ) -> None:
        if media_name is not None and wav_bytes is not None:
            await asyncio.to_thread(
                self._store.write_media,
                session_id=session_id,
                name=media_name,
                contents=wav_bytes,
            )
        await self._append_event(
            session_id=session_id,
            timestamp=timestamp,
            source=PROXY_HEARD_SOURCE,
            role="user",
            text=text,
            media=(media_name,) if media_name is not None else (),
            metadata=metadata,
        )

    async def _append_event(
        self,
        *,
        session_id: str,
        timestamp: datetime,
        source: str,
        role: str,
        text: str,
        media: tuple[str, ...],
        metadata: dict[str, JSONValue] | None = None,
    ) -> None:
        process_project_id = self._process_project_id
        if (
            process_project_id is not None
            and session_id in self._awaiting_process_label
        ):
            await self._label_current_session(session_id, process_project_id)
        event = JournalEvent(
            session_id=session_id,
            timestamp=timestamp.isoformat(),
            source=source,
            role=role,
            text=text,
            media=media,
            transcript=None,
            metadata=metadata or {},
        )
        reference = await asyncio.to_thread(self._store.append, event)
        if self._bus is not None:
            await self._bus.publish(
                JournalEventAppended,
                JournalEventAppended(reference=reference, event=event),
            )
