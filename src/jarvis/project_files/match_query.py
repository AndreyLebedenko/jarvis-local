"""The FTS5 query for a search text. The text is never passed to FTS5 as
syntax: it is cut into words, every word becomes quoted terms, and only the
operators written here join them."""

from typing import Protocol

from jarvis.project_files.identifiers import has_inner_parts, split_identifier, words_of


class WordForms(Protocol):
    def forms(self, token: str) -> tuple[str, ...]: ...


def build_match_query(text: str, morphology: WordForms) -> str | None:
    """Words are joined by AND. A word with a case change inside
    (`veryLongTest`) is its whole self or all of its parts; any other word is
    any of its morphological forms. Every term is a prefix. None when the text
    has no word."""
    groups = [_group_of(word, morphology) for word in words_of(text)]
    return " AND ".join(groups) if groups else None


def _group_of(word: str, morphology: WordForms) -> str:
    if has_inner_parts(word):
        whole = _term(word.casefold())
        parts = " AND ".join(_term(part) for part in split_identifier(word))
        return f"({whole} OR ({parts}))"
    forms = morphology.forms(word)
    return "(" + " OR ".join(_term(form) for form in forms) + ")"


def _term(token: str) -> str:
    return '"' + token.replace('"', '""') + '"*'
