"""A standalone run inside a project (`--workspace`): every session the
recorder starts is labelled with that project before its first event."""

from __future__ import annotations

from pathlib import Path

import pytest

from jarvis.core.bus import EventBus
from jarvis.journal import JournalEvent, JournalEventAppended, JournalRecorder
from jarvis.journal.events import JournalEventRef
from jarvis.journal.fork import ForkSeedDropReport
from jarvis.journal.session_project import SessionProjectLabeled
from jarvis.journal.store import JournalStore
from jarvis.project.manifest import new_project_id

PROJECT_ID = new_project_id()
OTHER_ID = new_project_id()
NO_DROPS = ForkSeedDropReport(dropped_turns=0, skipped_events=0, truncated=False)


class _SpyStore(JournalStore):
    """Notes the label each session carried when an event was appended to it,
    and can fail one label write."""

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


class _Rig:
    def __init__(self, tmp_path: Path, process_project_id: str | None) -> None:
        self.store = _SpyStore(tmp_path)
        self.bus = EventBus()
        self.bus_order: list[object] = []
        self.bus.subscribe(SessionProjectLabeled, self._note)
        self.bus.subscribe(JournalEventAppended, self._note)
        self.recorder = JournalRecorder(
            self.store, bus=self.bus, process_project_id=process_project_id
        )

    async def _note(self, event: object) -> None:
        self.bus_order.append(event)

    async def user_says(self, text: str) -> str:
        await self.recorder.record_text_user(text)
        await self.recorder.wait_for_pending()
        session_id = self.recorder.session_id
        assert session_id is not None
        return session_id

    def project_of(self, session_id: str) -> str | None:
        return self.store.read_session_metadata(session_id).project


@pytest.fixture
def rig(tmp_path: Path) -> _Rig:
    return _Rig(tmp_path, PROJECT_ID)


async def test_the_first_session_is_labelled_before_its_first_event(rig):
    session = await rig.user_says("hello")

    assert rig.project_of(session) == PROJECT_ID
    assert rig.store.label_seen_at_append[session] == [PROJECT_ID]


async def test_the_label_is_announced_before_the_first_event_and_only_once(rig):
    session = await rig.user_says("one")
    await rig.user_says("two")

    assert [type(event) for event in rig.bus_order] == [
        SessionProjectLabeled,
        JournalEventAppended,
        JournalEventAppended,
    ]
    assert rig.bus_order[0] == SessionProjectLabeled(session, PROJECT_ID)


async def test_a_voice_turn_and_a_reply_are_labelled_too(rig):
    await rig.recorder.record_voice_user(b"RIFF")
    await rig.recorder.record_assistant("answer")
    await rig.recorder.wait_for_pending()

    session = rig.recorder.session_id
    assert session is not None
    assert rig.project_of(session) == PROJECT_ID
    assert rig.store.label_seen_at_append[session] == [PROJECT_ID, PROJECT_ID]


async def test_the_session_after_end_session_is_labelled_as_well(rig):
    first = await rig.user_says("one")
    rig.recorder.end_session()
    second = await rig.user_says("two")

    assert first != second
    assert rig.project_of(second) == PROJECT_ID
    assert rig.store.label_seen_at_append[second] == [PROJECT_ID]


async def test_a_blank_session_is_labelled_before_its_first_event(rig):
    await rig.user_says("one")
    blank = await rig.recorder.start_blank_session(provenance_text="new context")

    assert blank is not None
    assert rig.project_of(blank) == PROJECT_ID
    assert rig.store.label_seen_at_append[blank] == [PROJECT_ID]


async def test_a_fork_of_a_labelled_session_keeps_the_label_of_its_source(rig):
    source = await rig.user_says("one")
    forked = await rig.recorder.start_fork_session(
        source_session_id=source, provenance_text="forked", seed_drop_report=NO_DROPS
    )

    assert forked is not None
    assert rig.project_of(forked) == PROJECT_ID
    assert rig.store.label_seen_at_append[forked] == [PROJECT_ID]


async def test_a_fork_of_a_session_labelled_for_another_project_keeps_that_label(
    tmp_path,
):
    rig = _Rig(tmp_path, PROJECT_ID)
    other = JournalRecorder(rig.store, process_project_id=OTHER_ID)
    await other.record_text_user("elsewhere")
    await other.wait_for_pending()
    source = other.session_id
    assert source is not None

    forked = await rig.recorder.start_fork_session(
        source_session_id=source, provenance_text="forked", seed_drop_report=NO_DROPS
    )

    assert forked is not None
    assert rig.project_of(forked) == OTHER_ID


async def test_a_fork_of_an_unlabelled_session_is_labelled_for_the_process_project(
    tmp_path,
):
    plain = _Rig(tmp_path, None)
    source = await plain.user_says("before projects")
    rig = _Rig(tmp_path, PROJECT_ID)

    forked = await rig.recorder.start_fork_session(
        source_session_id=source, provenance_text="forked", seed_drop_report=NO_DROPS
    )

    assert forked is not None
    assert rig.project_of(forked) == PROJECT_ID
    assert rig.store.label_seen_at_append[forked] == [PROJECT_ID]


async def test_a_failed_label_write_keeps_the_event_out_and_is_retried(rig):
    rig.store.fail_next_label = OSError("disk full")

    await rig.recorder.record_text_user("lost")
    await rig.recorder.wait_for_pending()
    session = rig.recorder.session_id
    assert session is not None
    assert rig.store.read_session(session).records == []
    await rig.recorder.record_text_user("kept")
    await rig.recorder.wait_for_pending()

    assert rig.project_of(session) == PROJECT_ID
    assert [r.event.text for r in rig.store.read_session(session).records] == ["kept"]


async def test_a_session_left_after_a_failed_label_write_is_not_remembered(rig):
    rig.store.fail_next_label = OSError("disk full")
    await rig.recorder.record_text_user("lost")
    rig.recorder.end_session()
    await rig.recorder.wait_for_pending()

    assert rig.recorder._awaiting_process_label == set()


async def test_ending_a_session_with_its_first_event_still_scheduled_keeps_the_label(
    rig,
):
    await rig.recorder.record_text_user("first")
    session = rig.recorder.session_id
    assert session is not None
    rig.recorder.end_session()
    await rig.recorder.wait_for_pending()

    assert rig.project_of(session) == PROJECT_ID
    assert rig.store.label_seen_at_append[session] == [PROJECT_ID]
    assert rig.recorder._awaiting_process_label == set()


async def test_a_session_replaced_by_a_blank_one_is_not_remembered(rig):
    rig.store.fail_next_label = OSError("disk full")
    await rig.recorder.record_text_user("lost")
    await rig.recorder.wait_for_pending()
    await rig.recorder.start_blank_session(provenance_text="new context")
    await rig.recorder.wait_for_pending()

    assert rig.recorder._awaiting_process_label == set()


async def test_without_a_process_project_sessions_stay_unlabelled(tmp_path):
    rig = _Rig(tmp_path, None)

    session = await rig.user_says("hello")

    assert rig.project_of(session) is None
    assert [e for e in rig.bus_order if isinstance(e, SessionProjectLabeled)] == []
