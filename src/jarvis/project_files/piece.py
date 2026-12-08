from dataclasses import dataclass


@dataclass(frozen=True)
class Piece:
    """Lines start_line..end_line (1-based, both included) of one file, with
    the qualified name of the symbol or heading path they belong to, if any."""

    start_line: int
    end_line: int
    name: str | None = None

    @property
    def line_count(self) -> int:
        return self.end_line - self.start_line + 1
