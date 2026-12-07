import re
from collections.abc import Mapping

from jarvis.core.spoken_text import SpokenPiece, spoken_text


class PronunciationError(Exception):
    """A project's pronunciation file cannot be used; the message names the
    file, the term where one is at fault, and the problem."""


class PronunciationDictionary:
    """Project terms and how to say them. Matching ignores case (Unicode
    casefold) and replaces whole words only: a term is not preceded or
    followed by a letter, digit, or underscore."""

    def __init__(self, terms: Mapping[str, str]) -> None:
        self._spoken_by_folded_term: dict[str, str] = {}
        for term, spoken in terms.items():
            folded = term.casefold()
            if folded in self._spoken_by_folded_term:
                raise ValueError(f"term {term!r} repeats another term ignoring case")
            self._spoken_by_folded_term[folded] = spoken
        self._pattern = _whole_word_pattern(self._spoken_by_folded_term)

    def __len__(self) -> int:
        return len(self._spoken_by_folded_term)

    def apply(self, text: str) -> str:
        return spoken_text(self.pieces(text))

    def pieces(self, text: str) -> list[SpokenPiece]:
        """One pass over text: the longest term at each position wins and a
        replacement is never matched again. The pieces in order spell the
        whole result; those that are replacements are marked."""
        if self._pattern is None:
            return [SpokenPiece(text)]
        folded, origin = _fold_with_origin(text)
        pieces: list[SpokenPiece] = []
        cursor = 0
        for match in self._pattern.finditer(folded):
            pieces.append(SpokenPiece(text[cursor : origin[match.start()]]))
            pieces.append(SpokenPiece(self._spoken_by_folded_term[match.group()], True))
            cursor = origin[match.end() - 1] + 1
        pieces.append(SpokenPiece(text[cursor:]))
        return [piece for piece in pieces if piece.text]


def _whole_word_pattern(spoken_by_folded_term: Mapping[str, str]) -> re.Pattern | None:
    if not spoken_by_folded_term:
        return None
    longest_first = sorted(spoken_by_folded_term, key=lambda term: (-len(term), term))
    alternatives = "|".join(re.escape(term) for term in longest_first)
    return re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)")


def _fold_with_origin(text: str) -> tuple[str, list[int]]:
    """The casefolded text and, for each of its characters, the index of the
    character of text it came from (casefold can expand one into several)."""
    folded: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(text):
        expanded = char.casefold()
        folded.append(expanded)
        origin.extend([index] * len(expanded))
    return "".join(folded), origin
