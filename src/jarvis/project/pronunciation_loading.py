import codecs
import logging
import tomllib
import unicodedata
from pathlib import Path
from typing import Any

from jarvis.audio.speech_emphasis import strip_stress_marks
from jarvis.project.manifest import local_dir
from jarvis.project.pronunciation import PronunciationDictionary, PronunciationError

logger = logging.getLogger(__name__)

PRONUNCIATION_FILE_NAME = "pronunciation.toml"
MAX_FILE_BYTES = 64 * 1024
MAX_ENTRIES = 500
MAX_KEY_CHARS = 100
MAX_VALUE_CHARS = 200

_FORBIDDEN_CATEGORIES = frozenset({"Cc", "Cs"})
_BYTE_ORDER_MARK = codecs.BOM_UTF8.decode("utf-8")


def pronunciation_file(root: Path) -> Path:
    return local_dir(root) / PRONUNCIATION_FILE_NAME


def load_pronunciation(root: Path) -> PronunciationDictionary:
    """The dictionary of the project at root. A missing file is an empty
    dictionary; an unreadable or invalid one is a PronunciationError."""
    return _load_file(pronunciation_file(Path(root)))


def load_shared_pronunciation(home: Path) -> PronunciationDictionary:
    """Load optional installation terms without exposing them in diagnostics."""
    # tomllib can exceed Python's integer conversion or nesting limits.
    try:
        return _load_file(home / PRONUNCIATION_FILE_NAME)
    except (PronunciationError, ValueError, RecursionError):
        logger.warning(
            "Cannot read or validate the installation's %s. "
            "Continuing without shared pronunciation.",
            PRONUNCIATION_FILE_NAME,
        )
        return PronunciationDictionary({})


def _load_file(path: Path) -> PronunciationDictionary:
    try:
        with path.open("rb") as file:
            data = file.read(MAX_FILE_BYTES + 1)
    except FileNotFoundError:
        return PronunciationDictionary({})
    except OSError as error:
        raise PronunciationError(f"{path}: cannot be read: {error}") from None
    if len(data) > MAX_FILE_BYTES:
        raise PronunciationError(f"{path}: larger than {MAX_FILE_BYTES // 1024} KiB")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise PronunciationError(f"{path}: cannot be read: {error}") from None
    return parse_pronunciation(text, path)


def parse_pronunciation(text: str, path: Path) -> PronunciationDictionary:
    """Strictly parses the text of a pronunciation file; path only names the
    file in errors."""
    if text.startswith(_BYTE_ORDER_MARK):
        raise PronunciationError(
            f"{path}: starts with a UTF-8 byte order mark; "
            "save the file as UTF-8 without BOM"
        )
    try:
        document = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise PronunciationError(f"{path}: malformed TOML: {error}") from None
    terms = _terms_table(document, path)
    if len(terms) > MAX_ENTRIES:
        raise PronunciationError(
            f"{path}: {len(terms)} terms, at most {MAX_ENTRIES} are allowed"
        )
    seen: dict[str, str] = {}
    for key, value in terms.items():
        problem = _key_problem(key) or _value_problem(value)
        if problem is not None:
            raise PronunciationError(f"{path}: term {key!r}: {problem}")
        folded = key.casefold()
        if folded in seen:
            raise PronunciationError(
                f"{path}: term {key!r} repeats term {seen[folded]!r} "
                "(keys that differ only by case are the same term)"
            )
        seen[folded] = key
    return PronunciationDictionary(terms)


def _terms_table(document: dict[str, Any], path: Path) -> dict[str, Any]:
    for key in document:
        if key != "terms":
            raise PronunciationError(f"{path}: unknown key '{key}'")
    terms = document.get("terms", {})
    if not isinstance(terms, dict):
        raise PronunciationError(f"{path}: 'terms' must be a table")
    return terms


def _key_problem(key: str) -> str | None:
    if not key.strip():
        return "the term must not be empty"
    if _has_control_character(key):
        return "the term must not contain control characters"
    if len(key) > MAX_KEY_CHARS:
        return f"the term is longer than {MAX_KEY_CHARS} characters"
    return None


def _value_problem(value: Any) -> str | None:
    if not isinstance(value, str):
        return "the spoken form must be a string"
    if not value.strip():
        return "the spoken form must not be empty"
    if _has_control_character(value):
        return "the spoken form must not contain control characters"
    if len(value) > MAX_VALUE_CHARS:
        return f"the spoken form is longer than {MAX_VALUE_CHARS} characters"
    if "+" in strip_stress_marks(value):
        return (
            "the spoken form may use '+' only as a stress mark, "
            "directly before a Cyrillic vowel inside a word"
        )
    return None


def _has_control_character(value: str) -> bool:
    return any(unicodedata.category(char) in _FORBIDDEN_CATEGORIES for char in value)
