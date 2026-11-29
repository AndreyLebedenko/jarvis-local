import hashlib
from pathlib import Path

import pytest
from _project_support import VALID_ID, valid_manifest_text, write_manifest_text

from jarvis.project import ProjectError, RequestedScope, load_project, request_hash


def _load(tmp_path: Path, scope_text: str):
    write_manifest_text(tmp_path, valid_manifest_text() + scope_text)
    return load_project(tmp_path)


def _refusal(tmp_path: Path, scope_text: str) -> str:
    with pytest.raises(ProjectError) as raised:
        _load(tmp_path, scope_text)
    return str(raised.value)


def _read_entry(value: str) -> str:
    return f"[scope]\nread = [{value}]\n"


def test_a_file_without_scope_requests_nothing(tmp_path: Path) -> None:
    manifest = _load(tmp_path, "")

    assert manifest.requested_scope == RequestedScope()
    assert manifest.id == VALID_ID


def test_an_empty_scope_table_requests_nothing(tmp_path: Path) -> None:
    assert _load(tmp_path, "[scope]\n").requested_scope == RequestedScope()


def test_scope_with_both_keys_is_loaded_sorted(tmp_path: Path) -> None:
    manifest = _load(
        tmp_path,
        '[scope]\nread = ["src/**/*.py", "README.md", "docs/*.md"]\n'
        'tools = ["search_history", "read_history"]\n',
    )

    assert manifest.requested_scope == RequestedScope(
        read=("README.md", "docs/*.md", "src/**/*.py"),
        tools=("read_history", "search_history"),
    )


def test_each_key_is_optional(tmp_path: Path) -> None:
    only_read = _load(tmp_path, '[scope]\nread = ["a.md"]\n').requested_scope
    only_tools = _load(tmp_path, '[scope]\ntools = ["t"]\n').requested_scope

    assert only_read == RequestedScope(read=("a.md",))
    assert only_tools == RequestedScope(tools=("t",))


def test_order_in_the_file_does_not_change_the_request_hash(tmp_path: Path) -> None:
    first = _load(tmp_path, '[scope]\nread = ["b", "a"]\ntools = ["y", "x"]\n')
    second = _load(tmp_path, '[scope]\nread = ["a", "b"]\ntools = ["x", "y"]\n')

    assert request_hash(first.requested_scope) == request_hash(second.requested_scope)


def test_unknown_key_in_scope_is_named(tmp_path: Path) -> None:
    message = _refusal(tmp_path, '[scope]\nwrite = ["a"]\n')

    assert "project.toml" in message
    assert "unknown key 'scope.write'" in message


def test_scope_that_is_not_a_table_is_named(tmp_path: Path) -> None:
    write_manifest_text(tmp_path, 'scope = "all"\n' + valid_manifest_text())

    with pytest.raises(ProjectError, match="key 'scope' must be a table"):
        load_project(tmp_path)


@pytest.mark.parametrize("key", ["read", "tools"])
@pytest.mark.parametrize("literal", ['"a"', "5", '{ a = "b" }'])
def test_a_value_that_is_not_an_array_is_named(
    tmp_path: Path, key: str, literal: str
) -> None:
    message = _refusal(tmp_path, f"[scope]\n{key} = {literal}\n")

    assert f"key 'scope.{key}' must be an array of strings" in message


@pytest.mark.parametrize("key", ["read", "tools"])
def test_an_entry_that_is_not_a_string_is_named_by_index(
    tmp_path: Path, key: str
) -> None:
    message = _refusal(tmp_path, f'[scope]\n{key} = ["ok", 7]\n')

    assert f"key 'scope.{key}[1]' must be a string" in message


@pytest.mark.parametrize(
    ("literal", "problem"),
    [
        ('""', "must not be empty"),
        ('"/etc/passwd"', "must be relative"),
        ('"/**"', "must be relative"),
        ('"C:/x/*.py"', "must not contain ':'"),
        ('"C:x"', "must not contain ':'"),
        ("'a\\b.md'", "must not contain a backslash"),
        ('"../x.md"', "must not have a '..' segment"),
        ('"a/../b.md"', "must not have a '..' segment"),
        ('"a/.."', "must not have a '..' segment"),
        ('"./a.md"', "must not have a '.' segment"),
        ('"a//b.md"', "must not have an empty segment"),
        ('"src/"', "must not have an empty segment"),
        ('"a\\u0000b"', "must not contain control characters"),
        ('"a\\nb"', "must not contain control characters"),
        ('"a\\u007fb"', "must not contain control characters"),
        ('"a**b"', "'**' must be a whole segment"),
        ('"**.md"', "'**' must be a whole segment"),
    ],
)
def test_a_bad_pattern_is_named_with_its_index_and_value(
    tmp_path: Path, literal: str, problem: str
) -> None:
    message = _refusal(tmp_path, _read_entry(f'"ok.md", {literal}'))

    assert "project.toml" in message
    assert "key 'scope.read[1]'" in message
    assert problem in message


def test_a_pattern_of_exactly_260_characters_is_accepted(tmp_path: Path) -> None:
    pattern = "a" * 260

    manifest = _load(tmp_path, _read_entry(f'"{pattern}"'))

    assert manifest.requested_scope.read == (pattern,)


def test_a_pattern_of_261_characters_is_refused(tmp_path: Path) -> None:
    message = _refusal(tmp_path, _read_entry(f'"{"a" * 261}"'))

    assert "key 'scope.read[0]' must be at most 260 characters" in message


def test_200_patterns_are_accepted_and_201_are_refused(tmp_path: Path) -> None:
    def entries(count: int) -> str:
        return ", ".join(f'"f{index}.md"' for index in range(count))

    accepted = _load(tmp_path, _read_entry(entries(200)))
    message = _refusal(tmp_path, _read_entry(entries(201)))

    assert len(accepted.requested_scope.read) == 200
    assert "key 'scope.read' has 201 entries, at most 200 are allowed" in message


@pytest.mark.parametrize(
    ("literal", "problem"),
    [
        ('""', "must not be empty"),
        ('"has space"', "must contain only the characters"),
        ('"a/b"', "must contain only the characters"),
        ('"\\u0442\\u0443\\u043b"', "must contain only the characters"),
        ('"tool;rm"', "must contain only the characters"),
        ('"a\\nb"', "must contain only the characters"),
    ],
)
def test_a_bad_tool_name_is_named_with_its_index_and_value(
    tmp_path: Path, literal: str, problem: str
) -> None:
    message = _refusal(tmp_path, f'[scope]\ntools = ["ok", {literal}]\n')

    assert "key 'scope.tools[1]'" in message
    assert problem in message


def test_tool_names_allow_letters_digits_underscore_dot_and_hyphen(
    tmp_path: Path,
) -> None:
    manifest = _load(tmp_path, '[scope]\ntools = ["a-B_9.x"]\n')

    assert manifest.requested_scope.tools == ("a-B_9.x",)


def test_tool_name_of_128_characters_is_accepted_and_129_refused(
    tmp_path: Path,
) -> None:
    accepted = _load(tmp_path, f'[scope]\ntools = ["{"t" * 128}"]\n')
    message = _refusal(tmp_path, f'[scope]\ntools = ["{"t" * 129}"]\n')

    assert accepted.requested_scope.tools == ("t" * 128,)
    assert "key 'scope.tools[0]' must be at most 128 characters" in message


def test_100_tools_are_accepted_and_101_are_refused(tmp_path: Path) -> None:
    def tools(count: int) -> str:
        names = ", ".join(f'"t{index}"' for index in range(count))
        return f"[scope]\ntools = [{names}]\n"

    accepted = _load(tmp_path, tools(100))
    message = _refusal(tmp_path, tools(101))

    assert len(accepted.requested_scope.tools) == 100
    assert "key 'scope.tools' has 101 entries, at most 100 are allowed" in message


@pytest.mark.parametrize(
    ("key", "entries"),
    [("read", '"a.md", "b.md", "a.md"'), ("tools", '"x", "y", "x"')],
)
def test_a_duplicate_entry_is_refused_naming_both_positions(
    tmp_path: Path, key: str, entries: str
) -> None:
    message = _refusal(tmp_path, f"[scope]\n{key} = [{entries}]\n")

    assert f"key 'scope.{key}[2]' repeats 'scope.{key}[0]'" in message


def test_the_hash_changes_with_any_added_removed_or_edited_entry() -> None:
    base = RequestedScope(read=("a.md", "b.md"), tools=("t",))
    variants = [
        RequestedScope(read=("a.md",), tools=("t",)),
        RequestedScope(read=("a.md", "b.md", "c.md"), tools=("t",)),
        RequestedScope(read=("a.md", "B.md"), tools=("t",)),
        RequestedScope(read=("a.md", "b.md"), tools=()),
        RequestedScope(read=("a.md", "b.md"), tools=("t", "u")),
        RequestedScope(read=("a.md", "b.md"), tools=("u",)),
        RequestedScope(read=("a.md", "b.md", "t"), tools=()),
    ]

    hashes = {request_hash(scope) for scope in [base, *variants]}

    assert len(hashes) == len(variants) + 1


def test_the_hash_ignores_order_and_repeats() -> None:
    scrambled = RequestedScope(read=("b", "a", "b"), tools=("y", "x"))
    sorted_scope = RequestedScope(read=("a", "b"), tools=("x", "y"))

    assert request_hash(scrambled) == request_hash(sorted_scope)


def test_the_hash_is_the_sha256_of_the_versioned_canonical_form() -> None:
    scope = RequestedScope(read=("a.md",), tools=("t",))
    canonical = b'{"format":1,"read":["a.md"],"tools":["t"]}'

    assert request_hash(scope) == hashlib.sha256(canonical).hexdigest()
