import os
from pathlib import Path

import pytest
from _project_support import make_junction, make_symlink, write_files

from jarvis.project.errors import ProjectError
from jarvis.project.grant_scan import LinkEscape, list_scope_files, scan_scope
from jarvis.project.scope import RequestedScope


@pytest.fixture
def root(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    project.mkdir()
    return project.resolve()


def _scan(root: Path, *patterns: str):
    return scan_scope(root, RequestedScope(read=tuple(sorted(patterns))))


def test_each_pattern_counts_the_files_it_matches_now(root: Path) -> None:
    write_files(root, "README.md", "docs/a.md", "docs/b.md", "src/main.py")

    scan = _scan(root, "docs/*.md", "README.md", "**/*.py", "missing/**")

    assert scan.pattern_counts == {
        "docs/*.md": 2,
        "README.md": 1,
        "**/*.py": 1,
        "missing/**": 0,
    }
    assert scan.excluded == ()
    assert scan.escapes == ()


def test_a_file_matched_by_two_patterns_counts_for_both(root: Path) -> None:
    write_files(root, "docs/a.md")

    scan = _scan(root, "docs/*.md", "**/*.md")

    assert scan.pattern_counts == {"docs/*.md": 1, "**/*.md": 1}


def test_denied_files_are_excluded_and_not_counted(root: Path) -> None:
    write_files(root, "ok.txt", ".env", "keys/a.pem", ".git/config", "notes.txt")

    scan = _scan(root, "**")

    assert scan.pattern_counts == {"**": 2}
    assert scan.excluded == (".env", ".git/config", "keys/a.pem")


def test_a_denied_file_no_pattern_matches_is_not_listed_as_excluded(
    root: Path,
) -> None:
    write_files(root, ".env", "a.md")

    scan = _scan(root, "*.md")

    assert scan.excluded == ()


def test_the_project_file_itself_is_excluded(root: Path) -> None:
    write_files(root, ".jarvis.local/project.toml", "a.md")

    scan = _scan(root, "**")

    assert scan.excluded == (".jarvis.local/project.toml",)
    assert scan.pattern_counts == {"**": 1}


def test_a_junction_that_leaves_the_root_is_an_escape_when_a_pattern_reaches_it(
    root: Path, tmp_path: Path
) -> None:
    write_files(tmp_path / "elsewhere", "secret.md")
    make_junction(root / "docs", tmp_path / "elsewhere")

    scan = _scan(root, "docs/**")

    assert scan.escapes == (
        LinkEscape("docs", str((tmp_path / "elsewhere").resolve())),
    )
    assert scan.pattern_counts == {"docs/**": 0}


def test_a_junction_no_pattern_reaches_is_not_an_escape(
    root: Path, tmp_path: Path
) -> None:
    write_files(tmp_path / "elsewhere", "secret.md")
    write_files(root, "src/a.py")
    make_junction(root / "docs", tmp_path / "elsewhere")

    scan = _scan(root, "src/*.py")

    assert scan.escapes == ()
    assert scan.pattern_counts == {"src/*.py": 1}


def test_a_junction_to_a_directory_inside_the_root_is_not_entered(root: Path) -> None:
    write_files(root, "real/a.md")
    make_junction(root / "alias", root / "real")

    scan = _scan(root, "**/*.md")

    assert scan.pattern_counts == {"**/*.md": 1}
    assert scan.escapes == ()


def test_a_junction_loop_back_to_the_root_ends(root: Path) -> None:
    write_files(root, "a.md")
    make_junction(root / "again", root)

    scan = _scan(root, "**/*.md")

    assert scan.pattern_counts == {"**/*.md": 1}


def test_a_file_symlink_that_leaves_the_root_is_an_escape_named_by_its_path(
    root: Path, tmp_path: Path
) -> None:
    write_files(tmp_path, "outside.md")
    write_files(root, "docs/ok.md")
    make_symlink(root / "docs" / "link.md", tmp_path / "outside.md")

    scan = _scan(root, "docs/*.md")

    assert scan.escapes == (
        LinkEscape("docs/link.md", str((tmp_path / "outside.md").resolve())),
    )
    assert scan.pattern_counts == {"docs/*.md": 1}


def test_a_file_symlink_inside_the_root_counts_as_its_target_once(root: Path) -> None:
    write_files(root, "docs/guide.md")
    make_symlink(root / "docs" / "alias.md", root / "docs" / "guide.md")

    scan = _scan(root, "docs/*.md")

    assert scan.pattern_counts == {"docs/*.md": 1}
    assert scan.escapes == ()


def test_an_unreadable_directory_is_an_error_naming_it(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refusing(path):
        raise PermissionError("denied")

    monkeypatch.setattr(os, "scandir", refusing)

    with pytest.raises(ProjectError, match="cannot be scanned"):
        _scan(root, "**")


def _listed(root: Path, *patterns: str) -> list[str]:
    return list_scope_files(root, RequestedScope(read=tuple(sorted(patterns))))


def test_the_files_a_scope_covers_are_listed_sorted_and_relative(root: Path) -> None:
    write_files(root, "src/b.py", "README.md", "src/a.py", "docs/x.md")

    assert _listed(root, "src/*.py", "README.md") == [
        "README.md",
        "src/a.py",
        "src/b.py",
    ]


def test_the_listing_leaves_out_always_denied_files(root: Path) -> None:
    write_files(root, "ok.txt", ".env", "keys/a.pem", ".git/config", ".jarvis.local/x")

    assert _listed(root, "**") == ["ok.txt"]


def test_the_listing_does_not_enter_a_directory_link_that_leaves_the_root(
    root: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    write_files(outside, "secret.txt")
    write_files(root, "a.txt")
    make_junction(root / "ext", outside)

    assert _listed(root, "**") == ["a.txt"]


def test_a_file_link_inside_the_root_is_listed_as_the_file_it_points_to(
    root: Path,
) -> None:
    write_files(root, "real.txt")
    make_symlink(root / "alias.txt", root / "real.txt")

    assert _listed(root, "**") == ["real.txt"]
