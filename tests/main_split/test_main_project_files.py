"""The project file tools exist only in a standalone `--workspace` run, and
there they follow the project's grant."""

from pathlib import Path

import pytest
from _project_support import VALID_ID, write_project
from _support_from_test_main import (
    _FakeBackend,
    _FakeCaptureInput,
    _FakeTtsOutput,
)

from jarvis.app import build_app
from jarvis.core.config import (
    PROJECT_FILES_TOOL_PROVIDER_NAME,
    JournalSettings,
    ProjectFilesSettings,
    Settings,
)
from jarvis.core.run_mode import RunMode
from jarvis.project import GrantStore, RequestedScope, new_record, save_grant_store
from jarvis.project.workspace import load_workspace

FILE_TOOLS = ["read_project_file", "search_project_files"]
SCOPE_TEXT = '\n[scope]\nread = ["**"]\n'


def _settings(tmp_path: Path, **overrides) -> Settings:
    return Settings(
        journal=JournalSettings(enabled=True, root=str(tmp_path / "journal")),
        config_dir=tmp_path / "app_home",
        **overrides,
    )


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    write_project(root, SCOPE_TEXT)
    (root / "notes.md").write_text("# Plan\nthe needle is here\n", encoding="utf-8")
    return root


def _app(tmp_path: Path, root: Path | None, **overrides):
    return build_app(
        _settings(tmp_path, **overrides.pop("settings", {})),
        backend=_FakeBackend(),
        tts_output=_FakeTtsOutput(),
        capture_input=_FakeCaptureInput(),
        project=None if root is None else load_workspace(str(root)),
        **overrides,
    )


def _file_tools(app) -> list[str]:
    return sorted(
        tool.name
        for tool in app.mcp_host.registry.all()
        if tool.provider == PROJECT_FILES_TOOL_PROVIDER_NAME
    )


def _approve(app, root: Path) -> None:
    store = GrantStore().with_record(
        new_record(
            VALID_ID,
            root.resolve(),
            RequestedScope(read=("**",)),
            "2026-12-07T12:00:00+00:00",
        )
    )
    save_grant_store(app.paths.project_grants_file, store)


def test_a_standalone_run_with_a_workspace_registers_both_tools(tmp_path):
    app = _app(tmp_path, _project(tmp_path))

    assert _file_tools(app) == FILE_TOOLS


def test_a_standalone_run_without_the_flag_registers_neither_tool(tmp_path):
    app = _app(tmp_path, None)

    assert _file_tools(app) == []


@pytest.mark.parametrize("mode", [RunMode.MCP, RunMode.PERSONAL_PROXY])
def test_the_mcp_and_proxy_runs_register_neither_tool(tmp_path, mode):
    app = _app(tmp_path, None, run_mode=mode)

    assert _file_tools(app) == []


async def test_the_dispatcher_of_an_approved_project_runs_search_and_read(tmp_path):
    root = _project(tmp_path)
    app = _app(tmp_path, root)
    _approve(app, root)
    await app.project_access.begin_turn()

    found = await app.mcp_host.dispatcher.dispatch(
        "search_project_files", {"query": "needle"}
    )
    read = await app.mcp_host.dispatcher.dispatch(
        "read_project_file", {"path": "notes.md"}
    )

    assert found.ok
    assert found.structured_content["hits"][0]["path"] == "notes.md"
    assert read.ok
    assert read.content == "# Plan\nthe needle is here"


async def test_the_dispatcher_of_an_unapproved_project_refuses_both_tools(tmp_path):
    root = _project(tmp_path)
    app = _app(tmp_path, root)
    await app.project_access.begin_turn()

    results = [
        await app.mcp_host.dispatcher.dispatch(name, {"query": "x", "path": "x"})
        for name in FILE_TOOLS
    ]

    assert [result.ok for result in results] == [False, False]
    assert {result.error for result in results} == {
        "Tool not granted for this project: 'read_project_file'",
        "Tool not granted for this project: 'search_project_files'",
    }


async def test_the_limits_of_the_config_reach_the_tools(tmp_path):
    root = _project(tmp_path)
    app = _app(
        tmp_path,
        root,
        settings={"project_files": ProjectFilesSettings(max_read_chars=8)},
    )
    _approve(app, root)
    await app.project_access.begin_turn()

    read = await app.mcp_host.dispatcher.dispatch(
        "read_project_file", {"path": "notes.md"}
    )

    assert read.ok
    assert read.content.startswith("# Plan")
    assert read.structured_content["next_line"] == 2
