from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from jarvis.core.bus import EventBus
from jarvis.journal import (
    JournalEvent,
    JournalEventAppended,
    JournalRecorder,
    JournalStore,
)
from jarvis.journal.fork import ForkSeedDropReport
from jarvis.journal.session_metadata import (
    PROJECT_ALREADY_SET,
    PROJECT_INVALID,
    PROJECT_SESSION_INVALID,
    SESSION_METADATA_FILE_NAME,
    SessionMetadata,
    SessionProjectError,
    read_session_metadata,
    write_session_metadata,
)
from jarvis.journal.session_project import SessionProjectLabeled
from jarvis.project.manifest import new_project_id

SESSION_ID = "20260716-153000-ab12"


def _store_with_session(tmp_path: Path, session_id: str = SESSION_ID) -> JournalStore:
    store = JournalStore(tmp_path)
    store.append(
        JournalEvent(
            session_id=session_id,
            timestamp="2026-07-16T15:30:00+01:00",
            source="assistant",
            role="assistant",
            text="an answer",
            media=[],
            transcript=None,
        )
    )
    return store


def _metadata_document(tmp_path: Path, session_id: str = SESSION_ID) -> dict:
    return json.loads(
        (tmp_path / session_id / SESSION_METADATA_FILE_NAME).read_text(encoding="utf-8")
    )


# --- label storage ---------------------------------------------------------


def test_labelling_a_session_stores_the_project_id_under_the_project_key(tmp_path):
    store = _store_with_session(tmp_path)
    project_id = new_project_id()

    written = store.label_session_project(SESSION_ID, project_id)

    assert written is True
    assert _metadata_document(tmp_path)["project"] == project_id
    assert store.read_session_metadata(SESSION_ID).project == project_id


def test_labelling_keeps_the_title_and_the_keys_this_version_does_not_know(tmp_path):
    store = _store_with_session(tmp_path)
    write_session_metadata(
        tmp_path / SESSION_ID,
        SessionMetadata(title="Pump notes", extra={"future_key": [1, 2]}, version=3),
    )
    project_id = new_project_id()

    store.label_session_project(SESSION_ID, project_id)

    assert read_session_metadata(tmp_path / SESSION_ID) == SessionMetadata(
        title="Pump notes",
        extra={"future_key": [1, 2]},
        version=3,
        project=project_id,
    )


def test_renaming_a_labelled_session_keeps_its_label(tmp_path):
    store = _store_with_session(tmp_path)
    project_id = new_project_id()
    store.label_session_project(SESSION_ID, project_id)

    store.rename_session(SESSION_ID, "Pump notes")

    metadata = store.read_session_metadata(SESSION_ID)
    assert (metadata.title, metadata.project) == ("Pump notes", project_id)


@pytest.mark.parametrize(
    "bad_id",
    ["", "short", new_project_id().upper(), new_project_id() + "0", "g" * 32, 7, None],
)
def test_an_invalid_project_id_is_refused_and_writes_nothing(tmp_path, bad_id):
    store = _store_with_session(tmp_path)

    with pytest.raises(SessionProjectError) as refused:
        store.label_session_project(SESSION_ID, bad_id)

    assert refused.value.reason == PROJECT_INVALID
    assert not (tmp_path / SESSION_ID / SESSION_METADATA_FILE_NAME).exists()


def test_a_label_is_set_once_and_a_different_project_is_refused(tmp_path):
    store = _store_with_session(tmp_path)
    first = new_project_id()
    store.label_session_project(SESSION_ID, first)

    with pytest.raises(SessionProjectError) as refused:
        store.label_session_project(SESSION_ID, new_project_id())

    assert refused.value.reason == PROJECT_ALREADY_SET
    assert store.read_session_metadata(SESSION_ID).project == first


def test_labelling_with_the_same_project_again_is_a_no_op(tmp_path):
    store = _store_with_session(tmp_path)
    project_id = new_project_id()
    store.label_session_project(SESSION_ID, project_id)

    assert store.label_session_project(SESSION_ID, project_id) is False


def test_a_stored_label_that_is_not_a_project_id_reads_as_unlabelled_and_survives(
    tmp_path,
):
    store = _store_with_session(tmp_path)
    (tmp_path / SESSION_ID / SESSION_METADATA_FILE_NAME).write_text(
        json.dumps({"version": 1, "project": "hand-edited"}), encoding="utf-8"
    )

    store.rename_session(SESSION_ID, "Pump notes")

    assert store.read_session_metadata(SESSION_ID).project is None
    assert _metadata_document(tmp_path)["project"] == "hand-edited"


def test_a_session_can_be_labelled_before_its_first_event(tmp_path):
    store = JournalStore(tmp_path)
    project_id = new_project_id()

    store.label_session_project(SESSION_ID, project_id)

    assert store.read_session_metadata(SESSION_ID).project == project_id
    assert store.list_sessions() == []


@pytest.mark.parametrize("escaping_id", ["..", "../outside", "a/b", ""])
def test_a_session_id_that_leaves_the_journal_root_is_refused(tmp_path, escaping_id):
    store = JournalStore(tmp_path / "journal")

    with pytest.raises(SessionProjectError) as refused:
        store.label_session_project(escaping_id, new_project_id())

    assert refused.value.reason == PROJECT_SESSION_INVALID
    assert not (tmp_path / "outside").exists()


# --- recorder --------------------------------------------------------------


def _clock(*moments: datetime):
    remaining = list(moments)
    return lambda: remaining.pop(0) if len(remaining) > 1 else remaining[0]


class _Labels:
    def __init__(self, bus: EventBus) -> None:
        self.seen: list[SessionProjectLabeled] = []
        bus.subscribe(SessionProjectLabeled, self._on_label)

    async def _on_label(self, label: SessionProjectLabeled) -> None:
        self.seen.append(label)


def _recorder(tmp_path: Path) -> tuple[JournalRecorder, JournalStore, _Labels]:
    bus = EventBus()
    store = JournalStore(tmp_path)
    recorder = JournalRecorder(
        store,
        bus=bus,
        clock=_clock(datetime(2026, 7, 19, 10, 0, 0, tzinfo=UTC)),
    )
    return recorder, store, _Labels(bus)


async def test_recorder_labels_the_current_session_and_announces_the_label(tmp_path):
    recorder, store, labels = _recorder(tmp_path)
    await recorder.record_text_user("hello")
    await recorder.wait_for_pending()
    project_id = new_project_id()

    await recorder.label_session(project_id)

    session_id = recorder.session_id
    assert session_id is not None
    assert store.read_session_metadata(session_id).project == project_id
    assert labels.seen == [SessionProjectLabeled(session_id, project_id)]


async def test_recorder_starts_a_session_when_labelling_with_none_current(tmp_path):
    recorder, store, _labels = _recorder(tmp_path)
    project_id = new_project_id()

    await recorder.label_session(project_id)
    await recorder.record_text_user("first words")
    await recorder.wait_for_pending()

    session_id = recorder.session_id
    assert session_id is not None
    assert store.read_session_metadata(session_id).project == project_id
    assert [event.text for event in store.read_session(session_id).events] == [
        "first words"
    ]


async def test_recorder_announces_a_repeated_label_only_once(tmp_path):
    recorder, _store, labels = _recorder(tmp_path)
    project_id = new_project_id()

    await recorder.label_session(project_id)
    await recorder.label_session(project_id)

    assert len(labels.seen) == 1


async def test_recorder_refuses_a_second_different_project_for_one_session(tmp_path):
    recorder, store, labels = _recorder(tmp_path)
    first = new_project_id()
    await recorder.label_session(first)

    with pytest.raises(SessionProjectError):
        await recorder.label_session(new_project_id())

    assert recorder.session_id is not None
    assert store.read_session_metadata(recorder.session_id).project == first
    assert len(labels.seen) == 1


async def test_disabled_recorder_labels_nothing(tmp_path):
    store = JournalStore(tmp_path)
    recorder = JournalRecorder(store, enabled=False)

    await recorder.label_session(new_project_id())

    assert recorder.session_id is None
    assert list(tmp_path.iterdir()) == []


_NO_DROPS = ForkSeedDropReport(dropped_turns=0, skipped_events=0, truncated=False)


async def _fork(recorder: JournalRecorder, source_session_id: str) -> str:
    forked = await recorder.start_fork_session(
        source_session_id=source_session_id,
        provenance_text="continued from earlier",
        seed_drop_report=_NO_DROPS,
    )
    assert forked is not None
    return forked


async def test_a_fork_of_a_labelled_session_carries_the_same_label(tmp_path):
    recorder, store, labels = _recorder(tmp_path)
    project_id = new_project_id()
    store.label_session_project(SESSION_ID, project_id)

    forked = await _fork(recorder, SESSION_ID)

    assert store.read_session_metadata(forked).project == project_id
    assert labels.seen == [SessionProjectLabeled(forked, project_id)]


async def test_a_fork_of_an_unlabelled_session_stays_unlabelled(tmp_path):
    recorder, store, labels = _recorder(tmp_path)
    store.append(
        JournalEvent(
            session_id=SESSION_ID,
            timestamp="2026-07-16T15:30:00+01:00",
            source="text",
            role="user",
            text="hi",
            media=[],
            transcript=None,
        )
    )

    forked = await _fork(recorder, SESSION_ID)

    assert store.read_session_metadata(forked).project is None
    assert labels.seen == []


async def test_a_blank_session_does_not_inherit_the_previous_label(tmp_path):
    recorder, store, labels = _recorder(tmp_path)
    await recorder.label_session(new_project_id())
    labels.seen.clear()

    blank = await recorder.start_blank_session(provenance_text="new context")

    assert blank is not None
    assert store.read_session_metadata(blank).project is None
    assert labels.seen == []


async def test_a_fork_is_labelled_before_its_first_event_becomes_visible(tmp_path):
    bus = EventBus()
    store = JournalStore(tmp_path)
    recorder = JournalRecorder(
        store, bus=bus, clock=_clock(datetime(2026, 7, 19, 10, 0, 0, tzinfo=UTC))
    )
    store.label_session_project(SESSION_ID, new_project_id())
    order: list[str] = []

    async def on_label(label: SessionProjectLabeled) -> None:
        order.append("label")

    async def on_event(event: JournalEventAppended) -> None:
        order.append("event")

    bus.subscribe(SessionProjectLabeled, on_label)
    bus.subscribe(JournalEventAppended, on_event)

    await _fork(recorder, SESSION_ID)

    assert order == ["label", "event"]
