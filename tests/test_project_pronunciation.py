import codecs
from pathlib import Path

import pytest

from jarvis.core.spoken_text import SpokenPiece
from jarvis.project import (
    PronunciationDictionary,
    PronunciationError,
    load_pronunciation,
)
from jarvis.project.pronunciation_loading import (
    parse_pronunciation,
    pronunciation_file,
)

_PATH = Path("demo/.jarvis.local/pronunciation.toml")


def _parse(text: str) -> PronunciationDictionary:
    return parse_pronunciation(text, _PATH)


def _terms(**entries: str) -> PronunciationDictionary:
    return PronunciationDictionary(entries)


def _refused(text: str) -> str:
    with pytest.raises(PronunciationError) as raised:
        _parse(text)
    return str(raised.value)


# --- parsing: what is accepted ----------------------------------------------


def test_a_terms_table_becomes_a_dictionary():
    dictionary = _parse(
        "[terms]\n"
        '"Kubernetes" = "кубернетис"\n'
        '"замок" = "зам+ок"\n'
        '"C++" = "си плюс плюс"\n'
    )

    assert dictionary.apply("Kubernetes и замок и C++") == (
        "кубернетис и зам+ок и си плюс плюс"
    )


def test_an_empty_file_is_an_empty_dictionary():
    assert len(_parse("")) == 0


def test_an_empty_terms_table_is_an_empty_dictionary():
    assert len(_parse("[terms]\n")) == 0


def test_a_stress_mark_at_the_start_of_a_word_is_accepted():
    assert _parse('[terms]\n"окна" = "+окна"\n').apply("окна") == "+окна"


# --- parsing: what is refused -----------------------------------------------


def test_malformed_toml_names_the_file():
    message = _refused("[terms\n")

    assert str(_PATH) in message
    assert "malformed TOML" in message


def test_another_top_level_key_is_refused_by_name():
    message = _refused('[voice]\nlanguage = "ru"\n')

    assert str(_PATH) in message
    assert "unknown key 'voice'" in message


def test_terms_that_is_not_a_table_is_refused():
    assert "'terms' must be a table" in _refused('terms = "x"\n')


def test_a_term_with_a_table_as_its_spoken_form_is_refused_by_term():
    message = _refused('[terms.Kubernetes]\nspoken = "кубернетис"\n')

    assert "term 'Kubernetes'" in message
    assert "spoken form must be a string" in message


def test_a_spoken_form_that_is_not_a_string_is_refused_by_term():
    message = _refused('[terms]\n"Jarvis" = 5\n')

    assert "term 'Jarvis'" in message
    assert "must be a string" in message


@pytest.mark.parametrize("key", ['""', '"  "'], ids=["empty", "blank"])
def test_an_empty_term_is_refused(key):
    assert "term must not be empty" in _refused(f'[terms]\n{key} = "x"\n')


@pytest.mark.parametrize("value", ['""', '"   "'], ids=["empty", "blank"])
def test_an_empty_spoken_form_is_refused_by_term(value):
    message = _refused(f'[terms]\n"Jarvis" = {value}\n')

    assert "term 'Jarvis'" in message
    assert "spoken form must not be empty" in message


def test_a_control_character_in_a_term_is_refused():
    message = _refused('[terms]\n"Jar\\tvis" = "x"\n')

    assert "term must not contain control characters" in message


def test_a_control_character_in_a_spoken_form_is_refused_by_term():
    message = _refused('[terms]\n"Jarvis" = "Джар\\nвис"\n')

    assert "term 'Jarvis'" in message
    assert "spoken form must not contain control characters" in message


def test_a_term_of_100_characters_is_accepted_and_of_101_is_refused():
    assert len(_parse(f'[terms]\n"{"a" * 100}" = "x"\n')) == 1

    assert "longer than 100 characters" in _refused(f'[terms]\n"{"a" * 101}" = "x"\n')


def test_a_spoken_form_of_200_characters_is_accepted_and_of_201_is_refused():
    assert len(_parse(f'[terms]\n"Jarvis" = "{"а" * 200}"\n')) == 1

    message = _refused(f'[terms]\n"Jarvis" = "{"а" * 201}"\n')

    assert "term 'Jarvis'" in message
    assert "longer than 200 characters" in message


def test_500_terms_are_accepted_and_501_are_refused():
    def table(count: int) -> str:
        return "[terms]\n" + "".join(f'"term{n}" = "x"\n' for n in range(count))

    assert len(_parse(table(500))) == 500

    message = _refused(table(501))

    assert str(_PATH) in message
    assert "501 terms" in message


def test_terms_that_differ_only_by_case_are_refused_naming_both():
    message = _refused('[terms]\n"Jarvis" = "Джарвис"\n"JARVIS" = "джарвис"\n')

    assert "term 'JARVIS' repeats term 'Jarvis'" in message


def test_terms_that_differ_only_by_casefold_expansion_are_refused():
    message = _refused('[terms]\n"Straße" = "x"\n"STRASSE" = "y"\n')

    assert "repeats" in message


@pytest.mark.parametrize(
    "spoken",
    ["a+b", "2+2", "зам+", "+", "зам+ ок", "Pyth+on", "зам++ок", "зам+к"],
    ids=[
        "latin",
        "digits",
        "end-of-form",
        "alone",
        "before-a-space",
        "before-a-latin-vowel",
        "double",
        "before-a-consonant",
    ],
)
def test_a_plus_that_is_not_a_stress_mark_is_refused_by_term(spoken):
    message = _refused(f'[terms]\n"term" = "{spoken}"\n')

    assert "term 'term'" in message
    assert "'+' only as a stress mark" in message


def test_a_plus_in_a_term_is_not_a_stress_mark_and_is_allowed():
    assert _parse('[terms]\n"C++" = "си плюс плюс"\n').apply("C++") == "си плюс плюс"


def test_two_stress_marks_in_one_spoken_form_are_accepted():
    assert len(_parse('[terms]\n"term" = "з+амок и зам+ок"\n')) == 1


# --- reading the file -------------------------------------------------------


def _write(root: Path, content: bytes | str) -> Path:
    path = pronunciation_file(root)
    path.parent.mkdir(exist_ok=True)
    if isinstance(content, str):
        content = content.encode("utf-8")
    path.write_bytes(content)
    return path


def test_the_file_lives_in_the_projects_local_directory(tmp_path):
    assert pronunciation_file(tmp_path) == (
        tmp_path / ".jarvis.local" / "pronunciation.toml"
    )


def test_a_missing_file_is_an_empty_dictionary(tmp_path):
    assert len(load_pronunciation(tmp_path)) == 0


def test_a_missing_local_directory_is_an_empty_dictionary(tmp_path):
    assert len(load_pronunciation(tmp_path / "absent")) == 0


def test_a_valid_file_is_loaded(tmp_path):
    _write(tmp_path, '[terms]\n"Kubernetes" = "кубернетис"\n')

    assert load_pronunciation(tmp_path).apply("Kubernetes") == "кубернетис"


def test_a_file_of_64_kib_is_read_and_a_larger_one_is_refused(tmp_path):
    comment = "#" + "x" * 62 + "\n"
    exactly = comment * 1024
    assert len(exactly.encode()) == 64 * 1024
    _write(tmp_path, exactly)
    assert len(load_pronunciation(tmp_path)) == 0

    path = _write(tmp_path, exactly + "#\n")

    with pytest.raises(PronunciationError) as raised:
        load_pronunciation(tmp_path)
    assert str(path) in str(raised.value)
    assert "larger than 64 KiB" in str(raised.value)


def test_a_file_that_is_not_utf8_is_refused_naming_the_file(tmp_path):
    path = _write(tmp_path, b'[terms]\n"x" = "\xff"\n')

    with pytest.raises(PronunciationError, match="cannot be read") as raised:
        load_pronunciation(tmp_path)
    assert str(path) in str(raised.value)


def test_a_utf8_byte_order_mark_is_refused_with_a_message_naming_it(tmp_path):
    path = _write(tmp_path, codecs.BOM_UTF8 + b'[terms]\n"x" = "y"\n')

    with pytest.raises(PronunciationError) as raised:
        load_pronunciation(tmp_path)
    assert str(path) in str(raised.value)
    assert "byte order mark" in str(raised.value)
    assert "malformed" not in str(raised.value)


def test_a_directory_in_place_of_the_file_is_refused_naming_the_file(tmp_path):
    path = pronunciation_file(tmp_path)
    path.mkdir(parents=True)

    with pytest.raises(PronunciationError) as raised:
        load_pronunciation(tmp_path)
    assert str(path) in str(raised.value)


def test_an_invalid_file_names_the_file_and_the_term(tmp_path):
    path = _write(tmp_path, '[terms]\n"Jarvis" = "a+b"\n')

    with pytest.raises(PronunciationError) as raised:
        load_pronunciation(tmp_path)
    assert str(path) in str(raised.value)
    assert "term 'Jarvis'" in str(raised.value)


# --- applying ---------------------------------------------------------------


def test_a_term_is_replaced_by_its_spoken_form():
    assert _terms(Jarvis="Джарвис").apply("Это Jarvis.") == "Это Джарвис."


def test_matching_ignores_case():
    dictionary = _terms(Kubernetes="кубернетис")

    assert dictionary.apply("KUBERNETES kubernetes Kubernetes") == (
        "кубернетис кубернетис кубернетис"
    )


def test_matching_ignores_case_of_cyrillic_terms():
    assert _terms(замок="зам+ок").apply("Замок и ЗАМОК") == "зам+ок и зам+ок"


def test_matching_uses_casefold_not_only_lowercase():
    assert _terms(Straße="штрасе").apply("STRASSE") == "штрасе"


def test_a_term_inside_a_longer_word_is_left_alone():
    assert _terms(Jarvis="Джарвис").apply("Jarvisy и superJarvis") == (
        "Jarvisy и superJarvis"
    )


@pytest.mark.parametrize("neighbour", ["1", "_", "я", "z"], ids=str)
def test_a_letter_digit_or_underscore_next_to_a_term_blocks_it(neighbour):
    dictionary = _terms(Jarvis="Джарвис")

    assert dictionary.apply(f"{neighbour}Jarvis") == f"{neighbour}Jarvis"
    assert dictionary.apply(f"Jarvis{neighbour}") == f"Jarvis{neighbour}"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("(Jarvis)", "(Джарвис)"),
        ("Jarvis, Jarvis.", "Джарвис, Джарвис."),
        ("Jarvis-бот", "Джарвис-бот"),
        ("*Jarvis*", "*Джарвис*"),
        ("**Jarvis**", "**Джарвис**"),
        ("Jarvis", "Джарвис"),
    ],
)
def test_punctuation_and_emphasis_markers_around_a_term_are_kept(text, expected):
    assert _terms(Jarvis="Джарвис").apply(text) == expected


def test_a_term_with_punctuation_inside_is_matched_whole():
    dictionary = _terms(**{"C++": "си плюс плюс", "node.js": "нод джей эс"})

    assert dictionary.apply("Пишу на C++ и node.js.") == (
        "Пишу на си плюс плюс и нод джей эс."
    )


def test_a_term_of_several_words_is_matched_as_a_phrase():
    assert _terms(**{"New York": "нью-йорк"}).apply("In new york now") == (
        "In нью-йорк now"
    )


def test_the_longest_term_wins_at_a_position():
    dictionary = _terms(**{"Open": "опен", "Open AI": "оупен эй ай"})

    assert dictionary.apply("Open AI и Open") == "оупен эй ай и опен"


def test_the_longest_term_wins_whatever_the_order_of_the_file():
    dictionary = _terms(**{"Open AI": "оупен эй ай", "Open": "опен"})

    assert dictionary.apply("Open AI") == "оупен эй ай"


def test_a_shorter_term_is_used_when_the_longer_one_is_not_a_whole_word():
    dictionary = _terms(**{"Open": "опен", "Openly": "оупенли"})

    assert dictionary.apply("Open-source и Openlyx") == "опен-source и Openlyx"


def test_a_replacement_is_not_matched_again():
    dictionary = _terms(a="b", b="c", Jarvis="Jarvis Jarvis")

    assert dictionary.apply("a b Jarvis") == "b c Jarvis Jarvis"


def test_a_spoken_form_with_regex_or_backslash_characters_is_inserted_as_is():
    assert _terms(path=r"\1 \g<0> $").apply("path") == r"\1 \g<0> $"


def test_an_empty_dictionary_returns_the_text_unchanged():
    assert PronunciationDictionary({}).apply("Jarvis +и") == "Jarvis +и"


def test_text_without_a_term_is_returned_unchanged():
    assert _terms(Jarvis="Джарвис").apply("Ничего особенного.") == (
        "Ничего особенного."
    )


def test_a_dictionary_built_with_terms_that_differ_only_by_case_is_refused():
    with pytest.raises(ValueError, match="repeats"):
        PronunciationDictionary({"Jarvis": "a", "JARVIS": "b"})


def test_the_pieces_mark_which_stretches_a_term_was_replaced():
    pieces = _terms(Jarvis="Джарвис").pieces("Это Jarvis, друг.")

    assert pieces == [
        SpokenPiece("Это "),
        SpokenPiece("Джарвис", True),
        SpokenPiece(", друг."),
    ]


def test_a_text_without_a_term_is_one_piece_that_is_not_replaced():
    assert _terms(Jarvis="Джарвис").pieces("Привет") == [SpokenPiece("Привет")]


def test_an_empty_text_has_no_pieces():
    assert _terms(Jarvis="Джарвис").pieces("") == []
