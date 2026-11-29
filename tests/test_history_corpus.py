from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from jarvis.journal import (
    JournalEvent,
    JournalEventRef,
    JournalSearchIndex,
    JournalSessionSummary,
    JournalStore,
)
from jarvis.journal.corpus import (
    CURRENT_HISTORY_CORPUS_SCHEMA_VERSION,
    HISTORY_READ_MAX_BATCH_RANGES,
    HISTORY_READ_MAX_EVENTS_PER_RANGE,
    HISTORY_READ_MAX_TOTAL_EVENTS,
    HISTORY_SEARCH_MAX_RESULTS,
    HistoryBatchReadStatus,
    HistoryCorpusRepository,
    HistoryCorpusSchemaError,
    HistoryEventRange,
    HistoryEventRangeStatus,
    HistoryEventReadStatus,
    HistoryEventRefsReadStatus,
    HistoryLocatorRequest,
    HistorySearchRequest,
    HistorySearchStatus,
    HistorySessionReadStatus,
)
from jarvis.journal.external_canvas import MCP_CANVAS_SOURCE
from jarvis.journal.provenance import (
    ProvenanceEligibility,
    ProvenanceSourceKind,
)


def test_rebuild_projects_all_valid_events_with_references_and_json_values(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    first = _event(
        session_id="20260716-153000-ab12",
        timestamp="2026-07-16T15:30:00+01:00",
        role="user",
        source="voice",
        text="привет",
        media=("audio/request.wav", "images/screen.png"),
        metadata={"numbers": [1, 2.5], "nested": {"flag": True, "none": None}},
    )
    second = _event(
        session_id="20260716-153000-ab12",
        timestamp="2026-07-16T15:30:01+01:00",
        role="assistant",
        source="assistant",
        text="ответ",
        transcript="transcript text",
        metadata={"outcome": "interrupted"},
    )
    third = _event(
        session_id="20260717-090000-cd34",
        timestamp="2026-07-17T09:00:00+01:00",
        role="system",
        source="fork",
        text="continued",
        metadata={"seed": {"dropped_turns": 2}},
    )
    for event in (first, second, third):
        store.append(event)

    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    rows = repository.list_events()
    assert [
        (row.reference.session_id, row.reference.event_position, row.role, row.source)
        for row in rows
    ] == [
        ("20260716-153000-ab12", 0, "user", "voice"),
        ("20260716-153000-ab12", 1, "assistant", "assistant"),
        ("20260717-090000-cd34", 0, "system", "fork"),
    ]
    assert rows[0].text == "привет"
    assert rows[0].media == ("audio/request.wav", "images/screen.png")
    assert rows[0].media_count == 2
    assert rows[0].metadata == {
        "numbers": [1, 2.5],
        "nested": {"flag": True, "none": None},
    }
    assert rows[1].transcript == "transcript text"
    assert rows[2].metadata == {"seed": {"dropped_turns": 2}}


def test_rebuild_is_deterministic(tmp_path: Path) -> None:
    store = JournalStore(tmp_path / "journal")
    store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="assistant",
            source="assistant",
            text="stable",
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")

    repository.rebuild()
    first_rows = repository.list_events()
    repository.rebuild()

    assert repository.list_events() == first_rows


def test_corrupt_raw_lines_are_counted_by_replay_and_absent_from_corpus(
    tmp_path: Path,
) -> None:
    journal_root = tmp_path / "journal"
    store = JournalStore(journal_root)
    session_id = "20260716-153000-ab12"
    first = _event(
        session_id=session_id,
        timestamp="2026-07-16T15:30:00+01:00",
        role="user",
        source="voice",
        text="before corrupt",
    )
    second = _event(
        session_id=session_id,
        timestamp="2026-07-16T15:30:01+01:00",
        role="assistant",
        source="assistant",
        text="after corrupt",
    )
    store.append(first)
    events_path = journal_root / session_id / "events.jsonl"
    before_bytes = events_path.read_bytes()
    with events_path.open("a", encoding="utf-8") as file:
        file.write("{not valid json}\n")
        file.write(second.to_json_line())

    HistoryCorpusRepository(store, tmp_path / "derived").rebuild()

    replay = store.read_session(session_id)
    rows = HistoryCorpusRepository(store, tmp_path / "derived").list_events()
    assert replay.corrupt_lines == 1
    assert [(row.reference.event_position, row.text) for row in rows] == [
        (0, "before corrupt"),
        (1, "after corrupt"),
    ]
    assert events_path.read_bytes().startswith(before_bytes)


def test_failed_rebuild_leaves_prior_valid_corpus_intact(tmp_path: Path) -> None:
    store = JournalStore(tmp_path / "journal")
    store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="user",
            source="voice",
            text="old corpus",
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()
    prior_rows = repository.list_events()

    failing_store = _FailingReadStore(tmp_path / "journal")
    failing_repository = HistoryCorpusRepository(failing_store, tmp_path / "derived")

    with pytest.raises(RuntimeError, match="boom"):
        failing_repository.rebuild()

    assert repository.list_events() == prior_rows


def test_rebuild_does_not_mutate_raw_jsonl_or_media_bytes(tmp_path: Path) -> None:
    journal_root = tmp_path / "journal"
    store = JournalStore(journal_root)
    session_id = "20260716-153000-ab12"
    store.append(
        _event(
            session_id=session_id,
            timestamp="2026-07-16T15:30:00+01:00",
            role="user",
            source="voice",
            text="with media",
            media=("clip.wav",),
        )
    )
    store.write_media(session_id, "clip.wav", b"RIFF demo")
    events_path = journal_root / session_id / "events.jsonl"
    media_path = journal_root / session_id / "clip.wav"
    before = (events_path.read_bytes(), media_path.read_bytes())

    HistoryCorpusRepository(store, tmp_path / "derived").rebuild()

    assert (events_path.read_bytes(), media_path.read_bytes()) == before


def test_unknown_newer_schema_version_fails_explicitly(tmp_path: Path) -> None:
    repository = HistoryCorpusRepository(
        JournalStore(tmp_path / "journal"), tmp_path / "derived"
    )
    repository.db_path.parent.mkdir(parents=True)
    with sqlite3.connect(repository.db_path) as connection:
        connection.execute(
            "CREATE TABLE history_corpus_meta (key TEXT PRIMARY KEY, value TEXT)"
        )
        connection.execute(
            "INSERT INTO history_corpus_meta (key, value) VALUES (?, ?)",
            ("schema_version", str(CURRENT_HISTORY_CORPUS_SCHEMA_VERSION + 1)),
        )

    with pytest.raises(HistoryCorpusSchemaError, match="newer"):
        repository.list_events()
    with pytest.raises(HistoryCorpusSchemaError, match="newer"):
        repository.rebuild()


def test_rebuild_creates_corpus_fts_without_legacy_search_index_db(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="assistant",
            source="assistant",
            text="normalized relay row",
        )
    )
    derived_root = tmp_path / "derived"
    legacy_index = JournalSearchIndex(store, derived_root)
    legacy_index.rebuild()
    legacy_index_path = derived_root / "index.db"

    repository = HistoryCorpusRepository(store, derived_root)
    repository.rebuild()

    assert not legacy_index_path.exists()
    assert [hit.snippet for hit in legacy_index.search("relay")] == [
        "normalized [relay] row"
    ]

    with sqlite3.connect(repository.db_path) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type IN ('table', 'virtual table')
                """
            )
        }
    assert "journal_search_events" not in tables
    assert "history_corpus_events" in tables
    assert "history_corpus_event_fts" in tables
    assert [row.text for row in repository.list_events()] == ["normalized relay row"]


def test_read_event_returns_exact_provenance_and_payload(tmp_path: Path) -> None:
    store = JournalStore(tmp_path / "journal")
    reference = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="user",
            source="voice",
            text="привет",
            media=("audio/request.wav",),
            metadata={"language": "ru"},
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    result = repository.read_event(reference)

    assert result.status is HistoryEventReadStatus.FOUND
    assert result.event is not None
    assert result.event.reference == reference
    assert result.event.timestamp == "2026-07-16T15:30:00+01:00"
    assert result.event.role == "user"
    assert result.event.source == "voice"
    assert result.event.text == "привет"
    assert result.event.media == ("audio/request.wav",)
    assert result.event.media_count == 1
    assert result.event.metadata == {"language": "ru"}


def test_read_event_reports_unknown_reference(tmp_path: Path) -> None:
    repository = HistoryCorpusRepository(
        JournalStore(tmp_path / "journal"), tmp_path / "derived"
    )

    result = repository.read_event(JournalEventRef("20260716-153000-ab12", 0))

    assert result.status is HistoryEventReadStatus.UNKNOWN_REFERENCE
    assert result.event is None


def test_read_events_preserves_explicit_reference_order_and_reports_missing(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    first = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="user",
            source="voice",
            text="first",
        )
    )
    second = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:01+01:00",
            role="assistant",
            source="assistant",
            text="second",
        )
    )
    missing = JournalEventRef("20260716-153000-ab12", 9)
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    result = repository.read_events((second, missing, first))

    assert result.status is HistoryEventRefsReadStatus.ACCEPTED
    assert [event.reference for event in result.events] == [second, first]
    assert result.missing_references == (missing,)


def test_read_events_enforces_total_limit_before_query(tmp_path: Path) -> None:
    repository = HistoryCorpusRepository(
        JournalStore(tmp_path / "journal"), tmp_path / "derived"
    )
    reference = JournalEventRef("20260716-153000-ab12", 0)

    result = repository.read_events((reference,) * (HISTORY_READ_MAX_TOTAL_EVENTS + 1))

    assert result.status is HistoryEventRefsReadStatus.TOO_MANY_REFERENCES
    assert result.events == ()
    assert result.max_references == HISTORY_READ_MAX_TOTAL_EVENTS


def test_read_range_returns_inclusive_session_order(tmp_path: Path) -> None:
    store = JournalStore(tmp_path / "journal")
    _append_sequence(store, "20260716-153000-ab12", ("zero", "one", "two", "three"))
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    result = repository.read_range(
        HistoryEventRange(
            JournalEventRef("20260716-153000-ab12", 1),
            JournalEventRef("20260716-153000-ab12", 3),
        )
    )

    assert result.status is HistoryEventRangeStatus.FOUND
    assert [
        (event.reference.event_position, event.text) for event in result.events
    ] == [
        (1, "one"),
        (2, "two"),
        (3, "three"),
    ]


def test_read_range_reports_invalid_unknown_and_over_limit_outcomes(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    _append_sequence(store, "20260716-153000-ab12", ("zero", "one"))
    _append_sequence(store, "20260717-090000-cd34", ("other",))
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    cross_session = repository.read_range(
        HistoryEventRange(
            JournalEventRef("20260716-153000-ab12", 0),
            JournalEventRef("20260717-090000-cd34", 0),
        )
    )
    reversed_range = repository.read_range(
        HistoryEventRange(
            JournalEventRef("20260716-153000-ab12", 1),
            JournalEventRef("20260716-153000-ab12", 0),
        )
    )
    unknown_start = repository.read_range(
        HistoryEventRange(
            JournalEventRef("20260716-153000-ab12", 7),
            JournalEventRef("20260716-153000-ab12", 8),
        )
    )
    over_limit = repository.read_range(
        HistoryEventRange(
            JournalEventRef("20260716-153000-ab12", 0),
            JournalEventRef("20260716-153000-ab12", HISTORY_READ_MAX_EVENTS_PER_RANGE),
        )
    )

    assert cross_session.status is HistoryEventRangeStatus.CROSS_SESSION
    assert reversed_range.status is HistoryEventRangeStatus.REVERSED_RANGE
    assert unknown_start.status is HistoryEventRangeStatus.UNKNOWN_START_REFERENCE
    assert unknown_start.missing_reference == JournalEventRef("20260716-153000-ab12", 7)
    assert over_limit.status is HistoryEventRangeStatus.TOO_MANY_EVENTS
    assert over_limit.max_events == HISTORY_READ_MAX_EVENTS_PER_RANGE


def test_read_surrounding_returns_bounded_context_around_reference(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    _append_sequence(
        store,
        "20260716-153000-ab12",
        ("zero", "one", "two", "three", "four"),
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    result = repository.read_surrounding(
        JournalEventRef("20260716-153000-ab12", 2), before=1, after=2
    )

    assert result.status is HistoryEventRangeStatus.FOUND
    assert [
        (event.reference.event_position, event.text) for event in result.events
    ] == [
        (1, "one"),
        (2, "two"),
        (3, "three"),
        (4, "four"),
    ]


def test_read_surrounding_reports_negative_unknown_and_over_limit(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    reference = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="user",
            source="voice",
            text="only",
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    negative = repository.read_surrounding(reference, before=-1, after=0)
    unknown = repository.read_surrounding(
        JournalEventRef("20260716-153000-ab12", 5), before=1, after=1
    )
    clipped_to_session = repository.read_surrounding(
        reference, before=HISTORY_READ_MAX_EVENTS_PER_RANGE, after=0
    )

    assert negative.status is HistoryEventRangeStatus.NEGATIVE_CONTEXT_LIMIT
    assert unknown.status is HistoryEventRangeStatus.UNKNOWN_REFERENCE
    assert clipped_to_session.status is HistoryEventRangeStatus.FOUND
    assert [event.reference for event in clipped_to_session.events] == [reference]


def test_read_surrounding_enforces_limit_after_clipping_to_session(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    references = _append_sequence(
        store,
        "20260716-153000-ab12",
        tuple(
            str(position) for position in range(HISTORY_READ_MAX_EVENTS_PER_RANGE + 1)
        ),
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    over_limit = repository.read_surrounding(
        references[-1], before=HISTORY_READ_MAX_EVENTS_PER_RANGE, after=0
    )

    assert over_limit.status is HistoryEventRangeStatus.TOO_MANY_EVENTS
    assert over_limit.requested_count == HISTORY_READ_MAX_EVENTS_PER_RANGE + 1


def test_read_session_metadata_reports_found_and_unknown(tmp_path: Path) -> None:
    store = JournalStore(tmp_path / "journal")
    _append_sequence(store, "20260716-153000-ab12", ("zero", "one", "two"))
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    found = repository.read_session("20260716-153000-ab12")
    unknown = repository.read_session("20260717-090000-cd34")

    assert found.status is HistorySessionReadStatus.FOUND
    assert found.session is not None
    assert found.session.session_id == "20260716-153000-ab12"
    assert found.session.first_event_position == 0
    assert found.session.last_event_position == 2
    assert found.session.event_count == 3
    assert found.session.first_timestamp == "2026-07-16T15:30:00+01:00"
    assert found.session.last_timestamp == "2026-07-16T15:30:02+01:00"
    assert unknown.status is HistorySessionReadStatus.UNKNOWN_SESSION
    assert unknown.session is None


def test_read_first_event_with_source_returns_the_earliest_matching_event(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    session_id = "20260716-153000-ab12"
    for position, (source, text) in enumerate(
        (
            ("text", "question"),
            (MCP_CANVAS_SOURCE, "first canvas"),
            (MCP_CANVAS_SOURCE, "second"),
        )
    ):
        store.append(
            _event(
                session_id=session_id,
                timestamp=f"2026-07-16T15:30:0{position}+01:00",
                role="user" if source == "text" else "assistant",
                source=source,
                text=text,
                metadata={"caller": {"name": "claude"}} if position == 1 else {},
            )
        )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    event = repository.read_first_event_with_source(session_id, MCP_CANVAS_SOURCE)

    assert event is not None
    assert event.reference == JournalEventRef(session_id, 1)
    assert event.metadata == {"caller": {"name": "claude"}}


def test_read_first_event_with_source_is_none_when_session_lacks_the_source(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    _append_sequence(store, "20260716-153000-ab12", ("zero", "one"))
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    assert (
        repository.read_first_event_with_source(
            "20260716-153000-ab12", MCP_CANVAS_SOURCE
        )
        is None
    )
    assert (
        repository.read_first_event_with_source(
            "20260717-090000-cd34", MCP_CANVAS_SOURCE
        )
        is None
    )


def test_read_first_event_with_source_is_none_before_the_first_rebuild(
    tmp_path: Path,
) -> None:
    repository = HistoryCorpusRepository(
        JournalStore(tmp_path / "journal"), tmp_path / "derived"
    )

    assert (
        repository.read_first_event_with_source(
            "20260716-153000-ab12", MCP_CANVAS_SOURCE
        )
        is None
    )


def test_read_ranges_returns_ordered_ranges_and_per_range_outcomes(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    _append_sequence(store, "20260716-153000-ab12", ("zero", "one", "two"))
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    result = repository.read_ranges(
        (
            HistoryEventRange(
                JournalEventRef("20260716-153000-ab12", 0),
                JournalEventRef("20260716-153000-ab12", 1),
            ),
            HistoryEventRange(
                JournalEventRef("20260716-153000-ab12", 2),
                JournalEventRef("20260716-153000-ab12", 9),
            ),
        )
    )

    assert result.status is HistoryBatchReadStatus.ACCEPTED
    assert [range_read.status for range_read in result.ranges] == [
        HistoryEventRangeStatus.FOUND,
        HistoryEventRangeStatus.UNKNOWN_END_REFERENCE,
    ]
    assert [event.text for event in result.ranges[0].events] == ["zero", "one"]
    assert result.total_events == 2


def test_read_ranges_enforces_batch_count_and_total_result_caps(
    tmp_path: Path,
) -> None:
    repository = HistoryCorpusRepository(
        JournalStore(tmp_path / "journal"), tmp_path / "derived"
    )
    unit_range = HistoryEventRange(
        JournalEventRef("20260716-153000-ab12", 0),
        JournalEventRef("20260716-153000-ab12", 0),
    )
    too_many_ranges = (unit_range,) * (HISTORY_READ_MAX_BATCH_RANGES + 1)
    too_many_events = (
        HistoryEventRange(
            JournalEventRef("20260716-153000-ab12", 0),
            JournalEventRef("20260716-153000-ab12", HISTORY_READ_MAX_TOTAL_EVENTS),
        ),
    )

    range_count_result = repository.read_ranges(too_many_ranges)
    total_count_result = repository.read_ranges(too_many_events)

    assert range_count_result.status is HistoryBatchReadStatus.TOO_MANY_RANGES
    assert range_count_result.ranges == ()
    assert range_count_result.max_ranges == HISTORY_READ_MAX_BATCH_RANGES
    assert total_count_result.status is HistoryBatchReadStatus.TOO_MANY_EVENTS
    assert total_count_result.ranges == ()
    assert total_count_result.max_events == HISTORY_READ_MAX_TOTAL_EVENTS


def test_read_ranges_total_cap_cannot_be_bypassed_by_splitting_ranges(
    tmp_path: Path,
) -> None:
    repository = HistoryCorpusRepository(
        JournalStore(tmp_path / "journal"), tmp_path / "derived"
    )
    ranges = (
        HistoryEventRange(
            JournalEventRef("20260716-153000-ab12", 0),
            JournalEventRef("20260716-153000-ab12", 199),
        ),
        HistoryEventRange(
            JournalEventRef("20260716-153000-ab12", 200),
            JournalEventRef("20260716-153000-ab12", 399),
        ),
        HistoryEventRange(
            JournalEventRef("20260716-153000-ab12", 400),
            JournalEventRef("20260716-153000-ab12", 599),
        ),
    )

    result = repository.read_ranges(ranges)

    assert result.status is HistoryBatchReadStatus.TOO_MANY_EVENTS
    assert result.ranges == ()
    assert result.requested_events == 600
    assert result.max_events == HISTORY_READ_MAX_TOTAL_EVENTS


def test_read_methods_use_corpus_without_replaying_raw_journal(tmp_path: Path) -> None:
    store = JournalStore(tmp_path / "journal")
    reference = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="user",
            source="voice",
            text="stored in corpus",
        )
    )
    derived_root = tmp_path / "derived"
    HistoryCorpusRepository(store, derived_root).rebuild()
    repository = HistoryCorpusRepository(
        _FailingReadStore(tmp_path / "journal"), derived_root
    )

    result = repository.read_event(reference)

    assert result.status is HistoryEventReadStatus.FOUND
    assert result.event is not None
    assert result.event.text == "stored in corpus"


def test_reads_do_not_modify_corpus_or_raw_journal(tmp_path: Path) -> None:
    journal_root = tmp_path / "journal"
    store = JournalStore(journal_root)
    reference = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="user",
            source="voice",
            text="stable",
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()
    events_path = journal_root / reference.session_id / "events.jsonl"
    before = (events_path.read_bytes(), repository.db_path.read_bytes())

    repository.read_event(reference)
    repository.read_events((reference,))
    repository.read_range(HistoryEventRange(reference, reference))
    repository.read_surrounding(reference, before=0, after=0)
    repository.read_session(reference.session_id)
    repository.read_ranges((HistoryEventRange(reference, reference),))

    assert (events_path.read_bytes(), repository.db_path.read_bytes()) == before


class _FailingReadStore(JournalStore):
    def list_sessions(self) -> list[JournalSessionSummary]:
        return [
            JournalSessionSummary(
                session_id="20260716-153000-ab12",
                first_timestamp="2026-07-16T15:30:00+01:00",
                last_timestamp="2026-07-16T15:30:00+01:00",
            )
        ]

    def read_session(self, session_id: str):  # type: ignore[no-untyped-def]
        raise RuntimeError("boom")


def _event(
    *,
    session_id: str,
    timestamp: str,
    role: str,
    source: str,
    text: str,
    media: tuple[str, ...] = (),
    transcript: str | None = None,
    metadata: dict | None = None,
) -> JournalEvent:
    return JournalEvent(
        session_id=session_id,
        timestamp=timestamp,
        source=source,
        role=role,
        text=text,
        media=media,
        transcript=transcript,
        metadata=metadata or {},
    )


# --- Spoken-derivative locator FTS (story-v1.9.1 task 3) --------------------

_LOCATOR_DB_COLUMN_ORDER = (
    "session_id",
    "event_position",
    "timestamp",
    "timestamp_sort",
    "text",
)


def _derivative_rows(repository: HistoryCorpusRepository) -> list[tuple]:
    with sqlite3.connect(repository.db_path) as connection:
        return list(
            connection.execute(
                """
                SELECT session_id, event_position, timestamp, timestamp_sort, text
                FROM history_corpus_derivative_fts
                ORDER BY session_id, event_position
                """
            )
        )


def _canonical_fts_full_rows(repository: HistoryCorpusRepository) -> list[tuple]:
    with sqlite3.connect(repository.db_path) as connection:
        return list(
            connection.execute(
                """
                SELECT session_id, event_position, timestamp, timestamp_sort,
                       event_date, role, source, text
                FROM history_corpus_event_fts
                ORDER BY session_id, event_position
                """
            )
        )


def _canonical_fts_search_hits(repository: HistoryCorpusRepository, query: str) -> list:
    with sqlite3.connect(repository.db_path) as connection:
        return list(
            connection.execute(
                "SELECT session_id, event_position FROM history_corpus_event_fts "
                "WHERE history_corpus_event_fts MATCH ? "
                "ORDER BY session_id, event_position",
                (query,),
            )
        )


def _derivative_fts_search_hits(
    repository: HistoryCorpusRepository, query: str
) -> list:
    with sqlite3.connect(repository.db_path) as connection:
        return list(
            connection.execute(
                "SELECT session_id, event_position FROM history_corpus_derivative_fts "
                "WHERE history_corpus_derivative_fts MATCH ? "
                "ORDER BY session_id, event_position",
                (query,),
            )
        )


def test_derivative_projected_for_assistant_event_with_spoken_derivative(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    reference = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="assistant",
            source="assistant",
            text="Канонический ответ на экране.",
            metadata={"spoken_derivative": "Слушай, реле перегрелось из-за пыли."},
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")

    repository.rebuild()

    rows = _derivative_rows(repository)
    assert len(rows) == 1
    session_id, event_position, timestamp, timestamp_sort, text = rows[0]
    assert session_id == reference.session_id
    assert event_position == reference.event_position
    assert timestamp == "2026-07-16T15:30:00+01:00"
    assert timestamp_sort == pytest.approx(
        datetime.fromisoformat("2026-07-16T15:30:00+01:00").timestamp()
    )
    assert text == "Слушай, реле перегрелось из-за пыли."


def test_derivative_projection_keeps_canonical_fts_byte_identical(
    tmp_path: Path,
) -> None:
    # Two otherwise identical corpora that differ ONLY in the assistant event's
    # metadata.spoken_derivative: the canonical FTS projection and its MATCH
    # behavior must be identical for both (physical-separation guarantee).
    plain_store = JournalStore(tmp_path / "journal_plain")
    derivative_store = JournalStore(tmp_path / "journal_derivative")
    for store, derivative in (
        (plain_store, None),
        (derivative_store, "слышанная фраза про фильтр"),
    ):
        store.append(
            _event(
                session_id="20260716-153000-ab12",
                timestamp="2026-07-16T15:30:00+01:00",
                role="assistant",
                source="assistant",
                text="Канонический ответ номер 0.",
            )
        )
        store.append(
            _event(
                session_id="20260716-153000-ab12",
                timestamp="2026-07-16T15:30:01+01:00",
                role="assistant",
                source="assistant",
                text="Канонический ответ номер 1.",
                metadata=(
                    {"spoken_derivative": derivative} if derivative is not None else {}
                ),
            )
        )
    plain_repository = HistoryCorpusRepository(plain_store, tmp_path / "plain_derived")
    derivative_repository = HistoryCorpusRepository(
        derivative_store, tmp_path / "derivative_derived"
    )

    plain_repository.rebuild()
    derivative_repository.rebuild()

    assert _canonical_fts_full_rows(derivative_repository) == (
        _canonical_fts_full_rows(plain_repository)
    )
    derivative_only_phrase = '"слышанная фраза"'
    assert _canonical_fts_search_hits(
        plain_repository, derivative_only_phrase
    ) == _canonical_fts_search_hits(derivative_repository, derivative_only_phrase)
    # Sanity for the comparison itself: the derivative store does carry the
    # locator row, so a canonical-only comparison is meaningful.
    assert len(_derivative_rows(derivative_repository)) == 1
    assert _derivative_rows(plain_repository) == []


def test_events_without_spoken_derivative_project_no_locator_rows(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="assistant",
            source="assistant",
            text="Обычный режим 1-2 ответ.",
        )
    )
    store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:01+01:00",
            role="user",
            source="voice",
            text="Вопрос пользователя.",
            metadata={"spoken_derivative": "производная у пользователя не бывает"},
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")

    repository.rebuild()

    assert _derivative_rows(repository) == []


def test_rebuild_populates_derivatives_for_mixed_mode_corpus(tmp_path: Path) -> None:
    store = JournalStore(tmp_path / "journal")
    session_id = "20260716-153000-ab12"
    start = datetime.fromisoformat("2026-07-16T15:30:00+01:00")
    store.append(
        _event(
            session_id=session_id,
            timestamp=(start + timedelta(seconds=0)).isoformat(),
            role="user",
            source="voice",
            text="Расскажи про реле.",
        )
    )
    store.append(
        _event(
            session_id=session_id,
            timestamp=(start + timedelta(seconds=1)).isoformat(),
            role="assistant",
            source="assistant",
            text="Реле исправно.",
        )
    )
    derivative_ref = store.append(
        _event(
            session_id=session_id,
            timestamp=(start + timedelta(seconds=2)).isoformat(),
            role="assistant",
            source="assistant",
            text="Реле перегрелось после обеда.",
            metadata={"spoken_derivative": "Реле перегрелось, надо почистить фильтр."},
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")

    repository.rebuild()

    assert _derivative_rows(repository) == [
        (
            derivative_ref.session_id,
            derivative_ref.event_position,
            "2026-07-16T15:30:02+01:00",
            pytest.approx(
                datetime.fromisoformat("2026-07-16T15:30:02+01:00").timestamp()
            ),
            "Реле перегрелось, надо почистить фильтр.",
        )
    ]


def test_project_event_reprojects_derivative_without_duplicates(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    reference = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="assistant",
            source="assistant",
            text="Ответ.",
            metadata={"spoken_derivative": "производная фраза"},
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    # Poison the projected row with stale text provenance is wrong about:
    # the re-projection must rebuild the row from the journal record, not
    # merely avoid duplicating it.
    with sqlite3.connect(repository.db_path) as connection:
        connection.execute("BEGIN")
        connection.execute(
            "DELETE FROM history_corpus_derivative_fts "
            "WHERE session_id = ? AND event_position = ?",
            (reference.session_id, reference.event_position),
        )
        connection.execute(
            "INSERT INTO history_corpus_derivative_fts "
            "(session_id, event_position, timestamp, timestamp_sort, text) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                reference.session_id,
                reference.event_position,
                "2000-01-01T00:00:00+00:00",
                0.0,
                "устаревший текст производной",
            ),
        )
        connection.commit()

    repository.project_event(store.read_session(reference.session_id).records[0])

    rows = _derivative_rows(repository)
    assert rows == [
        (
            reference.session_id,
            reference.event_position,
            "2026-07-16T15:30:00+01:00",
            pytest.approx(
                datetime.fromisoformat("2026-07-16T15:30:00+01:00").timestamp()
            ),
            "производная фраза",
        )
    ]


def test_update_session_projection_keeps_derivative_single(tmp_path: Path) -> None:
    store = JournalStore(tmp_path / "journal")
    reference = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="assistant",
            source="assistant",
            text="Ответ.",
            metadata={"spoken_derivative": "слышанная фраза"},
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    # Stale row for the same key: session re-projection must rebuild it from
    # the journal, not leave the stale text in place.
    with sqlite3.connect(repository.db_path) as connection:
        connection.execute("BEGIN")
        connection.execute(
            "DELETE FROM history_corpus_derivative_fts WHERE session_id = ?",
            (reference.session_id,),
        )
        connection.execute(
            "INSERT INTO history_corpus_derivative_fts "
            "(session_id, event_position, timestamp, timestamp_sort, text) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                reference.session_id,
                reference.event_position,
                "2000-01-01T00:00:00+00:00",
                0.0,
                "несвежий производный текст",
            ),
        )
        connection.commit()

    repository.update_session_projection(reference.session_id)

    assert _derivative_rows(repository) == [
        (
            reference.session_id,
            reference.event_position,
            "2026-07-16T15:30:00+01:00",
            pytest.approx(
                datetime.fromisoformat("2026-07-16T15:30:00+01:00").timestamp()
            ),
            "слышанная фраза",
        )
    ]


def test_delete_session_projection_removes_only_that_sessions_derivatives(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    keep_ref = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="assistant",
            source="assistant",
            text="Оставшийся ответ.",
            metadata={"spoken_derivative": "оставшаяся производная"},
        )
    )
    drop_ref = store.append(
        _event(
            session_id="20260717-090000-cd34",
            timestamp="2026-07-17T09:00:00+01:00",
            role="assistant",
            source="assistant",
            text="Удаляемый ответ.",
            metadata={"spoken_derivative": "удаляемая производная"},
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    repository.delete_session_projection(drop_ref.session_id)

    assert _derivative_rows(repository) == [
        (
            keep_ref.session_id,
            keep_ref.event_position,
            "2026-07-16T15:30:00+01:00",
            pytest.approx(
                datetime.fromisoformat("2026-07-16T15:30:00+01:00").timestamp()
            ),
            "оставшаяся производная",
        )
    ]


def test_delete_event_projection_removes_only_that_events_derivative_row(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    keep_same_session = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="assistant",
            source="assistant",
            text="Оставшийся ответ той же сессии.",
            metadata={"spoken_derivative": "оставшаяся производная"},
        )
    )
    drop_ref = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:05+01:00",
            role="assistant",
            source="assistant",
            text="Удаляемый ответ.",
            metadata={"spoken_derivative": "удаляемая производная"},
        )
    )
    keep_other_session = store.append(
        _event(
            session_id="20260717-090000-cd34",
            timestamp="2026-07-17T09:00:00+01:00",
            role="assistant",
            source="assistant",
            text="Ответ другой сессии.",
            metadata={"spoken_derivative": "чужая производная"},
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    with closing(sqlite3.connect(repository.db_path)) as connection, connection:
        repository._delete_event_projection(connection, drop_ref)

    assert _derivative_rows(repository) == [
        (
            keep_same_session.session_id,
            keep_same_session.event_position,
            "2026-07-16T15:30:00+01:00",
            pytest.approx(
                datetime.fromisoformat("2026-07-16T15:30:00+01:00").timestamp()
            ),
            "оставшаяся производная",
        ),
        (
            keep_other_session.session_id,
            keep_other_session.event_position,
            "2026-07-17T09:00:00+01:00",
            pytest.approx(
                datetime.fromisoformat("2026-07-17T09:00:00+01:00").timestamp()
            ),
            "чужая производная",
        ),
    ]

    # Full parity with the canonical FTS: the same delete must have removed
    # exactly the same key there as well (delete parity, not content equality).
    canonical_refs = [(row[0], row[1]) for row in _canonical_fts_full_rows(repository)]
    assert (drop_ref.session_id, drop_ref.event_position) not in canonical_refs
    assert (keep_same_session.session_id, keep_same_session.event_position) in (
        canonical_refs
    )


def test_derivative_only_phrase_is_not_matchable_through_canonical_fts(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="assistant",
            source="assistant",
            text="Канонический ответ про насос.",
            metadata={"spoken_derivative": "услышали уникальное слово квазимодо"},
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()

    # A quoted multi-token phrase that exists only in the derivative text.
    phrase = '"уникальное слово квазимодо"'
    assert _derivative_fts_search_hits(repository, phrase) == [
        ("20260716-153000-ab12", 0)
    ]
    assert _canonical_fts_search_hits(repository, phrase) == []
    # The owning event remains reachable through its canonical text by its
    # own phrase, so canonical FTS is functional alongside the locator table.
    assert _canonical_fts_search_hits(repository, '"канонический ответ"') == [
        ("20260716-153000-ab12", 0)
    ]


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_spoken_derivative_projects_no_locator_row(
    tmp_path: Path, blank: str
) -> None:
    store = JournalStore(tmp_path / "journal")
    store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="assistant",
            source="assistant",
            text="Ответ без производной.",
            metadata={"spoken_derivative": blank},
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")

    repository.rebuild()

    assert _derivative_rows(repository) == []


def test_locator_fts_table_exists_without_schema_version_bump(tmp_path: Path) -> None:
    repository = HistoryCorpusRepository(
        JournalStore(tmp_path / "journal"), tmp_path / "derived"
    )
    repository.rebuild()

    assert CURRENT_HISTORY_CORPUS_SCHEMA_VERSION == 2
    with sqlite3.connect(repository.db_path) as connection:
        version = connection.execute(
            "SELECT value FROM history_corpus_meta WHERE key = 'schema_version'"
        ).fetchone()
        columns = [
            row[1]
            for row in connection.execute(
                "PRAGMA table_info(history_corpus_derivative_fts)"
            )
        ]
    assert version == (str(CURRENT_HISTORY_CORPUS_SCHEMA_VERSION),)
    # The locator row shape stays exactly what task 4 needs: the owner ref,
    # ordering fields, and the derivative text - no extra columns.
    assert columns == list(_LOCATOR_DB_COLUMN_ORDER)


# --- Locator query path (story-v1.9.1 task 4) -------------------------------


def _locator_corpus(
    tmp_path: Path,
) -> tuple[HistoryCorpusRepository, JournalEventRef, JournalEventRef]:
    store = JournalStore(tmp_path / "journal")
    canonical_ref = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:00+01:00",
            role="assistant",
            source="assistant",
            text="Канонический ответ про насос.",
        )
    )
    located_ref = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:05+01:00",
            role="assistant",
            source="assistant",
            text="Реле перегрелось после обеда.",
            metadata={"spoken_derivative": "напоминаю, реле перегрелось из-за пыли"},
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()
    return repository, canonical_ref, located_ref


def test_locator_query_returns_owning_ref_canonical_text_and_derivative_snippet(
    tmp_path: Path,
) -> None:
    repository, _, located_ref = _locator_corpus(tmp_path)
    canonical_text_marker = "после обеда"

    result = repository.search_locator(
        HistoryLocatorRequest(query="перегрелось из-за пыли")
    )

    assert result.status is HistorySearchStatus.ACCEPTED
    assert len(result.hits) == 1
    hit = result.hits[0]
    assert hit.reference == located_ref
    # Canonical text is the authoritative content, hydrated from the event.
    assert hit.canonical_text == "Реле перегрелось после обеда."
    # The snippet comes from the derivative, for recognition only: it must
    # carry a phrase that exists ONLY in the derivative text (snippet markup
    # brackets the matched tokens).
    assert "из" in hit.snippet and "пыли" in hit.snippet
    assert hit.snippet != hit.canonical_text
    assert canonical_text_marker not in hit.snippet
    assert hit.provenance.source_kind is ProvenanceSourceKind.SPOKEN_DERIVATIVE
    assert hit.provenance.eligibility == frozenset({ProvenanceEligibility.LOCATOR_ONLY})
    assert hit.provenance.is_canonical is False


def test_locator_query_filters_by_more_session_ids_than_the_placeholder_threshold(
    tmp_path: Path,
) -> None:
    store = JournalStore(tmp_path / "journal")
    inside_ref = store.append(
        _event(
            session_id="20260716-153000-ab12",
            timestamp="2026-07-16T15:30:05+01:00",
            role="assistant",
            source="assistant",
            text="Реле перегрелось после обеда.",
            metadata={"spoken_derivative": "напоминаю, реле перегрелось из-за пыли"},
        )
    )
    store.append(
        _event(
            session_id="20260717-090000-cd34",
            timestamp="2026-07-17T09:00:05+01:00",
            role="assistant",
            source="assistant",
            text="Реле перегрелось утром.",
            metadata={"spoken_derivative": "напоминаю, реле перегрелось из-за пыли"},
        )
    )
    repository = HistoryCorpusRepository(store, tmp_path / "derived")
    repository.rebuild()
    crowd = tuple(f"20200101-000000-{index:06x}" for index in range(500))

    result = repository.search_locator(
        HistoryLocatorRequest(
            query="перегрелось из-за пыли",
            session_ids=(*crowd, inside_ref.session_id),
            limit=5,
        )
    )

    assert result.status is HistorySearchStatus.ACCEPTED
    assert [hit.reference for hit in result.hits] == [inside_ref]


def test_locator_query_rejects_bad_limit_and_respects_date_filters(
    tmp_path: Path,
) -> None:
    repository, _, _ = _locator_corpus(tmp_path)

    invalid_limit = repository.search_locator(
        HistoryLocatorRequest(query="перегрелось", limit=0)
    )
    assert invalid_limit.status is HistorySearchStatus.INVALID_LIMIT

    over_cap = repository.search_locator(
        HistoryLocatorRequest(query="перегрелось", limit=HISTORY_SEARCH_MAX_RESULTS + 1)
    )
    assert over_cap.status is HistorySearchStatus.TOO_MANY_RESULTS

    future = repository.search_locator(
        HistoryLocatorRequest(
            query="перегрелось",
            date_from="2026-07-17",
            date_to="2026-07-17",
        )
    )
    assert future.status is HistorySearchStatus.ACCEPTED
    assert future.hits == ()


def test_locator_query_is_unavailable_before_projection(tmp_path: Path) -> None:
    store = JournalStore(tmp_path / "journal")
    repository = HistoryCorpusRepository(store, tmp_path / "derived")

    result = repository.search_locator(HistoryLocatorRequest(query="что-нибудь"))

    assert result.status is HistorySearchStatus.UNAVAILABLE
    assert result.hits == ()


def test_locator_query_without_a_heard_phrase_returns_no_matches(
    tmp_path: Path,
) -> None:
    # A locator search without a phrase (date-only browsing) must not dump
    # every derivative as a "heard" match: the locator is a phrase-lookup
    # surface, not a feed of everything spoken.
    repository, _, _ = _locator_corpus(tmp_path)

    result = repository.search_locator(
        HistoryLocatorRequest(query="", date_from="2026-07-16", date_to="2026-07-16")
    )

    assert result.status is HistorySearchStatus.ACCEPTED
    assert result.hits == ()


def test_canonical_search_never_returns_derivative_only_phrase(
    tmp_path: Path,
) -> None:
    repository, _, _ = _locator_corpus(tmp_path)

    canonical = repository.search(HistorySearchRequest(query="из-за пыли"))
    locator = repository.search_locator(HistoryLocatorRequest(query="из-за пыли"))

    assert canonical.status is HistorySearchStatus.ACCEPTED
    assert canonical.hits == ()
    assert locator.status is HistorySearchStatus.ACCEPTED
    assert len(locator.hits) == 1


def test_derivative_phrase_never_enters_hybrid_retrieval_candidates(
    tmp_path: Path,
) -> None:
    from jarvis.core.config import HistorySemanticSettings
    from jarvis.journal.retrieval import (
        HistoryRetrievalQuery,
        HistoryRetrievalService,
        HistoryRetrievalStatus,
    )

    repository, _, _ = _locator_corpus(tmp_path)
    service = HistoryRetrievalService(
        repository,
        _NoSemanticCandidates(),
        HistorySemanticSettings(
            model="locator-fixture",
            query_prefix="",
            passage_prefix="",
            separation=0.05,
            top_ratio=0.98,
            dimension=1,
        ),
    )

    result = service.retrieve(HistoryRetrievalQuery(query="из-за пыли", limit=5))

    assert result.status is HistoryRetrievalStatus.ACCEPTED
    # The no-auto-promotion invariant: none of the fused candidates may be
    # derived from a spoken derivative - corpus text only.
    for candidate in result.candidates:
        assert "из-за пыли" not in candidate.text
    assert result.lexical_count == 0
    assert result.semantic_count == 0


class _NoSemanticCandidates:
    def query(self, request: object) -> object:
        from jarvis.journal.semantic import (
            SemanticCandidateResult,
            SemanticCandidateStatus,
        )

        return SemanticCandidateResult(SemanticCandidateStatus.UNAVAILABLE)


def _append_sequence(
    store: JournalStore, session_id: str, texts: tuple[str, ...]
) -> tuple[JournalEventRef, ...]:
    references = []
    start = datetime.fromisoformat("2026-07-16T15:30:00+01:00")
    for position, text in enumerate(texts):
        timestamp = start + timedelta(seconds=position)
        references.append(
            store.append(
                _event(
                    session_id=session_id,
                    timestamp=timestamp.isoformat(),
                    role="user" if position % 2 == 0 else "assistant",
                    source="voice" if position % 2 == 0 else "assistant",
                    text=text,
                )
            )
        )
    return tuple(references)
