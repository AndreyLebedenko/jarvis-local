from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from jarvis.core.bus import EventBus
from jarvis.journal import (
    HistoryProjectionLifecycle,
    JournalEvent,
    JournalEventAppended,
    JournalEventRecord,
    JournalEventRef,
    JournalHistoryService,
    JournalSearchIndex,
    JournalStore,
    SessionProjectHistoryProjection,
    SessionProjectLabeled,
    SessionProjectRepository,
    SessionProjectScope,
    UnavailableSemanticHistoryProjection,
)
from jarvis.project.manifest import new_project_id

PROJECT_P = new_project_id()
PROJECT_Q = new_project_id()
SESSION_P = "20260801-100000-aa01"
SESSION_P2 = "20260801-110000-aa02"
SESSION_Q = "20260801-120000-bb01"
SESSION_FREE = "20260801-130000-cc01"
SESSION_FREE2 = "20260801-140000-cc02"


def _event(session_id: str, text: str = "relay") -> JournalEvent:
    return JournalEvent(
        session_id=session_id,
        timestamp="2026-08-01T10:00:00+01:00",
        source="text",
        role="user",
        text=text,
        media=[],
        transcript=None,
    )


def _journal(tmp_path: Path) -> JournalStore:
    """P: two sessions, Q: one session, two sessions without a project."""
    store = JournalStore(tmp_path / "journal")
    for session_id in (SESSION_P, SESSION_P2, SESSION_Q, SESSION_FREE, SESSION_FREE2):
        store.append(_event(session_id))
    store.label_session_project(SESSION_P, PROJECT_P)
    store.label_session_project(SESSION_P2, PROJECT_P)
    store.label_session_project(SESSION_Q, PROJECT_Q)
    return store


def _stored_rows(repository: SessionProjectRepository) -> dict[str, str | None]:
    with closing(sqlite3.connect(repository.db_path)) as connection:
        return dict(
            connection.execute("SELECT session_id, project_id FROM session_projects")
        )


# --- repository ------------------------------------------------------------


def test_rebuild_maps_every_session_to_the_label_in_its_session_file(tmp_path):
    store = _journal(tmp_path)
    repository = SessionProjectRepository(store.root)

    repository.rebuild()

    assert _stored_rows(repository) == {
        SESSION_P: PROJECT_P,
        SESSION_P2: PROJECT_P,
        SESSION_Q: PROJECT_Q,
        SESSION_FREE: None,
        SESSION_FREE2: None,
    }


def test_rebuild_forgets_rows_that_no_longer_match_the_journal(tmp_path):
    store = _journal(tmp_path)
    repository = SessionProjectRepository(store.root)
    repository.rebuild()
    repository.record_label("20260101-000000-gone", PROJECT_Q)
    repository.record_label(SESSION_FREE, PROJECT_Q)

    repository.rebuild()

    assert _stored_rows(repository)[SESSION_FREE] is None
    assert "20260101-000000-gone" not in _stored_rows(repository)


def test_rebuild_of_a_journal_that_does_not_exist_yet_is_empty(tmp_path):
    repository = SessionProjectRepository(tmp_path / "no-journal-yet")

    repository.rebuild()

    assert _stored_rows(repository) == {}


def test_reading_before_any_rebuild_finds_no_project(tmp_path):
    repository = SessionProjectRepository(tmp_path / "journal")

    assert repository.project_of(SESSION_P) is None
    assert repository.session_ids_of_project_or_unlabelled(PROJECT_P) == ()


def test_recording_a_label_replaces_the_row_of_a_known_session(tmp_path):
    repository = SessionProjectRepository(tmp_path)
    repository.note_session(SESSION_FREE)

    repository.record_label(SESSION_FREE, PROJECT_P)

    assert repository.project_of(SESSION_FREE) == PROJECT_P


def test_noting_a_session_never_clears_its_label(tmp_path):
    repository = SessionProjectRepository(tmp_path)
    repository.record_label(SESSION_P, PROJECT_P)

    repository.note_session(SESSION_P)

    assert repository.project_of(SESSION_P) == PROJECT_P


def test_deleting_a_session_removes_its_row(tmp_path):
    repository = SessionProjectRepository(tmp_path)
    repository.record_label(SESSION_P, PROJECT_P)

    repository.delete_session(SESSION_P)

    assert repository.project_of(SESSION_P) is None
    assert _stored_rows(repository) == {}


def test_deleting_from_a_projection_that_was_never_written_is_harmless(tmp_path):
    SessionProjectRepository(tmp_path).delete_session(SESSION_P)


# --- scope -----------------------------------------------------------------


def _scope(tmp_path: Path) -> SessionProjectScope:
    store = _journal(tmp_path)
    repository = SessionProjectRepository(store.root)
    repository.rebuild()
    return SessionProjectScope(repository)


def test_a_labelled_session_is_limited_to_its_project_and_unlabelled_sessions(
    tmp_path,
):
    scope = _scope(tmp_path)

    assert scope.session_ids_for(SESSION_P) == (
        SESSION_P,
        SESSION_P2,
        SESSION_FREE,
        SESSION_FREE2,
    )


def test_the_limit_of_another_project_leaves_out_the_first_one(tmp_path):
    scope = _scope(tmp_path)

    assert scope.session_ids_for(SESSION_Q) == (SESSION_Q, SESSION_FREE, SESSION_FREE2)


def test_an_unlabelled_session_is_not_limited(tmp_path):
    assert _scope(tmp_path).session_ids_for(SESSION_FREE) == ()


def test_no_current_session_is_not_limited(tmp_path):
    assert _scope(tmp_path).session_ids_for(None) == ()


def test_a_session_the_projection_does_not_know_is_not_limited(tmp_path):
    assert _scope(tmp_path).session_ids_for("20260101-000000-new") == ()


def test_the_scope_is_answered_from_the_projection_not_from_session_files(
    tmp_path, monkeypatch
):
    scope = _scope(tmp_path)

    def forbidden(*args, **kwargs):
        raise AssertionError("a query must not read session directories")

    monkeypatch.setattr(
        "jarvis.journal.session_project.read_session_metadata", forbidden
    )
    monkeypatch.setattr(Path, "iterdir", forbidden)

    assert SESSION_P2 in scope.session_ids_for(SESSION_P)


# --- lifecycle -------------------------------------------------------------


def _lifecycle(
    bus: EventBus, repository: SessionProjectRepository
) -> HistoryProjectionLifecycle:
    return HistoryProjectionLifecycle(
        bus,
        projections=(),
        semantic_projection=UnavailableSemanticHistoryProjection(),
        session_project_projection=SessionProjectHistoryProjection(repository),
    )


@pytest.mark.asyncio
async def test_startup_rebuilds_the_label_projection_from_session_files(tmp_path):
    store = _journal(tmp_path)
    repository = SessionProjectRepository(store.root)
    lifecycle = _lifecycle(EventBus(), repository)

    await lifecycle.start()
    try:
        assert repository.project_of(SESSION_P) == PROJECT_P
        assert repository.project_of(SESSION_FREE) is None
    finally:
        await lifecycle.close()


@pytest.mark.asyncio
async def test_a_published_label_is_in_the_projection_when_publish_returns(tmp_path):
    bus = EventBus()
    repository = SessionProjectRepository(tmp_path)
    lifecycle = _lifecycle(bus, repository)
    await lifecycle.start()
    try:
        await bus.publish(
            SessionProjectLabeled, SessionProjectLabeled(SESSION_FREE, PROJECT_P)
        )

        assert repository.project_of(SESSION_FREE) == PROJECT_P
    finally:
        await lifecycle.close()


@pytest.mark.asyncio
async def test_an_appended_event_notes_a_new_session_as_unlabelled(tmp_path):
    bus = EventBus()
    repository = SessionProjectRepository(tmp_path)
    lifecycle = _lifecycle(bus, repository)
    await lifecycle.start()
    try:
        await bus.publish(
            JournalEventAppended,
            JournalEventAppended(
                reference=JournalEventRef(SESSION_FREE, 0), event=_event(SESSION_FREE)
            ),
        )
        await lifecycle.wait_for_idle()

        assert _stored_rows(repository) == {SESSION_FREE: None}
    finally:
        await lifecycle.close()


@pytest.mark.asyncio
async def test_an_event_appended_after_the_label_does_not_clear_it(tmp_path):
    bus = EventBus()
    repository = SessionProjectRepository(tmp_path)
    lifecycle = _lifecycle(bus, repository)
    await lifecycle.start()
    try:
        await bus.publish(
            SessionProjectLabeled, SessionProjectLabeled(SESSION_FREE, PROJECT_P)
        )
        await bus.publish(
            JournalEventAppended,
            JournalEventAppended(
                reference=JournalEventRef(SESSION_FREE, 0), event=_event(SESSION_FREE)
            ),
        )
        await lifecycle.wait_for_idle()

        assert repository.project_of(SESSION_FREE) == PROJECT_P
    finally:
        await lifecycle.close()


@pytest.mark.asyncio
async def test_deleting_a_session_through_the_service_removes_its_label_row(tmp_path):
    store = _journal(tmp_path)
    bus = EventBus()
    repository = SessionProjectRepository(store.root)
    lifecycle = _lifecycle(bus, repository)
    search_index = JournalSearchIndex(store, tmp_path / "derived")
    search_index.repository.rebuild()
    service = JournalHistoryService(store, lifecycle, search_index)
    await lifecycle.start()
    try:
        service.delete_session(SESSION_P)

        assert SESSION_P not in _stored_rows(repository)
        assert repository.project_of(SESSION_P2) == PROJECT_P
    finally:
        await lifecycle.close()


def test_the_projection_adapter_notes_a_session_from_its_event_record(tmp_path):
    repository = SessionProjectRepository(tmp_path)
    projection = SessionProjectHistoryProjection(repository)

    projection.project_event(
        JournalEventRecord(JournalEventRef(SESSION_FREE, 3), _event(SESSION_FREE))
    )

    assert _stored_rows(repository) == {SESSION_FREE: None}
