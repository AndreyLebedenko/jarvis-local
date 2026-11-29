import pytest

from jarvis.project.patterns import could_match_inside, matches_pattern


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("README.md", "README.md", True),
        ("README.md", "docs/README.md", False),
        ("*.py", "main.py", True),
        ("*.py", "src/main.py", False),
        ("*", "anything", True),
        ("*", "dir/anything", False),
        ("src/*.py", "src/main.py", True),
        ("src/*.py", "src/pkg/main.py", False),
        ("a*c", "abc", True),
        ("a*c", "ac", True),
        ("a*c", "a/c", False),
        ("?.md", "a.md", True),
        ("?.md", "ab.md", False),
        ("?.md", ".md", False),
        ("a?c", "a/c", False),
    ],
)
def test_star_and_question_mark_stay_inside_one_segment(
    pattern: str, path: str, expected: bool
) -> None:
    assert matches_pattern(pattern, path) is expected


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("**/*.py", "main.py", True),
        ("**/*.py", "a/main.py", True),
        ("**/*.py", "a/b/c/main.py", True),
        ("**/*.py", "a/main.txt", False),
        ("src/**", "src/main.py", True),
        ("src/**", "src/a/b/main.py", True),
        ("src/**", "other/main.py", False),
        ("src/**/test.py", "src/test.py", True),
        ("src/**/test.py", "src/a/b/test.py", True),
        ("src/**/test.py", "src/a/b/other.py", False),
        ("**", "a/b/c", True),
        ("a/**/**/b", "a/b", True),
        ("a/**/**/b", "a/x/y/b", True),
    ],
)
def test_double_star_segment_matches_zero_or_more_segments(
    pattern: str, path: str, expected: bool
) -> None:
    assert matches_pattern(pattern, path) is expected


@pytest.mark.parametrize(
    ("pattern", "path"),
    [("README.md", "readme.MD"), ("Src/*.PY", "src/Main.py"), ("**/Ж.md", "a/ж.MD")],
)
def test_matching_ignores_case(pattern: str, path: str) -> None:
    assert matches_pattern(pattern, path)


def test_a_pattern_naming_a_directory_matches_nothing_inside_it() -> None:
    assert not matches_pattern("src", "src/main.py")
    assert not matches_pattern("src/", "src/main.py")
    assert matches_pattern("src/**", "src/main.py")


def test_regex_characters_in_a_pattern_are_literal() -> None:
    assert matches_pattern("a+b(1).md", "a+b(1).md")
    assert not matches_pattern("a+b(1).md", "aab(1).md")
    assert matches_pattern("[x].md", "[x].md")
    assert not matches_pattern("[x].md", "x.md")


def test_star_matches_dot_files() -> None:
    assert matches_pattern("*", ".hidden")
    assert matches_pattern("**/*.md", ".docs/.note.md")


def test_many_stars_and_double_stars_stay_fast() -> None:
    pattern = "/".join(["**"] * 40 + ["*a*a*a*a*a*b"])
    path = "/".join(["a" * 30] * 40)

    assert not matches_pattern(pattern, path)


@pytest.mark.parametrize(
    ("pattern", "directory", "expected"),
    [
        ("src/**/*.py", "src", True),
        ("src/*.py", "src", True),
        ("src/*.py", "src/pkg", False),
        ("docs/*.md", "src", False),
        ("**/*.py", "any/where", True),
        ("src", "src", False),
        ("src/a", "src", True),
        ("src/**", "src/pkg", True),
    ],
)
def test_could_match_inside_asks_whether_a_deeper_path_can_match(
    pattern: str, directory: str, expected: bool
) -> None:
    assert could_match_inside(pattern, directory) is expected
