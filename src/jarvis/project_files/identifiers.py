"""Words and identifier parts, one rule for indexing and for queries."""

import unicodedata
from itertools import groupby


def normalized(text: str) -> str:
    """NFC, so canonically equivalent spellings (a letter plus a combining
    mark, or the precomposed letter) index and match alike."""
    return unicodedata.normalize("NFC", text)


def words_of(text: str) -> list[str]:
    """The words an FTS5 unicode61 tokenizer cuts out of text: runs of letters,
    digits and combining marks (a decomposed `e` + accent is one word), so `_`,
    `.`, `/`, `-`, spaces and brackets all separate."""
    return [
        "".join(characters)
        for is_word, characters in groupby(normalized(text), _is_word_character)
        if is_word
    ]


def _is_word_character(character: str) -> bool:
    return character.isalnum() or unicodedata.category(character) in _EXTRA_CATEGORIES


_EXTRA_CATEGORIES = frozenset({"Mn", "Mc", "Me", "Co"})


def split_identifier(text: str) -> list[str]:
    """Lower-case parts of every word of text, cut again at case changes
    (`veryLongTest` -> very long test, `HTTPServer` -> http server) and
    between letters and digits (digits are parts of their own)."""
    return [part for word in words_of(text) for part in _parts_of_word(word)]


def has_inner_parts(word: str) -> bool:
    """True when a single word splits into several parts."""
    return len(_parts_of_word(word)) > 1


def _parts_of_word(word: str) -> list[str]:
    parts: list[str] = []
    start = 0
    for index in range(1, len(word)):
        if _starts_new_part(word, index):
            parts.append(word[start:index].casefold())
            start = index
    parts.append(word[start:].casefold())
    return parts


def _starts_new_part(word: str, index: int) -> bool:
    previous, current = word[index - 1], word[index]
    if previous.isdigit() != current.isdigit():
        return True
    if previous.islower() and current.isupper():
        return True
    follows_upper_run = previous.isupper() and current.isupper()
    return follows_upper_run and index + 1 < len(word) and word[index + 1].islower()
