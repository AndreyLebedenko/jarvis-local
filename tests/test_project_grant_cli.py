import io
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from _project_support import (
    VALID_ID,
    make_junction,
    write_files,
    write_manifest_text,
    write_project,
)

from jarvis.core.config import ConfigError, Settings
from jarvis.project import (
    RequestedScope,
    effective_grant,
    load_grant_store,
    load_project,
)
from jarvis.project import __main__ as project_main
from jarvis.project.__main__ import main

SCOPE = (
    '[scope]\nread = ["docs/*.md", "README.md", "src/**/*.py"]\n'
    'tools = ["read_history", "search_history"]\n'
)
NOW = datetime(2026, 11, 29, 12, 0, 0, 345, tzinfo=UTC)


@dataclass
class Run:
    code: int
    out: str
    err: str


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    write_project(root, SCOPE)
    write_files(root, "README.md", "docs/a.md", "docs/b.md", "src/x/main.py", ".env")
    return root.resolve()


@pytest.fixture
def grants_file(tmp_path: Path) -> Path:
    return tmp_path / "app-home" / "project_grants.json"


def _run(
    grants_file: Path, *argv: str, answer: str | None = "yes\n", now=lambda: NOW
) -> Run:
    out, err = io.StringIO(), io.StringIO()
    code = main(
        list(argv),
        stdin=io.StringIO("" if answer is None else answer),
        stdout=out,
        stderr=err,
        grants_file=grants_file,
        now=now,
    )
    return Run(code, out.getvalue(), err.getvalue())


def _grant(grants_file: Path, project: Path, answer: str | None = "yes\n") -> Run:
    return _run(grants_file, "grant", str(project), answer=answer)


def _state(grants_file: Path, project: Path):
    manifest = load_project(project)
    return effective_grant(manifest, load_grant_store(grants_file)).state.name


def test_grant_shows_the_scope_before_asking(project: Path, grants_file: Path) -> None:
    run = _grant(grants_file, project, answer=None)

    assert "Project: Demo" in run.out
    assert f"Id: {VALID_ID}" in run.out
    assert f"Root: {project}" in run.out
    assert "docs/*.md: 2 files now" in run.out
    assert "README.md: 1 file now" in run.out
    assert "src/**/*.py: 1 file now" in run.out
    assert "Tools: read_history, search_history" in run.out
    assert "Type 'yes'" in run.out


def test_grant_lists_the_files_the_deny_list_removes(
    project: Path, grants_file: Path
) -> None:
    write_manifest_text(project, "")
    write_project(project, '[scope]\nread = ["**"]\n')

    run = _grant(grants_file, project, answer=None)

    assert "Excluded by the always-deny list: 2 files" in run.out
    assert "  .env" in run.out
    assert "  .jarvis.local/project.toml" in run.out


def test_grant_lists_at_most_twenty_excluded_files_and_counts_the_rest(
    project: Path, grants_file: Path
) -> None:
    write_project(project, '[scope]\nread = ["**"]\n')
    write_files(project, *(f"secrets/.env{index:02d}" for index in range(25)))

    run = _grant(grants_file, project, answer=None)

    assert "Excluded by the always-deny list: 27 files" in run.out
    listed = run.out.split("Excluded by the always-deny list: 27 files\n")[1]
    listed_paths = listed.split("  ... and 7 more")[0].splitlines()
    assert len(listed_paths) == 20
    assert "  ... and 7 more" in run.out


def test_a_typed_yes_stores_the_approval_and_exits_zero(
    project: Path, grants_file: Path
) -> None:
    run = _grant(grants_file, project)

    record = load_grant_store(grants_file).get(VALID_ID)
    assert run.code == 0
    assert record is not None
    assert record.root == project
    assert record.approved == load_project(project).requested_scope
    assert record.approved_at == "2026-11-29T12:00:00+00:00"
    assert _state(grants_file, project) == "APPROVED"
    assert str(grants_file) in run.out


@pytest.mark.parametrize("answer", ["  yes  \n", "yes", "yes\r\n"])
def test_yes_is_accepted_with_surrounding_whitespace_or_without_newline(
    project: Path, grants_file: Path, answer: str
) -> None:
    assert _grant(grants_file, project, answer=answer).code == 0
    assert _state(grants_file, project) == "APPROVED"


@pytest.mark.parametrize(
    "answer",
    ["no\n", "y\n", "Yes\n", "YES\n", "yes please\n", "\n", "yesyes\n", "ye\n", None],
)
def test_anything_but_yes_stores_nothing_and_exits_two(
    project: Path, grants_file: Path, answer: str | None
) -> None:
    run = _grant(grants_file, project, answer=answer)

    assert run.code == 2
    assert "Not approved" in run.out
    assert not grants_file.exists()


def test_a_declined_re_approval_keeps_the_previous_approval(
    project: Path, grants_file: Path
) -> None:
    _grant(grants_file, project)
    before = grants_file.read_bytes()
    write_project(project, '[scope]\nread = ["README.md"]\n')

    run = _grant(grants_file, project, answer="no\n")

    assert run.code == 2
    assert grants_file.read_bytes() == before


def test_there_is_no_flag_that_skips_the_question(
    project: Path, grants_file: Path
) -> None:
    for flag in ("--yes", "-y", "--force", "--no-input"):
        with pytest.raises(SystemExit) as raised:
            _run(grants_file, "grant", str(project), flag)
        assert raised.value.code == 2

    assert not grants_file.exists()


def test_grant_refuses_a_link_that_escapes_and_names_each_path(
    project: Path, tmp_path: Path, grants_file: Path
) -> None:
    write_project(project, '[scope]\nread = ["docs/**", "src/**/*.py"]\n')
    write_files(tmp_path / "outside-a", "secret.md")
    write_files(tmp_path / "outside-b", "secret.md")
    make_junction(project / "docs" / "linked-a", tmp_path / "outside-a")
    make_junction(project / "src" / "linked-b", tmp_path / "outside-b")

    run = _grant(grants_file, project)

    assert run.code == 1
    assert "docs/linked-a" in run.err
    assert str((tmp_path / "outside-a").resolve()) in run.err
    assert "src/linked-b" in run.err
    assert str((tmp_path / "outside-b").resolve()) in run.err
    assert "Type 'yes'" not in run.out
    assert not grants_file.exists()


def test_an_escaping_link_blocks_re_approval_and_keeps_the_old_record(
    project: Path, tmp_path: Path, grants_file: Path
) -> None:
    _grant(grants_file, project)
    before = grants_file.read_bytes()
    write_project(project, '[scope]\nread = ["docs/**"]\n')
    write_files(tmp_path / "outside", "secret.md")
    make_junction(project / "docs" / "linked", tmp_path / "outside")

    run = _grant(grants_file, project)

    assert run.code == 1
    assert grants_file.read_bytes() == before


def test_a_link_no_pattern_reaches_does_not_block_the_grant(
    project: Path, tmp_path: Path, grants_file: Path
) -> None:
    write_files(tmp_path / "outside", "secret.md")
    make_junction(project / "unrelated", tmp_path / "outside")

    assert _grant(grants_file, project).code == 0


def test_grant_reports_what_changed_against_the_previous_approval(
    project: Path, grants_file: Path
) -> None:
    _grant(grants_file, project)
    write_project(
        project,
        '[scope]\nread = ["README.md", "docs/*.md", "extra/**"]\n'
        'tools = ["read_history", "remember"]\n',
    )

    run = _grant(grants_file, project, answer=None)

    assert "Previous approval: 2026-11-29T12:00:00+00:00" in run.out
    assert "read pattern added: extra/**" in run.out
    assert "read pattern removed: src/**/*.py" in run.out
    assert "tool added: remember" in run.out
    assert "tool removed: search_history" in run.out


def test_grant_reports_an_unchanged_request(project: Path, grants_file: Path) -> None:
    _grant(grants_file, project)

    run = _grant(grants_file, project, answer=None)

    assert "the request and the root are unchanged" in run.out


def test_grant_reports_a_moved_project(
    project: Path, tmp_path: Path, grants_file: Path
) -> None:
    _grant(grants_file, project)
    moved = tmp_path / "moved"
    shutil.move(project, moved)

    run = _grant(grants_file, moved, answer=None)

    assert f"approved at {project}, now at {moved.resolve()}" in run.out


def test_a_second_approval_replaces_the_first_and_keeps_other_projects(
    project: Path, tmp_path: Path, grants_file: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    write_manifest_text(
        other, '[project]\nid = "fedcba9876543210fedcba9876543210"\nname = "O"\n'
    )
    _grant(grants_file, other)
    _grant(grants_file, project)
    write_project(project, '[scope]\nread = ["README.md"]\n')

    assert _grant(grants_file, project).code == 0

    store = load_grant_store(grants_file)
    assert set(store.records) == {VALID_ID, "fedcba9876543210fedcba9876543210"}
    assert store.records[VALID_ID].approved == RequestedScope(read=("README.md",))


def test_a_project_requesting_nothing_can_be_approved(
    tmp_path: Path, grants_file: Path
) -> None:
    write_project(tmp_path)

    run = _grant(grants_file, tmp_path)

    assert run.code == 0
    assert "Read patterns: none" in run.out
    assert "Tools: none" in run.out


def test_grant_on_an_invalid_project_exits_one_naming_the_file(
    tmp_path: Path, grants_file: Path
) -> None:
    write_project(tmp_path, '[scope]\nread = ["../x"]\n')

    run = _grant(grants_file, tmp_path)

    assert run.code == 1
    assert "project.toml" in run.err
    assert "scope.read[0]" in run.err
    assert not grants_file.exists()


def test_grant_on_a_directory_that_is_not_a_project_exits_one(
    tmp_path: Path, grants_file: Path
) -> None:
    run = _grant(grants_file, tmp_path)

    assert run.code == 1
    assert ".jarvis.local" in run.err


def test_grant_with_an_invalid_store_exits_one_naming_it_and_leaves_it(
    project: Path, grants_file: Path
) -> None:
    grants_file.parent.mkdir(parents=True)
    grants_file.write_text("not json", encoding="utf-8")

    run = _grant(grants_file, project)

    assert run.code == 1
    assert "project_grants.json: invalid grant store" in run.err
    assert grants_file.read_text(encoding="utf-8") == "not json"


def test_revoke_removes_only_this_projects_record(
    project: Path, tmp_path: Path, grants_file: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    write_manifest_text(
        other, '[project]\nid = "fedcba9876543210fedcba9876543210"\nname = "O"\n'
    )
    _grant(grants_file, other)
    _grant(grants_file, project)

    run = _run(grants_file, "revoke", str(project))

    assert run.code == 0
    assert "Revoked" in run.out
    assert set(load_grant_store(grants_file).records) == {
        "fedcba9876543210fedcba9876543210"
    }
    assert _state(grants_file, project) == "NOT_APPROVED"


def test_revoke_without_a_record_says_so_and_exits_zero(
    project: Path, grants_file: Path
) -> None:
    run = _run(grants_file, "revoke", str(project))

    assert run.code == 0
    assert "No approval was stored" in run.out
    assert not grants_file.exists()


def test_revoke_with_an_invalid_store_exits_one(
    project: Path, grants_file: Path
) -> None:
    grants_file.parent.mkdir(parents=True)
    grants_file.write_text("[]", encoding="utf-8")

    run = _run(grants_file, "revoke", str(project))

    assert run.code == 1
    assert "project_grants.json" in run.err
    assert grants_file.read_text(encoding="utf-8") == "[]"


def test_status_of_an_unapproved_project(project: Path, grants_file: Path) -> None:
    run = _run(grants_file, "status", str(project))

    assert run.code == 0
    assert "State: NOT_APPROVED" in run.out
    assert "no approval is stored for this project id" in run.out
    assert f"Id: {VALID_ID}" in run.out


def test_status_of_an_approved_project_lists_the_approved_scope(
    project: Path, grants_file: Path
) -> None:
    _grant(grants_file, project)

    run = _run(grants_file, "status", str(project))

    assert run.code == 0
    assert "State: APPROVED" in run.out
    assert "Approved: 2026-11-29T12:00:00+00:00" in run.out
    assert "Read patterns: README.md, docs/*.md, src/**/*.py" in run.out
    assert "Tools: read_history, search_history" in run.out


def test_status_of_a_changed_request_says_what_differs(
    project: Path, grants_file: Path
) -> None:
    _grant(grants_file, project)
    write_project(project, '[scope]\nread = ["README.md"]\n')

    run = _run(grants_file, "status", str(project))

    assert run.code == 0
    assert "State: CHANGED" in run.out
    assert "read pattern removed: docs/*.md" in run.out
    assert "tool removed: read_history" in run.out


def test_status_of_a_moved_project_names_both_roots(
    project: Path, tmp_path: Path, grants_file: Path
) -> None:
    _grant(grants_file, project)
    moved = tmp_path / "moved"
    shutil.move(project, moved)

    run = _run(grants_file, "status", str(moved))

    assert run.code == 0
    assert "State: MOVED" in run.out
    assert f"approved at {project}, now at {moved.resolve()}" in run.out


def test_status_with_an_invalid_store_exits_one(
    project: Path, grants_file: Path
) -> None:
    grants_file.parent.mkdir(parents=True)
    grants_file.write_text("{", encoding="utf-8")

    run = _run(grants_file, "status", str(project))

    assert run.code == 1
    assert "project_grants.json" in run.err


def test_the_default_store_is_the_one_runtime_paths_names_for_the_default_config(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "configured-home"
    calls: list[str] = []

    def fake_load_settings() -> Settings:
        calls.append("load_settings")
        return Settings(config_dir=home)

    monkeypatch.setattr(project_main, "load_settings", fake_load_settings)
    out = io.StringIO()

    code = main(
        ["grant", str(project)],
        stdin=io.StringIO("yes\n"),
        stdout=out,
        stderr=io.StringIO(),
    )

    assert code == 0
    assert calls == ["load_settings"]
    assert (home / "project_grants.json").is_file()


def test_an_unusable_config_is_an_error_not_a_guess(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> Settings:
        raise ConfigError("bad config")

    monkeypatch.setattr(project_main, "load_settings", broken)
    err = io.StringIO()

    code = main(
        ["status", str(project)],
        stdin=io.StringIO(),
        stdout=io.StringIO(),
        stderr=err,
    )

    assert code == 1
    assert "bad config" in err.getvalue()


def test_init_needs_no_config_and_no_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden() -> Settings:
        raise AssertionError("init must not load the settings")

    monkeypatch.setattr(project_main, "load_settings", forbidden)
    target = tmp_path / "fresh"
    target.mkdir()

    assert main(["init", str(target)], stdout=io.StringIO()) == 0
