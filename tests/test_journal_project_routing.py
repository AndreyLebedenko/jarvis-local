"""MCP-mode journal routing: an external canvas goes to the session of its
project (task installer-6, owner decision 1)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from jarvis.core.bus import EventBus
from jarvis.journal import (
    JournalEvent,
    JournalEventAppended,
    JournalRecorder,
    JournalStore,
)
from jarvis.journal.events import JournalEventRef
from jarvis.journal.external_canvas import MCP_CANVAS_SOURCE, SpeechOrigin, SpeechStatus
from jarvis.journal.fork import ForkSeedDropReport
from jarvis.journal.session_project import SessionProjectLabeled
from jarvis.project import ProjectContext
from jarvis.project.manifest import new_project_id


class _SpyStore(JournalStore):
    """Notes the label every session carried at the moment an event was
    appended to it, and can fail one label write."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.label_seen_at_append: dict[str, list[str | None]] = {}
        self.fail_next_label: OSError | None = None

    def append(self, event: JournalEvent) -> JournalEventRef:
        label = self.read_session_metadata(event.session_id).project
        self.label_seen_at_append.setdefault(event.session_id, []).append(label)
        return super().append(event)

    def label_session_project(self, session_id: str, project_id: str) -> bool:
        if self.fail_next_label is not None:
            failure, self.fail_next_label = self.fail_next_label, None
            raise failure
        return super().label_session_project(session_id, project_id)


def _project(name: str) -> ProjectContext:
    return ProjectContext(id=new_project_id(), name=name, root=Path("D:/work") / name)


ALPHA = _project("alpha")
BETA = _project("beta")


class _Rig:
    def __init__(self, tmp_path: Path) -> None:
        self.store = _SpyStore(tmp_path)
        self.bus = EventBus()
        self.bus_order: list[object] = []
        self.bus.subscribe(SessionProjectLabeled, self._note)
        self.bus.subscribe(JournalEventAppended, self._note)
        self.recorder = JournalRecorder(self.store, bus=self.bus)

    async def _note(self, event: object) -> None:
        self.bus_order.append(event)

    async def canvas(self, text: str, project: ProjectContext | None) -> str:
        await self.recorder.record_external_canvas(
            text,
            speech_origin=SpeechOrigin.VERBATIM,
            speech_status=SpeechStatus.SPOKEN,
            project=project,
        )
        await self.recorder.wait_for_pending()
        session_id = self.recorder.session_id
        assert session_id is not None
        return session_id

    def project_of(self, session_id: str) -> str | None:
        return self.store.read_session_metadata(session_id).project

    def texts_of(self, session_id: str) -> list[str]:
        return [
            record.event.text for record in self.store.read_session(session_id).records
        ]


@pytest.fixture
def rig(tmp_path: Path) -> _Rig:
    return _Rig(tmp_path)


# --- one project, one session -----------------------------------------------


async def test_consecutive_canvases_of_one_project_share_a_labelled_session(rig):
    first = await rig.canvas("one", ALPHA)
    second = await rig.canvas("two", ALPHA)

    assert first == second
    assert rig.project_of(first) == ALPHA.id
    assert rig.texts_of(first) == ["one", "two"]


async def test_a_canvas_of_another_project_starts_a_session_labelled_for_it(rig):
    first = await rig.canvas("one", ALPHA)
    second = await rig.canvas("two", BETA)

    assert first != second
    assert (rig.project_of(first), rig.project_of(second)) == (ALPHA.id, BETA.id)
    assert (rig.texts_of(first), rig.texts_of(second)) == (["one"], ["two"])


async def test_interleaved_projects_alternate_sessions(rig):
    sessions = [
        await rig.canvas("1", ALPHA),
        await rig.canvas("2", BETA),
        await rig.canvas("3", ALPHA),
    ]

    assert len(set(sessions)) == 3
    assert [rig.project_of(session) for session in sessions] == [
        ALPHA.id,
        BETA.id,
        ALPHA.id,
    ]


async def test_an_unlabelled_canvas_after_a_labelled_one_starts_an_unlabelled_session(
    rig,
):
    labelled = await rig.canvas("one", ALPHA)
    plain = await rig.canvas("two", None)

    assert labelled != plain
    assert rig.project_of(plain) is None
    assert rig.texts_of(labelled) == ["one"]


async def test_a_labelled_canvas_after_an_unlabelled_one_starts_a_labelled_session(
    rig,
):
    plain = await rig.canvas("one", None)
    labelled = await rig.canvas("two", ALPHA)

    assert plain != labelled
    assert rig.project_of(plain) is None
    assert rig.project_of(labelled) == ALPHA.id


async def test_consecutive_unlabelled_canvases_share_a_session(rig):
    first = await rig.canvas("one", None)
    second = await rig.canvas("two", None)

    assert first == second
    assert rig.project_of(first) is None
    assert [e for e in rig.bus_order if isinstance(e, SessionProjectLabeled)] == []


# --- the label comes first ------------------------------------------------------


async def test_a_new_labelled_session_carries_its_label_when_its_first_event_is_written(
    rig,
):
    session = await rig.canvas("one", ALPHA)

    assert rig.store.label_seen_at_append[session] == [ALPHA.id]


async def test_the_label_is_announced_on_the_bus_before_the_first_event(rig):
    session = await rig.canvas("one", ALPHA)

    kinds = [type(event) for event in rig.bus_order]
    assert kinds == [SessionProjectLabeled, JournalEventAppended]
    assert rig.bus_order[0] == SessionProjectLabeled(session, ALPHA.id)


async def test_a_project_change_labels_the_next_session_before_its_first_event(rig):
    await rig.canvas("one", ALPHA)
    second = await rig.canvas("two", BETA)

    assert rig.store.label_seen_at_append[second] == [BETA.id]


async def test_a_session_is_labelled_once_however_many_canvases_it_holds(rig):
    await rig.canvas("one", ALPHA)
    await rig.canvas("two", ALPHA)
    await rig.canvas("three", ALPHA)

    labels = [
        event for event in rig.bus_order if isinstance(event, SessionProjectLabeled)
    ]
    assert len(labels) == 1


async def test_concurrent_canvases_of_one_project_share_one_session_labelled_first(
    rig,
):
    await asyncio.gather(
        *(
            rig.recorder.record_external_canvas(
                f"canvas {index}",
                speech_origin=SpeechOrigin.VERBATIM,
                speech_status=SpeechStatus.SPOKEN,
                project=ALPHA,
            )
            for index in range(4)
        )
    )
    await rig.recorder.wait_for_pending()

    [session] = rig.store.label_seen_at_append
    assert rig.store.label_seen_at_append[session] == [ALPHA.id] * 4
    assert len(rig.texts_of(session)) == 4


# --- interaction with the other session paths --------------------------------


async def test_ending_the_session_makes_the_next_canvas_of_the_project_start_anew(rig):
    first = await rig.canvas("one", ALPHA)
    rig.recorder.end_session()
    second = await rig.canvas("two", ALPHA)

    assert first != second
    assert (rig.project_of(first), rig.project_of(second)) == (ALPHA.id, ALPHA.id)


async def test_ending_an_unlabelled_session_makes_a_labelled_canvas_start_anew(rig):
    await rig.canvas("one", None)
    rig.recorder.end_session()
    session = await rig.canvas("two", ALPHA)

    assert rig.project_of(session) == ALPHA.id
    assert rig.texts_of(session) == ["two"]


async def test_events_scheduled_before_a_project_change_stay_in_their_session(rig):
    recorder = rig.recorder
    await recorder.record_external_canvas(
        "one",
        speech_origin=SpeechOrigin.VERBATIM,
        speech_status=SpeechStatus.SPOKEN,
        project=ALPHA,
    )
    alpha_session = recorder.session_id
    await recorder.record_external_canvas(
        "two",
        speech_origin=SpeechOrigin.VERBATIM,
        speech_status=SpeechStatus.SPOKEN,
        project=BETA,
    )
    await recorder.wait_for_pending()

    assert alpha_session is not None
    assert rig.texts_of(alpha_session) == ["one"]


async def test_a_session_labelled_directly_takes_canvases_of_its_project(rig):
    await rig.recorder.label_session(ALPHA.id)
    session = rig.recorder.session_id

    after = await rig.canvas("one", ALPHA)

    assert after == session


async def test_a_session_labelled_directly_does_not_take_a_canvas_of_another_project(
    rig,
):
    await rig.recorder.label_session(ALPHA.id)
    session = rig.recorder.session_id

    after = await rig.canvas("one", BETA)

    assert after != session
    assert rig.project_of(after) == BETA.id


async def test_a_fork_of_a_labelled_session_takes_canvases_of_that_project(rig):
    rig.store.append(
        JournalEvent(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            source="text",
            role="user",
            text="hi",
            media=[],
            transcript=None,
        )
    )
    rig.store.label_session_project("20260716-153000-ab12", ALPHA.id)
    forked = await rig.recorder.start_fork_session(
        source_session_id="20260716-153000-ab12",
        provenance_text="continued",
        seed_drop_report=ForkSeedDropReport(
            dropped_turns=0, skipped_events=0, truncated=False
        ),
    )

    same = await rig.canvas("one", ALPHA)
    other = await rig.canvas("two", BETA)

    assert (same, rig.project_of(other)) == (forked, BETA.id)
    assert other != forked


async def test_a_blank_session_takes_unlabelled_canvases_and_not_labelled_ones(rig):
    blank = await rig.recorder.start_blank_session(provenance_text="new context")

    plain = await rig.canvas("one", None)
    labelled = await rig.canvas("two", ALPHA)

    assert plain == blank
    assert labelled != blank
    assert rig.project_of(labelled) == ALPHA.id


async def test_the_session_of_other_events_is_not_rerouted_by_a_project(rig):
    await rig.recorder.record_text_user("typed words")
    typed_session = rig.recorder.session_id

    canvas_session = await rig.canvas("one", ALPHA)
    await rig.recorder.record_text_user("more typed words")
    await rig.recorder.wait_for_pending()

    assert canvas_session != typed_session
    assert rig.recorder.session_id == canvas_session
    assert rig.texts_of(canvas_session) == ["one", "more typed words"]


async def test_an_external_canvas_without_a_project_param_stays_unlabelled(rig):
    await rig.recorder.record_external_canvas(
        "plain",
        speech_origin=SpeechOrigin.VERBATIM,
        speech_status=SpeechStatus.SPOKEN,
    )
    await rig.recorder.wait_for_pending()
    session = rig.recorder.session_id

    assert session is not None
    assert rig.project_of(session) is None
    [record] = rig.store.read_session(session).records
    assert record.event.source == MCP_CANVAS_SOURCE


async def test_a_disabled_recorder_routes_and_labels_nothing(tmp_path):
    store = _SpyStore(tmp_path)
    recorder = JournalRecorder(store, enabled=False)

    await recorder.record_external_canvas(
        "one",
        speech_origin=SpeechOrigin.VERBATIM,
        speech_status=SpeechStatus.SPOKEN,
        project=ALPHA,
    )

    assert recorder.session_id is None
    assert list(tmp_path.iterdir()) == []


# --- a failed label write -----------------------------------------------------


async def test_a_failed_label_write_leaves_no_session_taken_for_the_project(rig):
    rig.store.fail_next_label = OSError("disk full")
    with pytest.raises(OSError):
        await rig.canvas("lost", ALPHA)

    session = await rig.canvas("kept", ALPHA)

    assert rig.project_of(session) == ALPHA.id
    assert rig.texts_of(session) == ["kept"]


async def test_a_failed_label_write_gives_an_unlabelled_canvas_a_new_session(rig):
    rig.store.fail_next_label = OSError("disk full")
    with pytest.raises(OSError):
        await rig.canvas("lost", ALPHA)
    failed_session = rig.recorder.session_id

    session = await rig.canvas("plain", None)

    assert failed_session is None
    assert rig.project_of(session) is None
    assert rig.texts_of(session) == ["plain"]
    assert list(rig.store.label_seen_at_append) == [session]


async def test_the_recorder_keeps_only_the_project_id_of_its_session(rig):
    await rig.canvas("one", ALPHA)

    assert not any(
        isinstance(value, ProjectContext) for value in vars(rig.recorder).values()
    )
