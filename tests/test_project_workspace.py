"""The project a standalone run is given with --workspace: loading it, reading
its approval, and what start-up says about it."""

from pathlib import Path

import pytest
from _project_support import VALID_ID, valid_manifest_text, write_project

from jarvis.project import (
    GrantState,
    GrantStore,
    ProjectContext,
    ProjectError,
    RequestedScope,
    new_record,
    save_grant_store,
)
from jarvis.project.grant_reading import GrantReading, read_project_grant
from jarvis.project.startup_report import approve_command, startup_report
from jarvis.project.workspace import load_workspace

APPROVED_AT = "2026-12-03T12:00:00+00:00"
SCOPE_TEXT = '\n[scope]\ntools = ["lookup"]\n'
SCOPE = RequestedScope(tools=("lookup",))


def _project(root: Path) -> ProjectContext:
    return load_workspace(str(root))


def _approve(grants_file: Path, root: Path, scope: RequestedScope = SCOPE) -> None:
    store = GrantStore().with_record(
        new_record(VALID_ID, root.resolve(), scope, APPROVED_AT)
    )
    save_grant_store(grants_file, store)


# --- load_workspace -----------------------------------------------------------


def test_a_valid_project_directory_gives_its_context(tmp_path: Path) -> None:
    write_project(tmp_path)

    project = load_workspace(str(tmp_path))

    assert project == ProjectContext(id=VALID_ID, name="Demo", root=tmp_path.resolve())


def test_a_missing_directory_is_refused_naming_it(tmp_path: Path) -> None:
    missing = tmp_path / "nowhere"

    with pytest.raises(ProjectError) as raised:
        load_workspace(str(missing))

    assert str(missing) in str(raised.value)
    assert "not an existing directory" in str(raised.value)


def test_a_directory_without_jarvis_local_is_refused_naming_it(
    tmp_path: Path,
) -> None:
    with pytest.raises(ProjectError) as raised:
        load_workspace(str(tmp_path))

    assert str(tmp_path / ".jarvis.local") in str(raised.value)
    assert "directory is missing" in str(raised.value)


def test_an_invalid_manifest_is_refused_naming_the_file_and_the_key(
    tmp_path: Path,
) -> None:
    local = tmp_path / ".jarvis.local"
    local.mkdir()
    (local / "project.toml").write_text('[project]\nid = "short"\n', encoding="utf-8")

    with pytest.raises(ProjectError) as raised:
        load_workspace(str(tmp_path))

    assert str(local / "project.toml") in str(raised.value)


def test_a_parent_directory_of_a_project_is_not_a_project(tmp_path: Path) -> None:
    write_project(tmp_path)
    inside = tmp_path / "src"
    inside.mkdir()

    with pytest.raises(ProjectError):
        load_workspace(str(inside))


def test_a_blank_argument_is_refused_rather_than_taken_as_the_working_directory() -> (
    None
):
    with pytest.raises(ProjectError, match="empty"):
        load_workspace("  ")


def test_the_error_is_one_line_even_when_the_file_names_a_key_with_a_newline(
    tmp_path: Path,
) -> None:
    local = tmp_path / ".jarvis.local"
    local.mkdir()
    (local / "project.toml").write_text(
        valid_manifest_text() + '\n"odd\\nkey" = 1\n', encoding="utf-8"
    )

    with pytest.raises(ProjectError) as raised:
        load_workspace(str(tmp_path))

    assert "\n" not in str(raised.value)


# --- read_project_grant -------------------------------------------------------


def test_a_project_nobody_approved_reads_as_not_approved(tmp_path: Path) -> None:
    write_project(tmp_path, SCOPE_TEXT)

    reading = read_project_grant(_project(tmp_path), tmp_path / "grants.json")

    assert reading.problem is None
    assert reading.grant is not None
    assert reading.grant.state is GrantState.NOT_APPROVED


def test_an_approved_project_reads_as_approved_with_its_tools(tmp_path: Path) -> None:
    write_project(tmp_path, SCOPE_TEXT)
    grants_file = tmp_path / "grants.json"
    _approve(grants_file, tmp_path)

    reading = read_project_grant(_project(tmp_path), grants_file)

    assert reading.grant is not None
    assert reading.grant.state is GrantState.APPROVED
    assert reading.grant.approved.tools == ("lookup",)


def test_a_request_edited_after_approval_reads_as_changed(tmp_path: Path) -> None:
    write_project(tmp_path, SCOPE_TEXT)
    grants_file = tmp_path / "grants.json"
    _approve(grants_file, tmp_path)
    project = _project(tmp_path)
    write_project(tmp_path, '\n[scope]\ntools = ["lookup", "other"]\n')

    reading = read_project_grant(project, grants_file)

    assert reading.grant is not None
    assert reading.grant.state is GrantState.CHANGED


def test_an_unreadable_grant_store_gives_no_grant_and_names_the_file(
    tmp_path: Path,
) -> None:
    write_project(tmp_path)
    grants_file = tmp_path / "grants.json"
    grants_file.write_text("{ not json", encoding="utf-8")

    reading = read_project_grant(_project(tmp_path), grants_file)

    assert reading.grant is None
    assert reading.problem is not None
    assert str(grants_file) in reading.problem


def test_a_project_file_that_vanished_gives_no_grant(tmp_path: Path) -> None:
    write_project(tmp_path)
    project = _project(tmp_path)
    (tmp_path / ".jarvis.local" / "project.toml").unlink()

    reading = read_project_grant(project, tmp_path / "grants.json")

    assert reading.grant is None
    assert reading.problem is not None


def test_a_project_file_that_now_has_another_id_gives_no_grant(
    tmp_path: Path,
) -> None:
    write_project(tmp_path)
    project = _project(tmp_path)
    other_id = "f" * 32
    (tmp_path / ".jarvis.local" / "project.toml").write_text(
        valid_manifest_text(other_id), encoding="utf-8"
    )

    reading = read_project_grant(project, tmp_path / "grants.json")

    assert reading.grant is None
    assert VALID_ID in (reading.problem or "")
    assert other_id in (reading.problem or "")


# --- startup_report -----------------------------------------------------------


def _reading(tmp_path: Path, state: GrantState) -> GrantReading:
    write_project(tmp_path, SCOPE_TEXT)
    grants_file = tmp_path / "grants.json"
    if state is GrantState.APPROVED:
        _approve(grants_file, tmp_path)
    if state is GrantState.CHANGED:
        _approve(grants_file, tmp_path, RequestedScope(tools=("old",)))
    if state is GrantState.MOVED:
        _approve(grants_file, tmp_path / "elsewhere")
    reading = read_project_grant(_project(tmp_path), grants_file)
    assert reading.grant is not None and reading.grant.state is state
    return reading


def test_the_summary_names_the_project_its_id_its_root_and_the_state(
    tmp_path: Path,
) -> None:
    project = ProjectContext(id=VALID_ID, name="Demo", root=tmp_path)

    report = startup_report(project, _reading(tmp_path, GrantState.APPROVED))

    assert report.summary == (
        f"Project 'Demo' (id {VALID_ID}) at {tmp_path}: grant approved"
    )
    assert report.warning is None


@pytest.mark.parametrize(
    ("state", "word"),
    [
        (GrantState.NOT_APPROVED, "not approved"),
        (GrantState.CHANGED, "changed since approval"),
        (GrantState.MOVED, "moved since approval"),
    ],
)
def test_a_project_without_an_approval_warns_with_state_root_and_command(
    tmp_path: Path, state: GrantState, word: str
) -> None:
    project = ProjectContext(id=VALID_ID, name="Demo", root=tmp_path)

    report = startup_report(project, _reading(tmp_path, state))

    assert f"grant {word}" in report.summary
    assert report.warning is not None
    assert f"({word})" in report.warning
    assert str(tmp_path) in report.warning
    assert f"python -m jarvis.project grant {tmp_path}" in report.warning


def test_an_unreadable_store_warns_with_the_problem_and_the_command(
    tmp_path: Path,
) -> None:
    project = ProjectContext(id=VALID_ID, name="Demo", root=tmp_path)

    report = startup_report(project, GrantReading(problem="grants.json: bad"))

    assert "grant unreadable" in report.summary
    assert report.warning is not None
    assert "grants.json: bad" in report.warning
    assert "python -m jarvis.project grant" in report.warning


def test_a_root_with_spaces_is_quoted_in_the_approve_command() -> None:
    project = ProjectContext(id=VALID_ID, name="Demo", root=Path("D:/my project"))

    assert approve_command(project) == (
        'python -m jarvis.project grant "' + str(Path("D:/my project")) + '"'
    )
