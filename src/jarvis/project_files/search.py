"""Search over the files a project's grant covers."""

import logging
import re
import sqlite3
import threading
from dataclasses import dataclass

from jarvis.core.config import ProjectFilesSettings
from jarvis.project import EffectiveGrant, may_read
from jarvis.project_files.index_store import (
    IndexShape,
    IndexStore,
    MatchedPiece,
    discard_index,
    open_index,
)
from jarvis.project_files.labels import piece_label
from jarvis.project_files.match_query import WordForms, build_match_query
from jarvis.project_files.ranking import ranking_of
from jarvis.project_files.refresh import RefreshReport, refresh_index

logger = logging.getLogger(__name__)

DEFAULT_SEARCH_LIMIT = 10
MAX_SEARCH_LIMIT = 20
_SNIPPET_CHARS = 240


class QueryHasNoWords(ValueError):
    """The query has no letter or digit, so there is nothing to look for."""


@dataclass(frozen=True)
class SearchHit:
    path: str
    start_line: int
    end_line: int
    label: str
    revision: str
    snippet: str


@dataclass(frozen=True)
class SearchOutcome:
    hits: tuple[SearchHit, ...]
    refresh: RefreshReport


class ProjectFileSearch:
    def __init__(self, settings: ProjectFilesSettings, morphology: WordForms) -> None:
        self._shape = IndexShape(settings.max_piece_lines, settings.max_file_bytes)
        self._morphology = morphology
        self._one_search_at_a_time = threading.Lock()

    def search(
        self, grant: EffectiveGrant, query: str, limit: int = DEFAULT_SEARCH_LIMIT
    ) -> SearchOutcome:
        """Refreshes the index, then returns at most `limit` hits in tier,
        score, path, line order. Only pieces of files that are current in this
        refresh count, and a hit is kept only if the grant lets the file be
        read now, so a refused hit never uses up the limit."""
        match_query = build_match_query(query, self._morphology)
        if match_query is None:
            raise QueryHasNoWords(query)
        with self._one_search_at_a_time:
            try:
                outcome = self._search_once(grant, query, match_query, limit)
            except sqlite3.Error:
                logger.warning("The project file index failed; rebuilding it once")
                discard_index(grant.root)
                outcome = self._search_once(grant, query, match_query, limit)
        _log_search(query, outcome)
        return outcome

    def _search_once(
        self, grant: EffectiveGrant, query: str, match_query: str, limit: int
    ) -> SearchOutcome:
        with open_index(grant.root, self._shape) as store:
            refresh = refresh_index(store, grant, self._shape)
            candidates = [
                piece
                for piece in store.match(match_query)
                if refresh.current.get(piece.path) == piece.revision
            ]
            candidates.sort(key=ranking_of(query))
            hits = _permitted_hits(grant, candidates, limit, store, match_query)
        return SearchOutcome(tuple(hits), refresh)


def _permitted_hits(
    grant: EffectiveGrant,
    candidates: list[MatchedPiece],
    limit: int,
    store: IndexStore,
    match_query: str,
) -> list[SearchHit]:
    verdicts: dict[str, bool] = {}
    hits: list[SearchHit] = []
    for piece in candidates:
        if piece.path not in verdicts:
            verdicts[piece.path] = bool(may_read(grant, piece.path))
        if not verdicts[piece.path]:
            continue
        hits.append(_hit_of(piece, store.snippet(piece.piece_id, match_query)))
        if len(hits) == limit:
            break
    return hits


def _hit_of(piece: MatchedPiece, raw_snippet: str) -> SearchHit:
    snippet = re.sub(r"\s+", " ", raw_snippet).strip()
    return SearchHit(
        path=piece.path,
        start_line=piece.start_line,
        end_line=piece.end_line,
        label=piece_label(piece.name, piece.start_line),
        revision=piece.revision,
        snippet=snippet[:_SNIPPET_CHARS],
    )


def _log_search(query: str, outcome: SearchOutcome) -> None:
    refresh = outcome.refresh
    logger.info(
        "Project file search: query_chars=%d hits=%d checked=%d indexed=%d "
        "removed=%d skipped=%d unreadable=%d changing=%d walk_ms=%d index_ms=%d",
        len(query),
        len(outcome.hits),
        refresh.checked,
        refresh.indexed,
        refresh.removed,
        refresh.skipped,
        refresh.unreadable,
        refresh.changing,
        refresh.walk_ms,
        refresh.index_ms,
    )
