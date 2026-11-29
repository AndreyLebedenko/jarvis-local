from dataclasses import dataclass
from pathlib import Path

from jarvis.core.bus import EventBus
from jarvis.core.config import HISTORY_TOOL_PROVIDER_NAME, DataBoundary, McpSettings
from jarvis.core.solo_session import SoloSessionState
from jarvis.journal import (
    AnnotationCandidateIdentity,
    HistoryBatchRead,
    HistoryBatchReadStatus,
    HistoryCorpusEvent,
    HistoryEventRange,
    HistoryEventRangeRead,
    HistoryEventRangeStatus,
    HistoryEventRefsRead,
    HistoryEventRefsReadStatus,
    HistoryRetrievalCandidate,
    HistoryRetrievalCandidateKind,
    HistoryRetrievalQuery,
    HistoryRetrievalResult,
    HistoryRetrievalSourceMode,
    HistoryRetrievalStatus,
    JournalEventRef,
    SessionProjectRepository,
    SessionProjectScope,
)
from jarvis.journal.annotation import AnnotationTarget
from jarvis.journal.external_canvas import MCP_CANVAS_SOURCE
from jarvis.journal.provenance import (
    ProvenanceDescriptor,
    ProvenanceSourceKind,
    ProvenanceTarget,
    provenance_descriptor_from_annotation_identity,
)
from jarvis.tools.history import (
    READ_HISTORY_RANGES_TOOL_NAME,
    READ_HISTORY_TOOL_NAME,
    SEARCH_HISTORY_TOOL_NAME,
    HistoryToolProvider,
)
from jarvis.tools.host import McpHost, McpModuleStatus
from jarvis.tools.registry import ToolRegistry


def _event_candidate(
    *,
    text: str,
    role: str = "user",
    source: str = "text",
    text_is_transcript: bool = False,
    source_mode: HistoryRetrievalSourceMode = HistoryRetrievalSourceMode.LEXICAL,
    combined_rank: int = 1,
    semantic_score: float | None = None,
    lexical_score: float | None = None,
    lexical_rank: int | None = None,
) -> HistoryRetrievalCandidate:
    """A hand-built event candidate carrying the descriptor the retrieval
    service would compute for the same event (story-v1.9.1 task 2)."""
    reference = JournalEventRef("20260801-100000-ab12", 3)
    source_kind = (
        ProvenanceSourceKind.TRANSCRIPT
        if text_is_transcript
        else ProvenanceSourceKind.RAW_EVENT
    )
    return HistoryRetrievalCandidate(
        reference=reference,
        text=text,
        timestamp="2026-08-01T10:00:00Z",
        role=role,
        source=source,
        source_mode=source_mode,
        combined_rank=combined_rank,
        kind=HistoryRetrievalCandidateKind.EVENT,
        provenance=ProvenanceDescriptor(
            source_kind=source_kind,
            eligibility=source_kind.eligibility,
            target=ProvenanceTarget(event_ref=reference),
            is_canonical=not text_is_transcript,
        ),
        semantic_score=semantic_score,
        lexical_score=lexical_score,
        lexical_rank=lexical_rank,
    )


def _annotation_candidate(
    *,
    source_mode: HistoryRetrievalSourceMode = HistoryRetrievalSourceMode.SEMANTIC,
    combined_rank: int = 1,
    semantic_score: float | None = None,
) -> HistoryRetrievalCandidate:
    identity = AnnotationCandidateIdentity(
        annotation_id="ann-1",
        session_id="20260801-100000-ab12",
        source="generated",
        start_position=2,
        end_position=5,
    )
    return HistoryRetrievalCandidate(
        reference=None,
        text="Пользователь предпочитает краткие ответы.",
        timestamp="2026-08-01T10:00:00Z",
        role="annotation",
        source="generated",
        source_mode=source_mode,
        combined_rank=combined_rank,
        kind=HistoryRetrievalCandidateKind.ANNOTATION,
        annotation=identity,
        provenance=ProvenanceDescriptor(
            source_kind=ProvenanceSourceKind.ANNOTATION,
            eligibility=ProvenanceSourceKind.ANNOTATION.eligibility,
            target=ProvenanceTarget(
                annotation=AnnotationTarget(
                    identity.session_id, identity.start_position, identity.end_position
                )
            ),
            is_canonical=False,
        ),
        semantic_score=semantic_score,
    )


def _event_candidate_with_provenance(
    *,
    text: str = "Stored relay answer.",
    text_is_transcript: bool = False,
    combined_rank: int = 1,
) -> HistoryRetrievalCandidate:
    """Locally named wrapper over `_event_candidate` with the fixture's
    original defaults - one helper per candidate shape in this module."""
    return _event_candidate(
        text=text,
        source="voice" if text_is_transcript else "text",
        text_is_transcript=text_is_transcript,
        combined_rank=combined_rank,
        lexical_score=-0.2,
        lexical_rank=1,
    )


def _annotation_candidate_with_provenance(
    *,
    start_position: int | None = None,
    end_position: int | None = None,
    combined_rank: int = 1,
) -> HistoryRetrievalCandidate:
    del start_position, end_position
    return _annotation_candidate(combined_rank=combined_rank)


async def test_search_history_serializes_provenance_for_raw_event() -> None:
    candidate = _event_candidate_with_provenance()
    _, _, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED,
            candidates=(candidate,),
            lexical_count=1,
            returned_count=1,
        )
    )

    result = await provider.call_tool(
        SEARCH_HISTORY_TOOL_NAME,
        {"query": "relay", "limit": 1},
    )

    assert result.is_error is False
    [item] = result.structured_content["results"]
    provenance = item["provenance"]
    assert provenance["source_kind"] == "raw_event"
    assert provenance["is_canonical"] is True
    assert provenance["target"] == {
        "event_ref": {
            "session_id": "20260801-100000-ab12",
            "event_position": 3,
        },
        "annotation": None,
    }


async def test_search_history_serializes_provenance_for_transcript_event() -> None:
    candidate = _event_candidate_with_provenance(
        text="альфа код доступ слышан", text_is_transcript=True
    )
    _, _, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED,
            candidates=(candidate,),
            lexical_count=1,
            returned_count=1,
        )
    )

    result = await provider.call_tool(
        SEARCH_HISTORY_TOOL_NAME,
        {"query": "альфа", "limit": 1},
    )

    assert result.is_error is False
    [item] = result.structured_content["results"]
    provenance = item["provenance"]
    assert provenance["source_kind"] == "transcript"
    assert provenance["is_canonical"] is False
    assert provenance["target"] == {
        "event_ref": {
            "session_id": "20260801-100000-ab12",
            "event_position": 3,
        },
        "annotation": None,
    }
    # The backward-compatible framing now rides on the provenance field
    # alone: source_kind "transcript" is the transcript signal.
    assert provenance["source_kind"] == "transcript"


async def test_search_history_serializes_provenance_for_annotation() -> None:
    candidate = _annotation_candidate_with_provenance(start_position=2, end_position=5)
    _, _, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED,
            candidates=(candidate,),
            returned_count=1,
        )
    )

    result = await provider.call_tool(
        SEARCH_HISTORY_TOOL_NAME,
        {"query": "краткие ответы", "limit": 1},
    )

    assert result.is_error is False
    [item] = result.structured_content["results"]
    provenance = item["provenance"]
    assert provenance["source_kind"] == "annotation"
    assert provenance["is_canonical"] is False
    assert provenance["target"] == {
        "event_ref": None,
        "annotation": {
            "session_id": "20260801-100000-ab12",
            "start_position": 2,
            "end_position": 5,
        },
    }
    # The annotation item keeps only its id; the session/range target shape
    # lives solely in provenance.target (one shape, one place).
    assert item["annotation_id"] == "ann-1"


async def test_search_history_provenance_follows_descriptor_over_legacy_fields() -> (
    None
):
    # Sentinel: the serialized provenance must come from the descriptor, not
    # re-derived from kind. The legacy kind field here deliberately
    # contradicts the descriptor; the descriptor wins.
    reference = JournalEventRef("20260801-100000-ab12", 3)
    candidate = HistoryRetrievalCandidate(
        reference=reference,
        text="Stored transcript answer.",
        timestamp="2026-08-01T10:00:00Z",
        role="user",
        source="text",
        source_mode=HistoryRetrievalSourceMode.LEXICAL,
        combined_rank=1,
        lexical_score=-0.2,
        lexical_rank=1,
        kind=HistoryRetrievalCandidateKind.EVENT,
        # The descriptor truth: this is a derived transcript.
        provenance=ProvenanceDescriptor(
            source_kind=ProvenanceSourceKind.TRANSCRIPT,
            eligibility=ProvenanceSourceKind.TRANSCRIPT.eligibility,
            target=ProvenanceTarget(event_ref=reference),
            is_canonical=False,
        ),
    )
    _, _, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED,
            candidates=(candidate,),
            lexical_count=1,
            returned_count=1,
        )
    )

    result = await provider.call_tool(
        SEARCH_HISTORY_TOOL_NAME, {"query": "anything", "limit": 1}
    )

    assert result.is_error is False
    [item] = result.structured_content["results"]
    assert item["provenance"]["source_kind"] == "transcript"
    assert item["provenance"]["is_canonical"] is False


async def test_search_history_fails_loudly_when_candidate_lacks_descriptor() -> None:
    # A candidate without a descriptor must surface as a tool error, never be
    # silently re-derived from kind/text_is_transcript (codex review of the
    # green commit: the removed fallback misclassified transcript candidates).
    # Dispatched through the MCP host, whose per-call boundary converts the
    # raised ValueError into a failed dispatch.
    candidate = _event_candidate_with_provenance()
    missing_descriptor = HistoryRetrievalCandidate(
        reference=candidate.reference,
        text=candidate.text,
        timestamp=candidate.timestamp,
        role=candidate.role,
        source=candidate.source,
        source_mode=candidate.source_mode,
        combined_rank=candidate.combined_rank,
        semantic_score=candidate.semantic_score,
        lexical_score=candidate.lexical_score,
        lexical_rank=candidate.lexical_rank,
        provenance=None,
    )
    _, _, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED,
            candidates=(missing_descriptor,),
            returned_count=1,
        )
    )
    registry = ToolRegistry()
    provider.register_tools(registry)
    host = McpHost(
        EventBus(),
        McpSettings(),
        registry=registry,
        builtin_clients={HISTORY_TOOL_PROVIDER_NAME: provider},
    )

    result = await host.dispatcher.dispatch(
        SEARCH_HISTORY_TOOL_NAME, {"query": "anything", "limit": 1}
    )

    assert result.ok is False
    assert "provenance descriptor" in str(result.error)


async def test_search_history_provenance_field_is_present_on_every_item() -> None:
    candidates = (
        _event_candidate_with_provenance(),
        _annotation_candidate_with_provenance(),
    )
    _, _, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED,
            candidates=candidates,
            lexical_count=1,
            returned_count=2,
        )
    )

    result = await provider.call_tool(
        SEARCH_HISTORY_TOOL_NAME,
        {"query": "anything", "limit": 2},
    )

    assert result.is_error is False
    items = result.structured_content["results"]
    assert len(items) == 2
    assert all("provenance" in item for item in items)
    assert [item["provenance"]["source_kind"] for item in items] == [
        "raw_event",
        "annotation",
    ]
    assert [item["provenance"]["is_canonical"] for item in items] == [True, False]


async def test_search_history_candidates_and_order_unchanged_with_provenance() -> None:
    # Additive-only regression: provenance must not filter or reorder. The
    # candidates here rank annotation first (semantic) then event (lexical) as
    # the fusion would; the serialized order and identifying fields must match
    # exactly what the pre-descriptor pipeline produced for the same input.
    candidates = (
        _annotation_candidate_with_provenance(combined_rank=1),
        _event_candidate_with_provenance(combined_rank=2),
    )
    _, _, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED,
            candidates=candidates,
            returned_count=2,
        )
    )

    result = await provider.call_tool(
        SEARCH_HISTORY_TOOL_NAME,
        {"query": "краткие ответы", "limit": 2},
    )

    assert result.is_error is False
    items = result.structured_content["results"]
    assert [(item["kind"], item["combined_rank"]) for item in items] == [
        ("annotation", 1),
        ("event", 2),
    ]
    assert [item["text"] for item in items] == [
        "Пользователь предпочитает краткие ответы.",
        "Stored relay answer.",
    ]


def _external_canvas_candidate(
    caller_name: str | None = "claude-desktop",
) -> HistoryRetrievalCandidate:
    reference = JournalEventRef("20260801-100000-ab12", 3)
    return HistoryRetrievalCandidate(
        reference=reference,
        text="Another assistant's answer.",
        timestamp="2026-08-01T10:00:00Z",
        role="assistant",
        source=MCP_CANVAS_SOURCE,
        source_mode=HistoryRetrievalSourceMode.LEXICAL,
        combined_rank=1,
        provenance=ProvenanceDescriptor(
            source_kind=ProvenanceSourceKind.EXTERNAL_CANVAS,
            eligibility=ProvenanceSourceKind.EXTERNAL_CANVAS.eligibility,
            target=ProvenanceTarget(event_ref=reference),
            is_canonical=True,
        ),
        lexical_score=-0.2,
        lexical_rank=1,
        external_caller_name=caller_name,
    )


def _external_annotation_candidate() -> HistoryRetrievalCandidate:
    identity = AnnotationCandidateIdentity(
        annotation_id="ann-ext",
        session_id="20260801-100000-ab12",
        source="generated",
    )
    return HistoryRetrievalCandidate(
        reference=None,
        text="Summary of another assistant's answer.",
        timestamp="2026-08-01T10:00:00Z",
        role="annotation",
        source="generated",
        source_mode=HistoryRetrievalSourceMode.LEXICAL,
        combined_rank=1,
        kind=HistoryRetrievalCandidateKind.ANNOTATION,
        annotation=identity,
        provenance=provenance_descriptor_from_annotation_identity(
            identity, target_is_external=True
        ),
        lexical_rank=1,
        external_caller_name="claude-desktop",
    )


async def _search_items(*candidates: HistoryRetrievalCandidate) -> list[dict]:
    _, _, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED,
            candidates=candidates,
            returned_count=len(candidates),
        )
    )
    result = await provider.call_tool(
        SEARCH_HISTORY_TOOL_NAME, {"query": "answer", "limit": len(candidates)}
    )
    assert result.is_error is False
    return result.structured_content["results"]


async def test_search_history_labels_an_external_canvas_with_kind_and_caller() -> None:
    [item] = await _search_items(_external_canvas_candidate())

    assert item["provenance"]["source_kind"] == "external_canvas"
    assert item["caller_name"] == "claude-desktop"


async def test_search_history_keeps_the_assistant_role_of_an_external_canvas() -> None:
    [item] = await _search_items(_external_canvas_candidate())

    assert item["role"] == "assistant"


async def test_search_history_labels_an_external_annotation_with_kind_and_caller() -> (
    None
):
    [item] = await _search_items(_external_annotation_candidate())

    assert item["provenance"]["source_kind"] == "external_annotation"
    assert item["caller_name"] == "claude-desktop"


async def test_search_history_reports_an_unknown_external_caller_as_null() -> None:
    [item] = await _search_items(_external_canvas_candidate(caller_name=None))

    assert item["caller_name"] is None


async def test_search_history_does_not_label_an_ordinary_assistant_answer() -> None:
    [item] = await _search_items(
        _event_candidate(text="Own answer.", role="assistant", source="assistant")
    )

    assert "caller_name" not in item
    assert item["provenance"]["source_kind"] == "raw_event"


async def _read_events(*events: HistoryCorpusEvent) -> list[dict]:
    _, _, provider = _provider(
        read_events_result=HistoryEventRefsRead(
            HistoryEventRefsReadStatus.ACCEPTED, events=events
        )
    )
    result = await provider.call_tool(
        READ_HISTORY_TOOL_NAME,
        {
            "references": [
                {
                    "session_id": event.reference.session_id,
                    "event_position": event.reference.event_position,
                }
                for event in events
            ]
        },
    )
    assert result.is_error is False
    return result.structured_content["events"]


async def test_read_history_labels_an_external_canvas_with_kind_and_caller() -> None:
    [item] = await _read_events(
        _event(
            "20260801-100000-ab12",
            0,
            text="Another assistant's answer.",
            role="assistant",
            source=MCP_CANVAS_SOURCE,
            metadata={"caller": {"name": "claude-desktop"}},
        )
    )

    assert item["source_kind"] == "external_canvas"
    assert item["caller_name"] == "claude-desktop"
    assert item["role"] == "assistant"


async def test_read_history_does_not_label_an_ordinary_assistant_event() -> None:
    [item] = await _read_events(
        _event(
            "20260801-100000-ab12",
            0,
            text="Own answer.",
            role="assistant",
            source="assistant",
        )
    )

    assert "source_kind" not in item
    assert "caller_name" not in item


def test_history_tool_descriptions_tell_the_model_what_external_items_are() -> None:
    _, _, provider = _provider()
    registry = ToolRegistry()
    provider.register_tools(registry)

    descriptions = {tool.name: tool.description for tool in registry.all()}

    for name in (
        SEARCH_HISTORY_TOOL_NAME,
        READ_HISTORY_TOOL_NAME,
        READ_HISTORY_RANGES_TOOL_NAME,
    ):
        assert "external_canvas" in descriptions[name]
        assert "another assistant" in descriptions[name]
        assert "not your own" in descriptions[name]


def _event(
    session_id: str,
    event_position: int,
    *,
    text: str,
    role: str = "user",
    source: str = "text",
    metadata: dict | None = None,
) -> HistoryCorpusEvent:
    return HistoryCorpusEvent(
        reference=JournalEventRef(session_id, event_position),
        timestamp="2026-08-01T10:00:00Z",
        timestamp_sort=1.0 + event_position,
        role=role,
        source=source,
        text=text,
        media=(),
        media_count=0,
        transcript=None,
        metadata=metadata or {},
    )


@dataclass
class FakeRetrievalService:
    result: HistoryRetrievalResult

    def __post_init__(self) -> None:
        self.calls: list[HistoryRetrievalQuery] = []

    def retrieve(self, request: HistoryRetrievalQuery) -> HistoryRetrievalResult:
        self.calls.append(request)
        return self.result


@dataclass
class FakeRepository:
    read_events_result: HistoryEventRefsRead
    read_surrounding_result: HistoryEventRangeRead
    read_ranges_result: HistoryBatchRead

    def __post_init__(self) -> None:
        self.read_events_calls: list[tuple[JournalEventRef, ...]] = []
        self.read_surrounding_calls: list[tuple[JournalEventRef, int, int]] = []
        self.read_ranges_calls: list[tuple[HistoryEventRange, ...]] = []

    def read_events(
        self, references: tuple[JournalEventRef, ...]
    ) -> HistoryEventRefsRead:
        self.read_events_calls.append(references)
        return self.read_events_result

    def read_surrounding(
        self, reference: JournalEventRef, *, before: int, after: int
    ) -> HistoryEventRangeRead:
        self.read_surrounding_calls.append((reference, before, after))
        return self.read_surrounding_result

    def read_ranges(self, ranges: tuple[HistoryEventRange, ...]) -> HistoryBatchRead:
        self.read_ranges_calls.append(ranges)
        return self.read_ranges_result


def _provider(
    *,
    retrieval_result: HistoryRetrievalResult | None = None,
    read_events_result: HistoryEventRefsRead | None = None,
    read_surrounding_result: HistoryEventRangeRead | None = None,
    read_ranges_result: HistoryBatchRead | None = None,
    solo_session_state: SoloSessionState | None = None,
    current_session_id: str | None = None,
    session_project_scope: SessionProjectScope | None = None,
) -> tuple[FakeRepository, FakeRetrievalService, HistoryToolProvider]:
    repository = FakeRepository(
        read_events_result=read_events_result
        or HistoryEventRefsRead(HistoryEventRefsReadStatus.ACCEPTED),
        read_surrounding_result=read_surrounding_result
        or HistoryEventRangeRead(HistoryEventRangeStatus.FOUND),
        read_ranges_result=read_ranges_result
        or HistoryBatchRead(HistoryBatchReadStatus.ACCEPTED),
    )
    retrieval = FakeRetrievalService(
        retrieval_result or HistoryRetrievalResult(HistoryRetrievalStatus.ACCEPTED)
    )
    provider = HistoryToolProvider(
        repository=repository,  # type: ignore[arg-type]
        retrieval_service=retrieval,  # type: ignore[arg-type]
        solo_session_state=solo_session_state,
        current_session_id=lambda: current_session_id,
        session_project_scope=session_project_scope,
    )
    return repository, retrieval, provider


def test_history_provider_registers_reserved_local_tools() -> None:
    _, _, provider = _provider()
    registry = ToolRegistry()

    provider.register_tools(registry)

    tools = {tool.name: tool for tool in registry.all()}
    assert set(tools) == {
        SEARCH_HISTORY_TOOL_NAME,
        READ_HISTORY_TOOL_NAME,
        READ_HISTORY_RANGES_TOOL_NAME,
    }
    assert all(tool.provider == HISTORY_TOOL_PROVIDER_NAME for tool in tools.values())
    assert all(tool.provider_kind == "builtin" for tool in tools.values())
    assert all(tool.data_boundary is DataBoundary.LOCAL for tool in tools.values())


async def test_search_history_rejects_token_budget_before_retrieval() -> None:
    _, retrieval, provider = _provider()

    result = await provider.call_tool(
        SEARCH_HISTORY_TOOL_NAME,
        {"query": "project relay", "limit": 2, "max_tokens": 600},
    )

    assert result.is_error is True
    assert "max_tokens is too small" in str(result.content)
    assert retrieval.calls == []


async def test_search_history_returns_grounded_provenance_and_filters() -> None:
    candidate = _event_candidate(
        text="A" * 260,
        role="assistant",
        source_mode=HistoryRetrievalSourceMode.BOTH,
        semantic_score=0.91,
        lexical_score=-0.2,
        lexical_rank=1,
    )
    _, retrieval, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED,
            candidates=(candidate,),
            lexical_count=1,
            semantic_count=1,
            returned_count=1,
        )
    )

    result = await provider.call_tool(
        SEARCH_HISTORY_TOOL_NAME,
        {
            "query": "relay status",
            "limit": 1,
            "session_ids": ["20260801-100000-ab12"],
            "roles": ["assistant"],
            "sources": ["text"],
            "date_from": "2026-08-01",
        },
    )

    assert result.is_error is False
    assert len(retrieval.calls) == 1
    assert retrieval.calls[0] == HistoryRetrievalQuery(
        query="relay status",
        limit=1,
        session_ids=("20260801-100000-ab12",),
        date_from="2026-08-01",
        roles=("assistant",),
        sources=("text",),
    )
    assert result.structured_content["truncated_count"] == 1
    [item] = result.structured_content["results"]
    assert item["kind"] == "event"
    assert item["reference"] == {
        "session_id": "20260801-100000-ab12",
        "event_position": 3,
    }
    assert item["source_mode"] == "both"
    assert item["truncated"] is True
    assert str(item["text"]).endswith("...")


async def test_search_history_reports_solo_restricted_false_by_default() -> None:
    _, _, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED, returned_count=0
        )
    )

    result = await provider.call_tool(SEARCH_HISTORY_TOOL_NAME, {"query": "relay"})

    assert result.structured_content["solo_restricted"] is False


async def test_search_history_forces_session_ids_to_current_session_while_solo() -> (
    None
):
    bus = EventBus()
    solo = SoloSessionState(bus, enabled=True)
    _, retrieval, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED, returned_count=0
        ),
        solo_session_state=solo,
        current_session_id="20260801-100000-ab12",
    )

    result = await provider.call_tool(
        SEARCH_HISTORY_TOOL_NAME,
        {"query": "relay", "session_ids": ["20260731-090000-zz99"]},
    )

    assert result.is_error is False
    [query] = retrieval.calls
    assert query.session_ids == ("20260801-100000-ab12",)
    assert result.structured_content["solo_restricted"] is True


async def test_search_history_rejects_while_solo_active_with_no_current_session() -> (
    None
):
    bus = EventBus()
    solo = SoloSessionState(bus, enabled=True)
    _, retrieval, provider = _provider(solo_session_state=solo, current_session_id=None)

    result = await provider.call_tool(SEARCH_HISTORY_TOOL_NAME, {"query": "relay"})

    assert result.is_error is True
    assert retrieval.calls == []


async def test_search_history_is_unrestricted_when_solo_is_off() -> None:
    bus = EventBus()
    solo = SoloSessionState(bus, enabled=False)
    _, retrieval, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED, returned_count=0
        ),
        solo_session_state=solo,
        current_session_id="20260801-100000-ab12",
    )

    result = await provider.call_tool(SEARCH_HISTORY_TOOL_NAME, {"query": "relay"})

    [query] = retrieval.calls
    assert query.session_ids == ()
    assert result.structured_content["solo_restricted"] is False


async def test_read_history_rejects_reference_outside_current_session_while_solo() -> (
    None
):
    bus = EventBus()
    solo = SoloSessionState(bus, enabled=True)
    repository, _, provider = _provider(
        solo_session_state=solo, current_session_id="20260801-100000-ab12"
    )

    result = await provider.call_tool(
        READ_HISTORY_TOOL_NAME,
        {"references": [{"session_id": "20260731-090000-zz99", "event_position": 0}]},
    )

    assert result.is_error is True
    assert "Solo mode" in str(result.content)
    assert "20260731-090000-zz99" in str(result.content)
    assert repository.read_events_calls == []


async def test_read_history_allows_reference_inside_current_session_while_solo() -> (
    None
):
    bus = EventBus()
    solo = SoloSessionState(bus, enabled=True)
    repository, _, provider = _provider(
        solo_session_state=solo, current_session_id="20260801-100000-ab12"
    )

    result = await provider.call_tool(
        READ_HISTORY_TOOL_NAME,
        {"references": [{"session_id": "20260801-100000-ab12", "event_position": 0}]},
    )

    assert result.is_error is False
    assert repository.read_events_calls == [
        (JournalEventRef("20260801-100000-ab12", 0),)
    ]


async def test_read_history_anchor_outside_current_session_rejected_while_solo() -> (
    None
):
    bus = EventBus()
    solo = SoloSessionState(bus, enabled=True)
    repository, _, provider = _provider(
        solo_session_state=solo, current_session_id="20260801-100000-ab12"
    )

    result = await provider.call_tool(
        READ_HISTORY_TOOL_NAME,
        {"anchor": {"session_id": "20260731-090000-zz99", "event_position": 0}},
    )

    assert result.is_error is True
    assert repository.read_surrounding_calls == []


async def test_read_history_ranges_rejects_range_outside_session_while_solo() -> None:
    bus = EventBus()
    solo = SoloSessionState(bus, enabled=True)
    repository, _, provider = _provider(
        solo_session_state=solo, current_session_id="20260801-100000-ab12"
    )

    result = await provider.call_tool(
        READ_HISTORY_RANGES_TOOL_NAME,
        {
            "ranges": [
                {
                    "start": {
                        "session_id": "20260731-090000-zz99",
                        "event_position": 0,
                    },
                    "end": {
                        "session_id": "20260731-090000-zz99",
                        "event_position": 1,
                    },
                }
            ]
        },
    )

    assert result.is_error is True
    assert repository.read_ranges_calls == []


async def test_search_history_frames_annotation_as_typed_derived_candidate() -> None:
    candidate = _annotation_candidate(semantic_score=0.88)
    _, _, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED,
            candidates=(candidate,),
            annotation_semantic_count=1,
            returned_count=1,
        )
    )

    result = await provider.call_tool(
        SEARCH_HISTORY_TOOL_NAME,
        {"query": "краткие ответы", "limit": 1},
    )

    assert result.is_error is False
    [item] = result.structured_content["results"]
    assert item["kind"] == "annotation"
    assert item["annotation_id"] == "ann-1"
    # The session/range target shape lives solely in provenance.target.
    assert item["provenance"]["target"]["annotation"] == {
        "session_id": "20260801-100000-ab12",
        "start_position": 2,
        "end_position": 5,
    }
    assert item["source"] == "generated"
    assert "reference" not in item
    assert "text_is_transcript" not in item
    assert item["source_mode"] == "semantic"


async def test_read_history_reports_missing_reference_as_a_tool_error() -> None:
    first = JournalEventRef("20260801-100000-ab12", 0)
    missing = JournalEventRef("20260801-100000-ab12", 9)
    repository, _, provider = _provider(
        read_events_result=HistoryEventRefsRead(
            HistoryEventRefsReadStatus.ACCEPTED,
            events=(
                _event(first.session_id, first.event_position, text="First event"),
            ),
            missing_references=(missing,),
        )
    )

    result = await provider.call_tool(
        READ_HISTORY_TOOL_NAME,
        {
            "references": [
                {
                    "session_id": first.session_id,
                    "event_position": first.event_position,
                },
                {
                    "session_id": missing.session_id,
                    "event_position": missing.event_position,
                },
            ]
        },
    )

    assert result.is_error is True
    assert repository.read_events_calls == [(first, missing)]
    assert result.structured_content["missing_references"] == [
        {"session_id": "20260801-100000-ab12", "event_position": 9}
    ]
    assert result.structured_content["returned_count"] == 1


async def test_read_history_surrounding_rejects_over_limit_before_repository_work() -> (
    None
):
    repository, _, provider = _provider()

    result = await provider.call_tool(
        READ_HISTORY_TOOL_NAME,
        {
            "anchor": {"session_id": "20260801-100000-ab12", "event_position": 3},
            "before": 3,
            "after": 3,
        },
    )

    assert result.is_error is True
    assert "at most 6 total events" in str(result.content)
    assert repository.read_surrounding_calls == []


async def test_read_history_ranges_surfaces_per_range_failures() -> None:
    good_range = HistoryEventRange(
        JournalEventRef("20260801-100000-ab12", 0),
        JournalEventRef("20260801-100000-ab12", 1),
    )
    bad_range = HistoryEventRange(
        JournalEventRef("20260801-100000-ab12", 2),
        JournalEventRef("20260801-100000-ab12", 9),
    )
    repository, _, provider = _provider(
        read_ranges_result=HistoryBatchRead(
            HistoryBatchReadStatus.ACCEPTED,
            ranges=(
                HistoryEventRangeRead(
                    HistoryEventRangeStatus.FOUND,
                    requested_range=good_range,
                    events=(
                        _event("20260801-100000-ab12", 0, text="Zero"),
                        _event("20260801-100000-ab12", 1, text="One"),
                    ),
                    requested_count=2,
                ),
                HistoryEventRangeRead(
                    HistoryEventRangeStatus.UNKNOWN_END_REFERENCE,
                    requested_range=bad_range,
                    missing_reference=JournalEventRef("20260801-100000-ab12", 9),
                    requested_count=8,
                ),
            ),
            total_events=2,
            requested_events=4,
        )
    )

    result = await provider.call_tool(
        READ_HISTORY_RANGES_TOOL_NAME,
        {
            "ranges": [
                {
                    "start": {
                        "session_id": "20260801-100000-ab12",
                        "event_position": 0,
                    },
                    "end": {"session_id": "20260801-100000-ab12", "event_position": 1},
                },
                {
                    "start": {
                        "session_id": "20260801-100000-ab12",
                        "event_position": 2,
                    },
                    "end": {"session_id": "20260801-100000-ab12", "event_position": 5},
                },
            ]
        },
    )

    assert result.is_error is True
    assert repository.read_ranges_calls == [
        (
            good_range,
            HistoryEventRange(
                JournalEventRef("20260801-100000-ab12", 2),
                JournalEventRef("20260801-100000-ab12", 5),
            ),
        )
    ]
    assert [entry["status"] for entry in result.structured_content["ranges"]] == [
        "found",
        "unknown_end_reference",
    ]


async def test_history_tools_dispatch_while_mcp_is_off() -> None:
    repository, retrieval, provider = _provider(
        retrieval_result=HistoryRetrievalResult(
            HistoryRetrievalStatus.ACCEPTED,
            candidates=(
                _event_candidate(
                    text="Relay status stored.",
                    role="assistant",
                    lexical_score=-0.1,
                    lexical_rank=1,
                ),
            ),
            lexical_count=1,
            semantic_count=0,
            returned_count=1,
        )
    )
    registry = ToolRegistry()
    provider.register_tools(registry)
    host = McpHost(
        EventBus(),
        McpSettings(),
        registry=registry,
        builtin_clients={HISTORY_TOOL_PROVIDER_NAME: provider},
    )

    result = await host.dispatcher.dispatch(
        SEARCH_HISTORY_TOOL_NAME, {"query": "relay status", "limit": 1}
    )

    assert host.status is McpModuleStatus.OFF
    assert result.ok is True
    assert repository.read_events_calls == []
    assert len(retrieval.calls) == 1


def _proxy_answer_candidate() -> HistoryRetrievalCandidate:
    reference = JournalEventRef("20260801-100000-ab12", 4)
    return HistoryRetrievalCandidate(
        reference=reference,
        text="The external model's restored answer.",
        timestamp="2026-08-01T10:00:00Z",
        role="assistant",
        source="proxy_answer",
        source_mode=HistoryRetrievalSourceMode.LEXICAL,
        combined_rank=1,
        provenance=ProvenanceDescriptor(
            source_kind=ProvenanceSourceKind.PROXY_ANSWER,
            eligibility=ProvenanceSourceKind.PROXY_ANSWER.eligibility,
            target=ProvenanceTarget(event_ref=reference),
            is_canonical=True,
        ),
        lexical_score=-0.2,
        lexical_rank=1,
    )


async def test_search_history_labels_a_proxy_answer_with_its_own_kind() -> None:
    [item] = await _search_items(_proxy_answer_candidate())

    assert item["provenance"]["source_kind"] == "proxy_answer"
    assert item["source"] == "proxy_answer"
    assert "caller_name" not in item


async def test_read_history_labels_a_proxy_answer_and_a_proxy_request() -> None:
    answer, heard = await _read_events(
        _event(
            "20260801-100000-ab12",
            4,
            text="The restored answer.",
            role="assistant",
            source="proxy_answer",
        ),
        _event(
            "20260801-100000-ab12",
            3,
            text="What I asked.",
            role="user",
            source="proxy_heard",
        ),
    )

    assert answer["source_kind"] == "proxy_answer"
    assert heard["source_kind"] == "proxy_request"
    assert "caller_name" not in answer


def test_the_history_tool_descriptions_name_the_proxy_kinds() -> None:
    from jarvis.tools.history import _EXTERNAL_ITEMS_NOTE

    assert "proxy_request" in _EXTERNAL_ITEMS_NOTE
    assert "proxy_answer" in _EXTERNAL_ITEMS_NOTE


async def test_read_history_labels_the_sent_record_and_a_notice_too():
    sent, notice = await _read_events(
        _event(
            "20260801-100000-ab12",
            5,
            text="user: hi",
            role="system",
            source="proxy_sent",
        ),
        _event(
            "20260801-100000-ab12", 6, text="", role="system", source="proxy_notice"
        ),
    )

    assert sent["source_kind"] == "proxy_request"
    assert notice["source_kind"] == "proxy_notice"


# --- project scope ---------------------------------------------------------

_PROJECT_P = "a" * 32
_PROJECT_Q = "b" * 32
_SESSION_P = "20260801-100000-aa01"
_SESSION_P2 = "20260801-110000-aa02"
_SESSION_Q = "20260801-120000-bb01"
_SESSION_FREE = "20260801-130000-cc01"
_PROJECT_P_VIEW = (_SESSION_P, _SESSION_P2, _SESSION_FREE)


def _scope(tmp_path: Path) -> SessionProjectScope:
    repository = SessionProjectRepository(tmp_path)
    repository.record_label(_SESSION_P, _PROJECT_P)
    repository.record_label(_SESSION_P2, _PROJECT_P)
    repository.record_label(_SESSION_Q, _PROJECT_Q)
    repository.note_session(_SESSION_FREE)
    return SessionProjectScope(repository)


async def _scoped_search(
    tmp_path: Path,
    current_session_id: str | None,
    arguments: dict | None = None,
    *,
    solo: bool = False,
):
    _, retrieval, provider = _provider(
        solo_session_state=SoloSessionState(EventBus(), enabled=solo),
        current_session_id=current_session_id,
        session_project_scope=_scope(tmp_path),
    )
    result = await provider.call_tool(
        SEARCH_HISTORY_TOOL_NAME, {"query": "relay", **(arguments or {})}
    )
    return result, retrieval


async def test_search_history_from_a_project_session_covers_the_project_and_unlabelled(
    tmp_path,
):
    result, retrieval = await _scoped_search(tmp_path, _SESSION_P)

    [query] = retrieval.calls
    assert query.session_ids == _PROJECT_P_VIEW
    assert result.structured_content["project_restricted"] is True
    assert result.structured_content["project_widened"] is False
    assert "current project" in result.content


async def test_search_history_from_an_unlabelled_session_is_not_limited(tmp_path):
    result, retrieval = await _scoped_search(tmp_path, _SESSION_FREE)

    [query] = retrieval.calls
    assert query.session_ids == ()
    assert result.structured_content["project_restricted"] is False
    assert result.structured_content["project_widened"] is False
    assert "project" not in result.content


async def test_search_history_with_no_current_session_is_not_limited(tmp_path):
    result, retrieval = await _scoped_search(tmp_path, None)

    [query] = retrieval.calls
    assert query.session_ids == ()
    assert result.structured_content["project_restricted"] is False


async def test_search_history_all_projects_searches_the_whole_journal_and_says_so(
    tmp_path,
):
    result, retrieval = await _scoped_search(
        tmp_path, _SESSION_P, {"all_projects": True}
    )

    [query] = retrieval.calls
    assert query.session_ids == ()
    assert result.structured_content["project_widened"] is True
    assert result.structured_content["project_restricted"] is False
    assert "whole journal" in result.content


async def test_search_history_all_projects_from_an_unlabelled_session_widens_nothing(
    tmp_path,
):
    result, retrieval = await _scoped_search(
        tmp_path, _SESSION_FREE, {"all_projects": True}
    )

    [query] = retrieval.calls
    assert query.session_ids == ()
    assert result.structured_content["project_widened"] is False


async def test_search_history_keeps_only_named_sessions_inside_the_project(tmp_path):
    result, retrieval = await _scoped_search(
        tmp_path, _SESSION_P, {"session_ids": [_SESSION_P2, _SESSION_Q]}
    )

    [query] = retrieval.calls
    assert query.session_ids == (_SESSION_P2,)
    assert result.structured_content["project_restricted"] is True


async def test_search_history_naming_only_sessions_outside_the_project_finds_nothing(
    tmp_path,
):
    result, retrieval = await _scoped_search(
        tmp_path, _SESSION_P, {"session_ids": [_SESSION_Q]}
    )

    assert retrieval.calls == []
    assert result.is_error is False
    assert result.structured_content["returned_count"] == 0
    assert result.structured_content["project_restricted"] is True


async def test_search_history_names_a_session_outside_the_project_when_widened(
    tmp_path,
):
    _result, retrieval = await _scoped_search(
        tmp_path, _SESSION_P, {"session_ids": [_SESSION_Q], "all_projects": True}
    )

    [query] = retrieval.calls
    assert query.session_ids == (_SESSION_Q,)


async def test_search_history_solo_stays_narrower_than_the_project(tmp_path):
    result, retrieval = await _scoped_search(tmp_path, _SESSION_P, solo=True)

    [query] = retrieval.calls
    assert query.session_ids == (_SESSION_P,)
    assert result.structured_content["solo_restricted"] is True
    assert result.structured_content["project_restricted"] is False


async def test_search_history_all_projects_does_not_lift_solo(tmp_path):
    result, retrieval = await _scoped_search(
        tmp_path, _SESSION_P, {"all_projects": True}, solo=True
    )

    [query] = retrieval.calls
    assert query.session_ids == (_SESSION_P,)
    assert result.structured_content["project_widened"] is False


async def test_search_history_rejects_a_non_boolean_all_projects(tmp_path):
    result, retrieval = await _scoped_search(
        tmp_path, _SESSION_P, {"all_projects": "yes"}
    )

    assert result.is_error is True
    assert retrieval.calls == []


def test_search_history_documents_the_all_projects_argument() -> None:
    _, _, provider = _provider()
    registry = ToolRegistry()
    provider.register_tools(registry)

    search = next(
        tool for tool in registry.all() if tool.name == SEARCH_HISTORY_TOOL_NAME
    )

    assert search.schema["properties"]["all_projects"] == {
        "type": "boolean",
        "default": False,
    }
    assert "all_projects" in search.description
