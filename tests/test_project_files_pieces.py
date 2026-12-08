import warnings

import pytest

from jarvis.project_files.file_pieces import file_pieces
from jarvis.project_files.lines import split_lines

PYTHON_SOURCE = '''"""Module docs."""
import os


@decorator
class StorageTest:
    """Class docs."""

    limit = 3

    def veryLongTest(self):
        def helper():
            return 1

        return helper()

    async def other(self):
        pass


def top_level():
    pass
'''


def _named(pieces):
    return [(p.start_line, p.end_line, p.name) for p, _ in pieces]


def _assert_cover_every_non_blank_line_once(pieces, text):
    non_blank = [
        number for number, line in enumerate(split_lines(text), start=1) if line.strip()
    ]
    covered = [
        line
        for piece, _ in pieces
        for line in range(piece.start_line, piece.end_line + 1)
    ]
    assert len(covered) == len(set(covered)), "pieces overlap"
    assert set(non_blank) <= set(covered)


def test_python_functions_and_methods_are_pieces_named_by_their_qualified_name():
    pieces = file_pieces("storage.py", PYTHON_SOURCE, 60)

    names = [piece.name for piece, _ in pieces]
    assert "StorageTest.veryLongTest" in names
    assert "StorageTest.other" in names
    assert "top_level" in names


def test_a_nested_function_is_named_through_its_parents():
    pieces = file_pieces("storage.py", PYTHON_SOURCE, 60)

    helper = next(p for p, _ in pieces if p.name == "StorageTest.veryLongTest.helper")
    assert (helper.start_line, helper.end_line) == (12, 13)


def test_the_lines_of_a_class_outside_its_methods_are_pieces_named_by_the_class():
    pieces = file_pieces("storage.py", PYTHON_SOURCE, 60)

    class_piece, text = next((p, t) for p, t in pieces if p.name == "StorageTest")
    assert class_piece.start_line == 5
    assert '"""Class docs."""' in text
    assert "limit = 3" in text


def test_a_decorator_belongs_to_its_definition():
    pieces = file_pieces("storage.py", PYTHON_SOURCE, 60)

    class_piece, text = next((p, t) for p, t in pieces if p.name == "StorageTest")
    assert text.startswith("@decorator")


def test_the_lines_outside_any_definition_are_unnamed_pieces():
    pieces = file_pieces("storage.py", PYTHON_SOURCE, 60)

    first, text = pieces[0]
    assert (first.start_line, first.name) == (1, None)
    assert "import os" in text


def test_the_lines_of_a_function_around_a_nested_one_stay_with_the_function():
    pieces = file_pieces("storage.py", PYTHON_SOURCE, 60)

    method_runs = [p for p, _ in pieces if p.name == "StorageTest.veryLongTest"]
    assert [(p.start_line, p.end_line) for p in method_runs] == [(11, 11), (14, 15)]


def test_pieces_never_overlap_and_cover_every_non_blank_line_of_a_python_file():
    _assert_cover_every_non_blank_line_once(
        file_pieces("storage.py", PYTHON_SOURCE, 60), PYTHON_SOURCE
    )


def test_a_piece_of_blank_lines_only_is_not_stored():
    pieces = file_pieces("storage.py", PYTHON_SOURCE, 60)

    for piece, text in pieces:
        assert text.strip(), f"{piece} is blank"


def test_blank_lines_inside_a_piece_stay_in_it():
    source = "def f():\n    a = 1\n\n\n    return a\n"

    pieces = file_pieces("f.py", source, 60)

    assert _named(pieces) == [(1, 5, "f")]


def test_the_gap_between_two_definitions_is_not_a_piece():
    source = "def f():\n    pass\n\n\ndef g():\n    pass\n"

    pieces = file_pieces("fg.py", source, 60)

    assert _named(pieces) == [(1, 2, "f"), (5, 6, "g")]


def test_a_long_run_of_blank_lines_before_a_definition_leaves_that_definition_alone():
    source = "\n" * 600 + "def f():\n    return 1\n"

    pieces = file_pieces("f.py", source, 60)

    assert _named(pieces) == [(601, 602, "f")]


def test_blank_runs_of_a_file_of_another_kind_are_not_stored():
    text = "first\n" + "\n" * 130 + "last\n"

    pieces = file_pieces("notes.txt", text, 60)

    assert _named(pieces) == [(1, 60, None), (121, 132, None)]


def test_a_python_file_that_does_not_parse_falls_back_to_line_runs():
    text = "def broken(:\n" + "x = 1\n" * 9

    pieces = file_pieces("broken.py", text, 4)

    assert _named(pieces) == [(1, 4, None), (5, 8, None), (9, 10, None)]


def test_a_python_file_with_a_byte_order_mark_still_parses_by_symbol():
    pieces = file_pieces("bom.py", "def f():\n    pass\n", 60)

    assert [name for _, _, name in _named(pieces)] == ["f"]


MARKDOWN_SOURCE = """Intro line.

# Architecture: project grants

Text.

## Store

```
# not a heading
```

More store text.
### Deep
x
# Next
"""


def test_a_markdown_heading_starts_a_piece_named_by_its_heading_path():
    pieces = file_pieces("PROJECT.md", MARKDOWN_SOURCE, 60)

    assert _named(pieces) == [
        (1, 2, None),
        (3, 6, "Architecture: project grants"),
        (7, 13, "Architecture: project grants > Store"),
        (14, 15, "Architecture: project grants > Store > Deep"),
        (16, 16, "Next"),
    ]


def test_markdown_text_before_the_first_heading_is_an_unnamed_piece():
    pieces = file_pieces("a.md", "preamble\n# Title\nbody\n", 60)

    assert _named(pieces)[0] == (1, 1, None)


def test_a_heading_inside_a_fenced_code_block_is_not_a_heading():
    text = "# Real\n~~~~\n# fake\n~~~\n## still fake\n~~~~\n## Second\n"

    names = [name for _, _, name in _named(file_pieces("a.md", text, 60))]

    assert names == ["Real", "Real > Second"]


def test_pieces_never_overlap_and_cover_every_non_blank_line_of_a_markdown_file():
    _assert_cover_every_non_blank_line_once(
        file_pieces("PROJECT.md", MARKDOWN_SOURCE, 60), MARKDOWN_SOURCE
    )


def test_a_file_of_another_kind_is_cut_into_unnamed_runs_of_lines():
    text = "".join(f"line {number}\n" for number in range(1, 11))

    pieces = file_pieces("notes.txt", text, 4)

    assert _named(pieces) == [(1, 4, None), (5, 8, None), (9, 10, None)]


def test_a_piece_longer_than_the_limit_is_cut_into_runs_that_keep_its_name():
    body = "".join(f"    x{number} = {number}\n" for number in range(10))
    text = f"def long():\n{body}"

    pieces = file_pieces("long.py", text, 4)

    assert _named(pieces) == [(1, 4, "long"), (5, 8, "long"), (9, 11, "long")]


def test_the_text_of_a_piece_is_its_lines_without_the_final_break():
    pieces = file_pieces("a.txt", "one\r\ntwo\r\nthree\r\n", 2)

    assert [text for _, text in pieces] == ["one\ntwo", "three"]


@pytest.mark.parametrize("name", ["empty.py", "empty.md", "empty.txt"])
def test_an_empty_file_has_no_pieces(name):
    assert file_pieces(name, "", 60) == []


def test_parsing_a_file_with_an_invalid_escape_sequence_raises_no_warning():
    source = 'pattern = "\\d+"\n\n\ndef f():\n    pass\n'

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        pieces = file_pieces("regex.py", source, 60)

    assert [name for _, _, name in _named(pieces)] == [None, "f"]


@pytest.mark.parametrize("empty_heading", ["#", "# ", "###", "##   "])
def test_an_atx_heading_without_text_is_not_a_heading(empty_heading):
    text = f"# Real\nbody\n{empty_heading}\nmore body\n"

    pieces = file_pieces("a.md", text, 60)

    assert _named(pieces) == [(1, 4, "Real")]


def test_an_underlined_setext_heading_is_not_a_heading():
    text = "Title\n=====\nbody\n\nOther\n-----\nmore\n"

    pieces = file_pieces("a.md", text, 60)

    assert _named(pieces) == [(1, 7, None)]
