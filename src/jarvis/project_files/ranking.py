"""The order of search hits: tier, then score, then path and first line."""

from collections.abc import Callable

from jarvis.project_files.identifiers import normalized
from jarvis.project_files.index_store import MatchedPiece
from jarvis.project_files.markdown_pieces import HEADING_PATH_SEPARATOR

PieceRank = tuple[int, float, str, int]


def ranking_of(query: str) -> Callable[[MatchedPiece], PieceRank]:
    """Sort key for the pieces matching query. Tier 1: the whole query equals
    the piece's path or qualified name. Tier 2: it equals the file name or the
    last part of the qualified name. Tier 3: everything else, by bm25 (a lower
    score is better). Equal scores keep a fixed order by path and line."""
    key = normalized(query.strip()).casefold()

    def rank(piece: MatchedPiece) -> PieceRank:
        return (_tier(key, piece), piece.score, piece.path, piece.start_line)

    return rank


def _tier(key: str, piece: MatchedPiece) -> int:
    name = normalized(piece.name or "").casefold()
    path = normalized(piece.path).casefold()
    if key in (path, name):
        return 1
    file_name = path.rpartition("/")[2]
    if key in (file_name, _last_part(name, path)):
        return 2
    return 3


def _last_part(name: str, path: str) -> str:
    separator = HEADING_PATH_SEPARATOR if path.endswith(".md") else "."
    return name.rpartition(separator)[2]
