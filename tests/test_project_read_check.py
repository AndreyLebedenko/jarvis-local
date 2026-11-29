import os
from pathlib import Path

import pytest
from _project_support import (
    VALID_ID,
    make_junction,
    make_symlink,
    write_files,
)

from jarvis.project import (
    EffectiveGrant,
    GrantStore,
    ProjectManifest,
    ReadRefusal,
    RequestedScope,
    effective_grant,
    may_read,
    new_record,
)

APPROVED_AT = "2026-11-29T12:00:00+00:00"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    project.mkdir()
    return project.resolve()


def _grant(root: Path, *patterns: str) -> EffectiveGrant:
    scope = RequestedScope(read=tuple(sorted(patterns)))
    manifest = ProjectManifest(
        root=root, id=VALID_ID, name="Demo", requested_scope=scope
    )
    store = GrantStore().with_record(new_record(VALID_ID, root, scope, APPROVED_AT))
    return effective_grant(manifest, store)


def test_a_matching_regular_file_is_allowed_and_resolved(root: Path) -> None:
    write_files(root, "docs/guide.md")

    decision = may_read(_grant(root, "docs/*.md"), root / "docs" / "guide.md")

    assert decision.allowed
    assert bool(decision)
    assert decision.refusal is None
    assert decision.resolved == root / "docs" / "guide.md"


def test_a_relative_path_is_relative_to_the_project_root(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_files(root, "docs/guide.md")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    write_files(elsewhere, "docs/guide.md")
    monkeypatch.chdir(elsewhere)

    decision = may_read(_grant(root, "docs/*.md"), "docs/guide.md")

    assert decision.resolved == root / "docs" / "guide.md"


def test_a_file_the_patterns_do_not_match_is_refused_naming_path_and_reason(
    root: Path,
) -> None:
    write_files(root, "src/main.py")
    target = root / "src" / "main.py"

    decision = may_read(_grant(root, "docs/*.md"), target)

    assert not decision.allowed
    assert not decision
    assert decision.refusal is ReadRefusal.NOT_MATCHED
    assert str(target) in decision.message
    assert "src/main.py" in decision.message
    assert "no approved pattern" in decision.message


def test_a_new_file_that_matches_is_covered_without_a_new_approval(
    root: Path,
) -> None:
    grant = _grant(root, "docs/*.md")
    write_files(root, "docs/added-later.md")

    assert may_read(grant, root / "docs" / "added-later.md")


@pytest.mark.parametrize(
    "relative",
    [".env", ".git/config", ".jarvis.local/project.toml", "keys/server.pem"],
)
def test_an_always_denied_file_is_refused_even_when_a_pattern_matches(
    root: Path, relative: str
) -> None:
    write_files(root, relative)

    decision = may_read(_grant(root, "**"), root / relative)

    assert decision.refusal is ReadRefusal.ALWAYS_DENIED
    assert relative in decision.message
    assert "always-denied" in decision.message


def test_a_directory_is_refused_as_not_a_file(root: Path) -> None:
    write_files(root, "docs/guide.md")

    decision = may_read(_grant(root, "**"), root / "docs")

    assert decision.refusal is ReadRefusal.NOT_A_FILE
    assert "directory" in decision.message
    assert str(root / "docs") in decision.message


def test_the_root_itself_is_refused_as_a_directory(root: Path) -> None:
    decision = may_read(_grant(root, "**"), root)

    assert decision.refusal is ReadRefusal.NOT_A_FILE


def test_a_missing_file_is_refused_naming_it(root: Path) -> None:
    decision = may_read(_grant(root, "**"), root / "absent.md")

    assert decision.refusal is ReadRefusal.NOT_A_FILE
    assert "does not exist" in decision.message
    assert "absent.md" in decision.message


def test_a_path_outside_the_root_is_refused(root: Path, tmp_path: Path) -> None:
    write_files(tmp_path, "outside.md")
    outside = tmp_path / "outside.md"

    decision = may_read(_grant(root, "**"), outside)

    assert decision.refusal is ReadRefusal.OUTSIDE_ROOT
    assert str(outside) in decision.message


def test_dotdot_out_of_the_root_is_refused(root: Path, tmp_path: Path) -> None:
    write_files(tmp_path, "outside.md")

    decision = may_read(_grant(root, "**"), "../outside.md")

    assert decision.refusal is ReadRefusal.OUTSIDE_ROOT


def test_a_sibling_with_the_root_name_as_prefix_is_outside(
    root: Path, tmp_path: Path
) -> None:
    sibling = tmp_path / "project-private"
    write_files(sibling, "secret.md")

    decision = may_read(_grant(root, "**"), sibling / "secret.md")

    assert decision.refusal is ReadRefusal.OUTSIDE_ROOT


def test_a_symlink_that_leaves_the_root_is_refused_naming_link_and_target(
    root: Path, tmp_path: Path
) -> None:
    write_files(tmp_path, "outside.md")
    make_symlink(root / "link.md", tmp_path / "outside.md")

    decision = may_read(_grant(root, "**"), root / "link.md")

    assert decision.refusal is ReadRefusal.OUTSIDE_ROOT
    assert str(root / "link.md") in decision.message
    assert str(tmp_path / "outside.md") in decision.message


def test_a_symlinked_directory_that_leaves_the_root_is_refused(
    root: Path, tmp_path: Path
) -> None:
    write_files(tmp_path / "elsewhere", "secret.md")
    make_symlink(root / "docs", tmp_path / "elsewhere")

    decision = may_read(_grant(root, "docs/**"), root / "docs" / "secret.md")

    assert decision.refusal is ReadRefusal.OUTSIDE_ROOT


def test_a_junction_that_leaves_the_root_is_refused(root: Path, tmp_path: Path) -> None:
    write_files(tmp_path / "elsewhere", "secret.md")
    make_junction(root / "docs", tmp_path / "elsewhere")

    decision = may_read(_grant(root, "docs/**"), root / "docs" / "secret.md")

    assert decision.refusal is ReadRefusal.OUTSIDE_ROOT
    assert str(tmp_path / "elsewhere" / "secret.md") in decision.message


def test_a_link_added_after_the_approval_is_refused_when_read(
    root: Path, tmp_path: Path
) -> None:
    grant = _grant(root, "docs/**")
    write_files(tmp_path / "elsewhere", "secret.md")
    (root / "docs").mkdir()
    make_symlink(root / "docs" / "late.md", tmp_path / "elsewhere" / "secret.md")

    assert may_read(grant, root / "docs" / "late.md").refusal is (
        ReadRefusal.OUTSIDE_ROOT
    )


def test_a_symlink_to_a_denied_file_inside_the_root_is_judged_by_its_target(
    root: Path,
) -> None:
    write_files(root, ".env")
    make_symlink(root / "innocent.md", root / ".env")

    decision = may_read(_grant(root, "*.md"), root / "innocent.md")

    assert decision.refusal is ReadRefusal.ALWAYS_DENIED


def test_a_symlink_inside_the_root_is_matched_by_the_path_it_points_to(
    root: Path,
) -> None:
    write_files(root, "src/main.py")
    make_symlink(root / "docs.md", root / "src" / "main.py")

    decision = may_read(_grant(root, "*.md"), root / "docs.md")

    assert decision.refusal is ReadRefusal.NOT_MATCHED
    assert decision.resolved is None
    assert "src/main.py" in decision.message


def test_a_symlink_inside_the_root_to_a_matching_file_is_allowed(root: Path) -> None:
    write_files(root, "docs/guide.md")
    make_symlink(root / "alias.txt", root / "docs" / "guide.md")

    decision = may_read(_grant(root, "docs/*.md"), root / "alias.txt")

    assert decision.allowed
    assert decision.resolved == root / "docs" / "guide.md"


def test_a_symlink_loop_is_refused_not_raised(root: Path) -> None:
    make_symlink(root / "a", root / "b")
    make_symlink(root / "b", root / "a")

    decision = may_read(_grant(root, "**"), root / "a")

    assert not decision.allowed


def test_path_case_does_not_defeat_the_deny_list_or_the_patterns(root: Path) -> None:
    write_files(root, "Docs/Guide.MD", ".ENV")
    grant = _grant(root, "docs/*.md", "**")

    assert may_read(grant, root / "docs" / "guide.md").allowed
    assert may_read(grant, root / ".env").refusal is ReadRefusal.ALWAYS_DENIED


@pytest.mark.parametrize("state", ["not_approved", "changed", "moved"])
def test_nothing_is_readable_unless_the_grant_is_approved(
    root: Path, tmp_path: Path, state: str
) -> None:
    write_files(root, "docs/guide.md")
    manifest = ProjectManifest(
        root=root,
        id=VALID_ID,
        name="Demo",
        requested_scope=RequestedScope(read=("docs/*.md", "extra.md")),
    )
    approved = RequestedScope(read=("docs/*.md",))
    records = {
        "not_approved": GrantStore(),
        "changed": GrantStore().with_record(
            new_record(VALID_ID, root, approved, APPROVED_AT)
        ),
        "moved": GrantStore().with_record(
            new_record(
                VALID_ID,
                tmp_path / "elsewhere",
                manifest.requested_scope,
                APPROVED_AT,
            )
        ),
    }

    grant = effective_grant(manifest, records[state])
    decision = may_read(grant, root / "docs" / "guide.md")

    assert decision.refusal is ReadRefusal.NOT_APPROVED
    assert str(root / "docs" / "guide.md") in decision.message
    assert grant.state.value in decision.message


@pytest.mark.skipif(os.name != "nt", reason="Windows path spellings")
@pytest.mark.parametrize(
    "spelling", ["server.pem.", "server.pem ", "server.pem::$DATA"]
)
def test_windows_spellings_of_a_denied_file_do_not_slip_past_the_name_test(
    root: Path, spelling: str
) -> None:
    write_files(root, "server.pem")

    decision = may_read(_grant(root, "**"), spelling)

    assert decision.refusal is ReadRefusal.ALWAYS_DENIED
