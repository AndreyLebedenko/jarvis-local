"""The pieces one file is cut into: structural for Python and Markdown, runs
of lines for everything else."""

from jarvis.project_files.lines import split_lines
from jarvis.project_files.markdown_pieces import markdown_pieces
from jarvis.project_files.piece import Piece
from jarvis.project_files.piece_shaping import (
    cut_long_pieces,
    drop_blank_pieces,
    line_runs,
)
from jarvis.project_files.python_pieces import python_pieces


def file_pieces(
    relative_path: str, text: str, max_piece_lines: int
) -> list[tuple[Piece, str]]:
    """Each piece with its text. Pieces never overlap, together cover every
    non-blank line, and none is longer than max_piece_lines (line numbers are
    1-based). Pieces are cut first; a piece of blank lines only is then dropped."""
    lines = split_lines(text)
    pieces = _structural_pieces(relative_path, text, lines, max_piece_lines)
    return [
        (piece, "\n".join(lines[piece.start_line - 1 : piece.end_line]))
        for piece in drop_blank_pieces(cut_long_pieces(pieces, max_piece_lines), lines)
    ]


def _structural_pieces(
    relative_path: str, text: str, lines: list[str], max_piece_lines: int
) -> list[Piece]:
    if not lines:
        return []
    extension = relative_path.rpartition(".")[2].casefold()
    if extension == "py":
        pieces = python_pieces(text, len(lines))
        if pieces is not None:
            return pieces
    elif extension == "md":
        return markdown_pieces(lines)
    return line_runs(len(lines), max_piece_lines)
