import pytest

from jarvis.project_files.identifiers import has_inner_parts, split_identifier, words_of
from jarvis.project_files.labels import piece_label


@pytest.mark.parametrize(
    ("text", "parts"),
    [
        ("veryLongTest", ["very", "long", "test"]),
        ("HTTPServer", ["http", "server"]),
        ("read_project_grant", ["read", "project", "grant"]),
        ("src/jarvis/project", ["src", "jarvis", "project"]),
        ("PROJECT.md", ["project", "md"]),
        ("utf8Decoder", ["utf", "8", "decoder"]),
        ("[a-b] (c)", ["a", "b", "c"]),
        (
            "ВеликийТест",
            ["великий", "тест"],
        ),
        ("", []),
    ],
)
def test_an_identifier_is_split_at_separators_case_changes_and_digits(text, parts):
    assert split_identifier(text) == parts


def test_words_are_cut_where_the_fts_tokenizer_cuts_so_an_underscore_separates():
    assert words_of("read_project_grant, veryLongTest! 42") == [
        "read",
        "project",
        "grant",
        "veryLongTest",
        "42",
    ]


@pytest.mark.parametrize(
    ("word", "has_parts"),
    [("veryLongTest", True), ("storage", False), ("Storage", False), ("MD", False)],
)
def test_only_a_word_with_a_case_change_or_digit_boundary_has_inner_parts(
    word, has_parts
):
    assert has_inner_parts(word) is has_parts


def test_a_label_is_the_name_and_the_first_line():
    assert piece_label("StorageTest.veryLongTest", 16001) == (
        "StorageTest.veryLongTest:16001"
    )


def test_an_unnamed_piece_is_labelled_as_the_module():
    assert piece_label(None, 12) == "<module>:12"


def test_the_line_of_a_label_follows_the_last_colon_even_in_a_heading_with_colons():
    label = piece_label("Architecture: project grants > Store", 40)

    assert label.rpartition(":")[2] == "40"


DECOMPOSED_ECLAIR = "e\u0301clair"
PRECOMPOSED_ECLAIR = "\u00e9clair"


def test_a_combining_mark_stays_inside_its_word_and_the_word_is_normalized():
    assert words_of(f"{DECOMPOSED_ECLAIR} au \u0435\u0308\u043b\u043a\u0430") == [
        PRECOMPOSED_ECLAIR,
        "au",
        "\u0451\u043b\u043a\u0430",
    ]


def test_a_combining_mark_makes_no_part_boundary():
    assert split_identifier("E\u0301clairDeLune") == [PRECOMPOSED_ECLAIR, "de", "lune"]


def test_canonically_equivalent_spellings_give_the_same_words():
    assert words_of(DECOMPOSED_ECLAIR) == words_of(PRECOMPOSED_ECLAIR)
