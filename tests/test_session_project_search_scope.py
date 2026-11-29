"""The project scope on every retrieval leg, over real SQLite projections.

A deterministic embedder stands in for the model: every text gets the same
vector, so the semantic legs match every passage and only the session filter
decides what is returned.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from jarvis.core.config import HistorySemanticSettings
from jarvis.journal import (
    AnnotationOverlayRepository,
    AnnotationSearchIndex,
    AnnotationSearchRequest,
    AnnotationSemanticIndex,
    AnnotationSource,
    AnnotationTarget,
    HistoryCorpusRepository,
    HistoryRetrievalQuery,
    HistoryRetrievalResult,
    HistoryRetrievalService,
    HistorySearchRequest,
    JournalEvent,
    JournalEventRef,
    JournalStore,
    Pymorphy3Normalizer,
    SemanticPassageIndex,
    SessionProjectRepository,
    SessionProjectScope,
)
from jarvis.journal.annotation_semantic import AnnotationSemanticQuery
from jarvis.journal.semantic import SemanticCandidateQuery
from jarvis.project.manifest import new_project_id

PROJECT_P = new_project_id()
PROJECT_Q = new_project_id()
SESSION_P = "20260801-100000-aa01"
SESSION_Q = "20260801-120000-bb01"
SESSION_FREE = "20260801-130000-cc01"
EVERY_SESSION = {SESSION_P, SESSION_Q, SESSION_FREE}
PROJECT_P_VIEW = {SESSION_P, SESSION_FREE}

QUERY = "pump relay"


class _SameVectorEmbedder:
    def embed(self, texts):
        return [(1.0, 0.0) for _ in texts]


class _AllKnownReferences:
    def event_exists(self, reference: JournalEventRef) -> bool:
        del reference
        return True


def _settings() -> HistorySemanticSettings:
    return HistorySemanticSettings(
        model="fixture",
        query_prefix="",
        passage_prefix="",
        separation=0.0,
        top_ratio=0.0,
        dimension=2,
    )


@dataclass
class _Journal:
    corpus: HistoryCorpusRepository
    semantic: SemanticPassageIndex
    annotation_lexical: AnnotationSearchIndex
    annotation_semantic: AnnotationSemanticIndex
    retrieval: HistoryRetrievalService
    scope: SessionProjectScope


def _journal(tmp_path: Path) -> _Journal:
    store = JournalStore(tmp_path / "journal")
    derived = tmp_path / "derived"
    annotations = AnnotationOverlayRepository(derived, _AllKnownReferences())
    for session_id in sorted(EVERY_SESSION):
        store.append(
            JournalEvent(
                session_id=session_id,
                timestamp="2026-08-01T10:00:00+01:00",
                source="text",
                role="user",
                text="the pump relay clicked",
                media=[],
                transcript=None,
            )
        )
        added = annotations.add_annotation(
            AnnotationTarget(session_id),
            "summary of the pump relay problem",
            "jarvis",
            AnnotationSource.GENERATED,
        )
        assert added.accepted
    store.label_session_project(SESSION_P, PROJECT_P)
    store.label_session_project(SESSION_Q, PROJECT_Q)

    corpus = HistoryCorpusRepository(store, derived)
    corpus.rebuild()
    semantic = SemanticPassageIndex(corpus, derived, _settings(), _SameVectorEmbedder())
    semantic.rebuild()
    annotation_lexical = AnnotationSearchIndex(annotations, derived)
    annotation_lexical.rebuild()
    annotation_semantic = AnnotationSemanticIndex(
        annotations, derived, _settings(), _SameVectorEmbedder()
    )
    annotation_semantic.rebuild()
    labels = SessionProjectRepository(store.root)
    labels.rebuild()
    retrieval = HistoryRetrievalService(
        corpus,
        semantic,
        _settings(),
        Pymorphy3Normalizer(),
        annotation_lexical=annotation_lexical,
        annotation_semantic=annotation_semantic,
        annotation_repository=annotations,
    )
    return _Journal(
        corpus,
        semantic,
        annotation_lexical,
        annotation_semantic,
        retrieval,
        SessionProjectScope(labels),
    )


def _sessions_of(result: HistoryRetrievalResult) -> list[str]:
    return sorted(
        candidate.reference.session_id
        if candidate.reference is not None
        else candidate.annotation.session_id
        for candidate in result.candidates
    )


def _retrieve_from(journal: _Journal, current_session_id: str | None):
    return journal.retrieval.retrieve(
        HistoryRetrievalQuery(
            QUERY,
            limit=20,
            session_ids=journal.scope.session_ids_for(current_session_id),
        )
    )


def test_without_a_scope_all_four_legs_reach_every_session(tmp_path):
    journal = _journal(tmp_path)

    result = journal.retrieval.retrieve(HistoryRetrievalQuery(QUERY, limit=20))

    assert (
        result.lexical_count,
        result.semantic_count,
        result.annotation_lexical_count,
        result.annotation_semantic_count,
    ) == (3, 3, 3, 3)
    assert set(_sessions_of(result)) == EVERY_SESSION


def test_from_a_labelled_session_every_leg_sees_only_its_project_and_unlabelled(
    tmp_path,
):
    journal = _journal(tmp_path)

    result = _retrieve_from(journal, SESSION_P)

    assert (
        result.lexical_count,
        result.semantic_count,
        result.annotation_lexical_count,
        result.annotation_semantic_count,
    ) == (2, 2, 2, 2)
    assert set(_sessions_of(result)) == PROJECT_P_VIEW


def test_from_an_unlabelled_session_the_result_is_identical_to_no_scope(tmp_path):
    journal = _journal(tmp_path)

    scoped = _retrieve_from(journal, SESSION_FREE)
    unscoped = journal.retrieval.retrieve(HistoryRetrievalQuery(QUERY, limit=20))

    assert scoped.candidates == unscoped.candidates
    assert scoped.lexical_count == unscoped.lexical_count


def test_with_no_current_session_the_result_is_identical_to_no_scope(tmp_path):
    journal = _journal(tmp_path)

    scoped = _retrieve_from(journal, None)
    unscoped = journal.retrieval.retrieve(HistoryRetrievalQuery(QUERY, limit=20))

    assert scoped.candidates == unscoped.candidates


# --- a scope that names more sessions than SQLite can bind -----------------

_MORE_THAN_SQLITE_BINDS = 40_000


def _crowded_scope() -> tuple[str, ...]:
    crowd = tuple(
        f"20200101-000000-{index:06x}" for index in range(_MORE_THAN_SQLITE_BINDS)
    )
    return (*crowd, SESSION_P)


def test_event_lexical_leg_filters_by_a_scope_larger_than_the_sqlite_bind_limit(
    tmp_path,
):
    journal = _journal(tmp_path)

    result = journal.corpus.search(
        HistorySearchRequest(
            query=QUERY,
            term_groups=(("pump",), ("relay",)),
            session_ids=_crowded_scope(),
        )
    )

    assert [hit.reference.session_id for hit in result.hits] == [SESSION_P]


def test_annotation_lexical_leg_filters_by_a_scope_larger_than_the_sqlite_bind_limit(
    tmp_path,
):
    journal = _journal(tmp_path)

    result = journal.annotation_lexical.search(
        AnnotationSearchRequest(
            query=QUERY,
            term_groups=(("pump",), ("relay",)),
            session_ids=_crowded_scope(),
        )
    )

    assert [hit.session_id for hit in result.hits] == [SESSION_P]


def test_semantic_legs_filter_by_a_scope_larger_than_the_sqlite_bind_limit(tmp_path):
    journal = _journal(tmp_path)

    events = journal.semantic.query(
        SemanticCandidateQuery(QUERY, session_ids=_crowded_scope())
    )
    notes = journal.annotation_semantic.query(
        AnnotationSemanticQuery(QUERY, session_ids=_crowded_scope())
    )

    assert [c.reference.session_id for c in events.candidates] == [SESSION_P]
    assert [c.session_id for c in notes.candidates] == [SESSION_P]
