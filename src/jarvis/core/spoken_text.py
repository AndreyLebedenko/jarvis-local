from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class SpokenPiece:
    """A stretch of text to be spoken. `replaced` marks a stretch a
    pronunciation rule wrote in place of the answer's own words: it is voiced
    by the route of the script it is written in, whatever the script of the
    words it stands for."""

    text: str
    replaced: bool = False


def spoken_text(pieces: Iterable[SpokenPiece]) -> str:
    return "".join(piece.text for piece in pieces)
