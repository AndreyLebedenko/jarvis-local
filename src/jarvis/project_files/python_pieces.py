"""Python source cut by its definitions, using the standard library `ast`."""

import ast
import warnings
from collections.abc import Sequence

from jarvis.project_files.piece import Piece

_Definition = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
_DEFINITION_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def python_pieces(text: str, line_count: int) -> list[Piece] | None:
    """Pieces that never overlap and cover lines 1..line_count: every function
    and method by its qualified name (a decorator belongs to its definition),
    the lines of a class outside its methods by the class name, the rest
    unnamed. None when the text does not parse."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # the file's own style is not ours
            tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    painter = _Painter(line_count)
    painter.visit_children(tree, prefix="")
    return painter.pieces()


class _Painter:
    """Gives every line to the innermost definition that contains it."""

    def __init__(self, line_count: int) -> None:
        self._owner_of_line: list[int] = [0] * (line_count + 1)
        self._names: list[str | None] = [None]

    def visit_children(self, node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, _DEFINITION_TYPES):
                self._paint(child, prefix)
            else:
                self.visit_children(child, prefix)

    def _paint(self, definition: _Definition, prefix: str) -> None:
        qualified_name = f"{prefix}{definition.name}"
        owner = len(self._names)
        self._names.append(qualified_name)
        first = min(
            [definition.lineno, *(item.lineno for item in definition.decorator_list)]
        )
        last = definition.end_lineno or definition.lineno
        for line in range(first, min(last, len(self._owner_of_line) - 1) + 1):
            self._owner_of_line[line] = owner
        self.visit_children(definition, prefix=f"{qualified_name}.")

    def pieces(self) -> list[Piece]:
        return _runs(self._owner_of_line, self._names)


def _runs(owner_of_line: Sequence[int], names: Sequence[str | None]) -> list[Piece]:
    pieces: list[Piece] = []
    start = 1
    for line in range(2, len(owner_of_line) + 1):
        at_end = line == len(owner_of_line)
        if at_end or owner_of_line[line] != owner_of_line[start]:
            pieces.append(Piece(start, line - 1, names[owner_of_line[start]]))
            start = line
    return pieces
