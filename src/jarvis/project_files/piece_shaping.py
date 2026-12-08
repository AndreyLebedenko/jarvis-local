"""Shaping rules every kind of file shares: no piece is longer than the
configured limit, and a piece of blank lines only is not kept."""

from collections.abc import Sequence

from jarvis.project_files.piece import Piece


def line_runs(line_count: int, max_piece_lines: int) -> list[Piece]:
    """Consecutive unnamed pieces of at most max_piece_lines lines."""
    return [
        Piece(start, min(start + max_piece_lines - 1, line_count))
        for start in range(1, line_count + 1, max_piece_lines)
    ]


def drop_blank_pieces(pieces: Sequence[Piece], lines: Sequence[str]) -> list[Piece]:
    """A piece whose lines are all blank is not stored: it would match a name
    or path and show nothing. Every non-blank line stays covered."""
    return [piece for piece in pieces if not _is_blank(piece, lines)]


def cut_long_pieces(pieces: Sequence[Piece], max_piece_lines: int) -> list[Piece]:
    """A piece longer than the limit becomes consecutive runs that keep its
    name."""
    result: list[Piece] = []
    for piece in pieces:
        for start in range(piece.start_line, piece.end_line + 1, max_piece_lines):
            end = min(start + max_piece_lines - 1, piece.end_line)
            result.append(Piece(start, end, piece.name))
    return result


def _is_blank(piece: Piece, lines: Sequence[str]) -> bool:
    return all(
        not line.strip() for line in lines[piece.start_line - 1 : piece.end_line]
    )
