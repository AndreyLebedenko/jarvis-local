"""Reading lines of one granted file."""

import logging
import os
from pathlib import Path

import pytest
from _project_files_support import approved_grant, make_project, write_text
from _project_support import VALID_ID, make_junction, make_symlink

from jarvis.core.config import ProjectFilesSettings
from jarvis.project_files import file_content
from jarvis.project_files import reading as reading_module
from jarvis.project_files.fingerprint import take_fingerprint
from jarvis.project_files.reading import ProjectFileReader, ReadRefused


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return make_project(tmp_path)


def _reader(**limits) -> ProjectFileReader:
    return ProjectFileReader(ProjectFilesSettings(**limits))


def _numbered(count: int) -> str:
    return "".join(f"line {number}\n" for number in range(1, count + 1))


def test_a_file_is_read_from_its_first_line_with_its_revision(root):
    write_text(root, "a.txt", _numbered(3))

    result = _reader().read(approved_grant(root), "a.txt")

    assert result.text == "line 1\nline 2\nline 3"
    assert (result.start_line, result.end_line, result.total_lines) == (1, 3, 3)
    assert result.next_line is None
    assert result.note is None
    assert len(result.revision) == 16


def test_start_line_and_line_count_pick_a_range(root):
    write_text(root, "a.txt", _numbered(10))

    result = _reader().read(approved_grant(root), "a.txt", start_line=4, line_count=3)

    assert result.text == "line 4\nline 5\nline 6"
    assert (result.start_line, result.end_line, result.next_line) == (4, 6, 7)


def test_a_start_line_past_the_end_is_refused_with_the_line_count(root):
    write_text(root, "a.txt", _numbered(3))

    with pytest.raises(ReadRefused, match="start_line 9 is past the end.*3 lines"):
        _reader().read(approved_grant(root), "a.txt", start_line=9)


def test_an_empty_file_reads_as_no_lines(root):
    write_text(root, "empty.txt", "")

    result = _reader().read(approved_grant(root), "empty.txt")

    assert (result.text, result.total_lines, result.next_line) == ("", 0, None)


def test_the_path_is_relative_to_the_project_not_to_the_working_directory(
    root, tmp_path, monkeypatch
):
    write_text(root, "docs/a.txt", "inside\n")
    elsewhere = tmp_path / "elsewhere"
    write_text(elsewhere, "docs/a.txt", "wrong\n")
    monkeypatch.chdir(elsewhere)

    result = _reader().read(approved_grant(root), "docs/a.txt")

    assert result.text == "inside"
    assert result.path == "docs/a.txt"


def test_an_answer_over_the_character_limit_is_cut_with_a_note_naming_the_next_line(
    root,
):
    write_text(root, "a.txt", _numbered(100))

    result = _reader(max_read_chars=60).read(approved_grant(root), "a.txt")

    assert len(result.text) <= 60
    assert result.end_line < 100
    assert result.next_line == result.end_line + 1
    assert result.note == (
        f"Cut at the 60 character limit after line {result.end_line}. "
        f"Continue with start_line={result.next_line}."
    )


def test_following_the_notes_reads_the_whole_file_once(root):
    write_text(root, "a.txt", _numbered(40))
    reader = _reader(max_read_chars=100)
    collected: list[str] = []
    start = 1

    while start is not None:
        result = reader.read(approved_grant(root), "a.txt", start_line=start)
        collected.append(result.text)
        start = result.next_line

    assert "\n".join(collected) == _numbered(40).rstrip("\n")


def test_a_single_line_over_the_limit_is_cut_with_its_own_note(root):
    write_text(root, "a.txt", "short\n" + "x" * 500 + "\nafter\n")

    result = _reader(max_read_chars=50).read(
        approved_grant(root), "a.txt", start_line=2
    )

    assert result.text == "x" * 50
    assert result.next_line == 3
    assert result.note == (
        "Line 2 is longer than the 50 character limit and was cut; the rest of "
        "that line is not readable through this tool. Continue with start_line=3."
    )


def test_a_cut_long_last_line_has_no_next_line_to_name(root):
    write_text(root, "a.txt", "x" * 500)

    result = _reader(max_read_chars=50).read(approved_grant(root), "a.txt")

    assert result.next_line is None
    assert result.note is not None
    assert "start_line" not in result.note


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"binary\0data", "it is a binary file"),
        (b"bad \xff\xfe bytes", "it is not UTF-8 text"),
        (b"x" * 2000, "it is larger than 1000 bytes"),
    ],
    ids=["binary", "non-utf8", "oversized"],
)
def test_a_binary_non_utf8_or_oversized_file_is_refused_with_one_sentence(
    root, content, reason
):
    (root / "a.bin").write_bytes(content)

    with pytest.raises(ReadRefused) as refusal:
        _reader(max_file_bytes=1000).read(approved_grant(root), "a.bin")

    assert str(refusal.value) == f"'a.bin' cannot be read: {reason}."


@pytest.mark.parametrize(
    ("relative", "reason"),
    [
        ("src/b.py", "no approved pattern matches"),
        (".env", "always denied"),
        ("missing.txt", "not a regular file"),
        ("..", "outside the project root"),
    ],
)
def test_an_ungranted_missing_or_outside_path_is_refused_with_one_sentence(
    root, relative, reason
):
    write_text(root, "docs/a.md", "ok\n")
    write_text(root, "src/b.py", "x = 1\n")
    write_text(root, ".env", "KEY=secret\n")

    with pytest.raises(ReadRefused) as refusal:
        _reader().read(approved_grant(root, "docs/**"), relative)

    assert str(refusal.value) == f"'{relative}' cannot be read: {reason}."


def test_an_always_denied_file_is_refused_even_when_a_pattern_matches_it(root):
    write_text(root, ".env", "KEY=secret\n")

    with pytest.raises(ReadRefused, match="always denied"):
        _reader().read(approved_grant(root, "**"), ".env")


def test_a_refusal_does_not_reveal_where_a_path_leads(root, tmp_path):
    outside = write_text(tmp_path / "outside", "secret.txt", "alpha\n")
    make_symlink(root / "link.txt", outside)

    with pytest.raises(ReadRefused) as refusal:
        _reader().read(approved_grant(root), "link.txt")

    assert str(outside.parent) not in str(refusal.value)
    assert str(root) not in str(refusal.value)


def test_a_path_through_a_junction_that_leaves_the_root_is_refused(root, tmp_path):
    outside = tmp_path / "outside"
    write_text(outside, "secret.txt", "alpha\n")
    make_junction(root / "ext", outside)

    with pytest.raises(ReadRefused, match="outside the project root"):
        _reader().read(approved_grant(root), "ext/secret.txt")


def test_the_file_read_is_the_resolved_path_of_the_link(root):
    write_text(root, "real.txt", "from the real file\n")
    make_symlink(root / "alias.txt", root / "real.txt")

    result = _reader().read(approved_grant(root), "alias.txt")

    assert result.text == "from the real file"
    assert result.path == "real.txt"


def test_the_revision_follows_a_retargeted_link(root):
    write_text(root, "one.txt", "same\n")
    write_text(root, "two.txt", "same\n")
    link = root / "alias.txt"
    make_symlink(link, root / "one.txt")
    before = _reader().read(approved_grant(root), "alias.txt").revision
    os.utime(root / "two.txt", ns=(1, (root / "one.txt").stat().st_mtime_ns))

    link.unlink()
    make_symlink(link, root / "two.txt")

    assert _reader().read(approved_grant(root), "alias.txt").revision != before


def test_the_revision_follows_a_retargeted_junction(root):
    write_text(root, "one/a.txt", "same\n")
    write_text(root, "two/a.txt", "same\n")
    link = root / "alias"
    make_junction(link, root / "one")
    before = _reader().read(approved_grant(root), "alias/a.txt").revision

    link.rmdir()
    make_junction(link, root / "two")

    assert _reader().read(approved_grant(root), "alias/a.txt").revision != before


def test_a_stale_expected_revision_reads_nothing_and_asks_for_a_new_search(root):
    path = write_text(root, "a.txt", "old\n")
    reader = _reader()
    revision = reader.read(approved_grant(root), "a.txt").revision
    path.write_text("a different and longer text\n", encoding="utf-8")

    with pytest.raises(ReadRefused, match="changed since the search.*search again"):
        reader.read(approved_grant(root), "a.txt", expected_revision=revision)


def test_a_current_expected_revision_reads_the_file(root):
    write_text(root, "a.txt", "text\n")
    reader = _reader()
    revision = reader.read(approved_grant(root), "a.txt").revision

    result = reader.read(approved_grant(root), "a.txt", expected_revision=revision)

    assert result.text == "text"


def test_a_file_that_changes_during_the_read_returns_no_content(root, monkeypatch):
    path = write_text(root, "a.txt", "before\n")
    original = file_content._read_bytes

    def read_then_change(target, limit):
        data = original(target, limit)
        path.write_text("changed meanwhile\n", encoding="utf-8")
        return data

    monkeypatch.setattr(file_content, "_read_bytes", read_then_change)

    with pytest.raises(ReadRefused, match="changing right now"):
        _reader().read(approved_grant(root), "a.txt")


def test_the_revision_returned_belongs_to_the_text_returned(root):
    path = write_text(root, "a.txt", "first version\n")
    reader = _reader()
    first = reader.read(approved_grant(root), "a.txt")
    path.write_text("second, longer version\n", encoding="utf-8")

    second = reader.read(approved_grant(root), "a.txt")

    assert (first.text, second.text) == ("first version", "second, longer version")
    assert first.revision != second.revision
    assert reader.read(approved_grant(root), "a.txt").revision == second.revision


def test_a_byte_order_mark_is_not_part_of_the_text(root):
    (root / "a.txt").write_bytes(b"\xef\xbb\xbfhello\n")

    assert _reader().read(approved_grant(root), "a.txt").text == "hello"


def test_one_info_line_per_read_names_the_path_lines_and_project_but_no_content(
    root, caplog
):
    write_text(root, "docs/a.txt", "top secret content\nsecond\n")
    caplog.set_level(logging.INFO, logger=reading_module.logger.name)

    _reader().read(approved_grant(root), "docs/a.txt", start_line=1, line_count=2)

    records = [r for r in caplog.records if r.name == reading_module.logger.name]
    assert len(records) == 1
    message = records[0].getMessage()
    assert f"project={VALID_ID}" in message
    assert "path=docs/a.txt" in message
    assert "lines=1-2" in message
    assert "secret" not in message


def test_a_refused_read_logs_nothing_about_the_file(root, caplog):
    caplog.set_level(logging.INFO, logger=reading_module.logger.name)

    with pytest.raises(ReadRefused):
        _reader().read(approved_grant(root, "docs/**"), "src/b.py")

    assert caplog.records == []


def test_a_stale_revision_is_reported_before_the_file_is_classified(root):
    path = write_text(root, "a.txt", "text\n")
    reader = _reader()
    revision = reader.read(approved_grant(root), "a.txt").revision
    path.write_bytes(b"binary\0content now")

    with pytest.raises(ReadRefused, match="changed since the search"):
        reader.read(approved_grant(root), "a.txt", expected_revision=revision)


def test_a_stale_revision_is_reported_before_the_file_is_read(root, monkeypatch):
    path = write_text(root, "a.txt", "text\n")
    reader = _reader()
    revision = reader.read(approved_grant(root), "a.txt").revision
    path.write_text("another text entirely\n", encoding="utf-8")

    def must_not_read(target, limit):
        raise AssertionError("the file was read")

    monkeypatch.setattr(file_content, "_read_bytes", must_not_read)

    with pytest.raises(ReadRefused, match="changed since the search"):
        reader.read(approved_grant(root), "a.txt", expected_revision=revision)


def test_a_file_that_changes_between_the_revision_check_and_the_read_is_changing(
    root, monkeypatch
):
    path = write_text(root, "a.txt", "text\n")
    reader = _reader()
    revision = reader.read(approved_grant(root), "a.txt").revision
    seen_before = take_fingerprint(path.resolve())
    path.write_text("another text entirely\n", encoding="utf-8")
    monkeypatch.setattr(reading_module, "take_fingerprint", lambda target: seen_before)

    with pytest.raises(ReadRefused, match="changing right now"):
        reader.read(approved_grant(root), "a.txt", expected_revision=revision)


def test_a_refusal_names_the_path_the_model_asked_for_not_the_resolved_target(root):
    write_text(root, "real.txt", "one\ntwo\n")
    make_symlink(root / "alias.txt", root / "real.txt")

    with pytest.raises(ReadRefused) as refusal:
        _reader().read(approved_grant(root), "alias.txt", start_line=9)

    assert "'alias.txt'" in str(refusal.value)
    assert "real.txt" not in str(refusal.value)


def test_a_changing_file_is_named_as_the_model_asked_for_it(root, monkeypatch):
    path = write_text(root, "a.txt", "before\n")
    original = file_content._read_bytes

    def read_then_change(target, limit):
        data = original(target, limit)
        path.write_text("changed meanwhile\n", encoding="utf-8")
        return data

    monkeypatch.setattr(file_content, "_read_bytes", read_then_change)

    with pytest.raises(ReadRefused, match="'./a.txt' is changing"):
        _reader().read(approved_grant(root), "./a.txt")


def test_a_refusal_for_a_path_through_a_junction_names_the_requested_path(root):
    write_text(root, "real/a.txt", "one\ntwo\n")
    make_junction(root / "alias", root / "real")

    with pytest.raises(ReadRefused) as refusal:
        _reader().read(approved_grant(root), "alias/a.txt", start_line=9)

    assert "'alias/a.txt'" in str(refusal.value)
    assert "real" not in str(refusal.value)


@pytest.mark.parametrize(
    "content", [b"binary\0now", b"x" * 3000], ids=["binary", "oversized"]
)
def test_a_file_that_turns_unreadable_after_the_revision_check_is_changing(
    root, monkeypatch, content
):
    path = write_text(root, "a.txt", "text\n")
    reader = _reader(max_file_bytes=1000)
    revision = reader.read(approved_grant(root), "a.txt").revision
    seen_before = take_fingerprint(path.resolve())
    path.write_bytes(content)
    monkeypatch.setattr(reading_module, "take_fingerprint", lambda target: seen_before)

    with pytest.raises(ReadRefused, match="changing right now"):
        reader.read(approved_grant(root), "a.txt", expected_revision=revision)
