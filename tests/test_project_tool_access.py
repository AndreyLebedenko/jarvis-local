"""Inside a project an MCP tool is offered and admitted only if it is globally
enabled AND granted to the project; builtin tools stay as configured."""

import logging
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

from _project_support import VALID_ID, write_project

from jarvis.core.bus import EventBus
from jarvis.core.config import DataBoundary, GenerationOptions
from jarvis.dialog.thinking_mode import ReasoningLevel
from jarvis.dialog.tool_presentation import NativeToolPresentation, ToolAwareDialog
from jarvis.project import (
    GrantStore,
    RequestedScope,
    new_record,
    save_grant_store,
)
from jarvis.project.grant_reading import GrantReading
from jarvis.project.workspace import load_workspace
from jarvis.tools.interception import ToolCallFinished, ToolDispatcher
from jarvis.tools.mcp_client import ToolCallResult
from jarvis.tools.project_access import ProjectToolAccess
from jarvis.tools.registry import RegisteredTool, ToolRegistry
from jarvis.ui.contract import SystemEvent
from jarvis.ui.text import ui_text

APPROVED_AT = "2026-12-03T12:00:00+00:00"
NO_OPTIONS = GenerationOptions()


def _mcp(name: str, *, enabled: bool = True, **extra) -> RegisteredTool:
    return RegisteredTool(
        name=name,
        description="",
        schema={},
        provider="search",
        data_boundary=DataBoundary.LOCAL,
        enabled=enabled,
        **extra,
    )


def _builtin(name: str) -> RegisteredTool:
    return RegisteredTool(
        name=name,
        description="",
        schema={},
        provider="builtin",
        provider_kind="builtin",
        data_boundary=DataBoundary.LOCAL,
    )


def _registry(*tools: RegisteredTool) -> ToolRegistry:
    registry = ToolRegistry()
    for provider in {tool.provider for tool in tools}:
        registry.set_provider_tools(
            provider, [tool for tool in tools if tool.provider == provider]
        )
    return registry


class _Project:
    """A real project directory, with a real grant store file that a test
    changes between turns the way `python -m jarvis.project grant` would."""

    def __init__(self, tmp_path: Path, requested_tools: Sequence[str]) -> None:
        self.grants_file = tmp_path / "grants.json"
        self.requested = tuple(sorted(requested_tools))
        tools = ", ".join(f'"{name}"' for name in requested_tools)
        write_project(tmp_path, f"\n[scope]\ntools = [{tools}]\n")
        self.context = load_workspace(str(tmp_path))
        self.access = ProjectToolAccess(self.context, self.grants_file)

    def approve(self) -> None:
        """Approves exactly what the project requests, as the grant command
        does: an approval answers the whole request."""
        store = GrantStore().with_record(
            new_record(
                VALID_ID,
                self.context.root,
                RequestedScope(tools=self.requested),
                APPROVED_AT,
            )
        )
        save_grant_store(self.grants_file, store)

    def revoke(self) -> None:
        self.grants_file.unlink()


class _RecordingClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def call_tool(self, name, arguments):
        self.calls.append(name)
        return ToolCallResult(content="ok")


class _Rig:
    def __init__(self, registry: ToolRegistry, access) -> None:
        self.bus = EventBus()
        self.client = _RecordingClient()
        self.finished: list[ToolCallFinished] = []
        self.events: list[SystemEvent] = []
        self.bus.subscribe(ToolCallFinished, self._finished)
        self.bus.subscribe(SystemEvent, self._event)
        self.registry = registry
        self.dispatcher = ToolDispatcher(
            self.bus,
            registry,
            lambda provider: self.client,
            lambda provider: True,
            lambda provider: None,
            tool_access=access,
        )

    async def _finished(self, event: ToolCallFinished) -> None:
        self.finished.append(event)

    async def _event(self, event: SystemEvent) -> None:
        self.events.append(event)


class _OfferedToolsBackend:
    """Answers with plain text and remembers which tools each turn was offered."""

    def __init__(self) -> None:
        self.offered: list[list[str]] = []

    async def chat(self, messages, images_b64=None, reasoning_level=None, *, options):
        raise AssertionError("tools were offered, the legacy path must not run")

    async def iter_chat(
        self,
        messages,
        images_b64=None,
        reasoning_level: ReasoningLevel = ReasoningLevel.OFF,
        tools=None,
        *,
        options,
    ) -> AsyncIterator[dict[str, object]]:
        self.offered.append(sorted(tool["function"]["name"] for tool in tools or []))
        yield {"message": {"content": "done"}, "done": True}


class _LegacyCountingBackend(_OfferedToolsBackend):
    def __init__(self) -> None:
        super().__init__()
        self.legacy_turns = 0

    async def chat(self, messages, images_b64=None, reasoning_level=None, *, options):
        self.legacy_turns += 1
        return None


def _dialog(registry: ToolRegistry, access, backend) -> ToolAwareDialog:
    return ToolAwareDialog(
        backend,
        EventBus(),
        registry,
        dispatcher=None,
        presentation=NativeToolPresentation(),
        max_tool_calls_per_turn=3,
        tool_access=access,
    )


async def _offered_in_a_turn(dialog: ToolAwareDialog, backend) -> list[str]:
    await dialog.chat([{"role": "user", "content": "hi"}], options=NO_OPTIONS)
    return backend.offered[-1]


# --- the rule ---------------------------------------------------------------


async def test_no_grant_read_yet_permits_no_mcp_tool_but_every_builtin(
    tmp_path: Path,
) -> None:
    access = _Project(tmp_path, ["lookup"]).access

    assert not access.permits(_mcp("lookup"))
    assert access.permits(_builtin("remember"))


async def test_an_approved_tool_is_permitted_and_one_outside_the_scope_is_not(
    tmp_path: Path,
) -> None:
    project = _Project(tmp_path, ["lookup"])
    project.approve()

    await project.access.begin_turn()

    assert project.access.permits(_mcp("lookup"))
    assert not project.access.permits(_mcp("never_requested"))
    assert project.access.permits(_builtin("remember"))


async def test_the_grant_matches_the_public_name_not_the_upstream_name(
    tmp_path: Path,
) -> None:
    project = _Project(tmp_path, ["public_name"])
    project.approve()
    await project.access.begin_turn()
    renamed = _mcp("public_name", upstream_name="upstream_name")
    swapped = _mcp("other_public", upstream_name="public_name")

    assert project.access.permits(renamed)
    assert not project.access.permits(swapped)


async def test_a_project_that_is_not_approved_permits_no_mcp_tool(
    tmp_path: Path,
) -> None:
    project = _Project(tmp_path, ["lookup"])

    await project.access.begin_turn()

    assert not project.access.permits(_mcp("lookup"))
    assert project.access.permits(_builtin("remember"))


async def test_an_unreadable_store_permits_no_mcp_tool_and_is_logged(
    tmp_path: Path, caplog
) -> None:
    project = _Project(tmp_path, ["lookup"])
    project.approve()
    await project.access.begin_turn()
    project.grants_file.write_text("{ not json", encoding="utf-8")
    caplog.clear()

    with caplog.at_level(logging.WARNING, logger="jarvis.tools.project_access"):
        await project.access.begin_turn()

    assert not project.access.permits(_mcp("lookup"))
    records = [r for r in caplog.records if r.name == "jarvis.tools.project_access"]
    assert [r.levelno for r in records] == [logging.WARNING]
    assert str(project.grants_file) in records[0].getMessage()


async def test_a_reader_that_crashes_takes_access_away_and_is_logged(
    tmp_path: Path, caplog
) -> None:
    project = _Project(tmp_path, ["lookup"])
    project.approve()
    await project.access.begin_turn()

    def crashing(project_context, grants_file) -> GrantReading:
        raise RuntimeError("disk gone")

    crashed = ProjectToolAccess(project.context, project.grants_file, crashing)
    with caplog.at_level(logging.ERROR, logger="jarvis.tools.project_access"):
        reading = await crashed.refresh()

    assert reading.grant is None
    assert not crashed.permits(_mcp("lookup"))
    assert "disk gone" in caplog.text


# --- what the model is offered ----------------------------------------------


async def test_the_model_is_offered_only_granted_enabled_mcp_tools_and_all_builtins(
    tmp_path: Path,
) -> None:
    project = _Project(tmp_path, ["granted", "granted_but_off"])
    project.approve()
    registry = _registry(
        _mcp("granted"),
        _mcp("granted_but_off", enabled=False),
        _mcp("not_granted"),
        _builtin("remember"),
    )
    backend = _OfferedToolsBackend()
    dialog = _dialog(registry, project.access, backend)

    assert await _offered_in_a_turn(dialog, backend) == ["granted", "remember"]


async def test_an_unapproved_project_is_offered_no_mcp_tool(tmp_path: Path) -> None:
    project = _Project(tmp_path, ["lookup"])
    registry = _registry(_mcp("lookup"), _builtin("remember"))
    backend = _OfferedToolsBackend()
    dialog = _dialog(registry, project.access, backend)

    assert await _offered_in_a_turn(dialog, backend) == ["remember"]


async def test_with_no_tool_left_the_turn_takes_the_plain_dialog_path(
    tmp_path: Path,
) -> None:
    project = _Project(tmp_path, ["lookup"])
    backend = _LegacyCountingBackend()
    dialog = _dialog(_registry(_mcp("lookup")), project.access, backend)

    await dialog.chat([{"role": "user", "content": "hi"}], options=NO_OPTIONS)

    assert backend.legacy_turns == 1
    assert backend.offered == []


async def test_a_grant_or_revoke_between_turns_applies_to_the_next_turn(
    tmp_path: Path,
) -> None:
    project = _Project(tmp_path, ["lookup"])
    registry = _registry(_mcp("lookup"), _builtin("remember"))
    backend = _OfferedToolsBackend()
    dialog = _dialog(registry, project.access, backend)

    first = await _offered_in_a_turn(dialog, backend)
    project.approve()
    second = await _offered_in_a_turn(dialog, backend)
    project.revoke()
    third = await _offered_in_a_turn(dialog, backend)

    assert (first, second, third) == (
        ["remember"],
        ["lookup", "remember"],
        ["remember"],
    )


async def test_without_a_project_every_enabled_tool_is_offered() -> None:
    registry = _registry(_mcp("lookup"), _mcp("off", enabled=False))
    backend = _OfferedToolsBackend()
    dialog = _dialog(registry, None, backend)

    assert await _offered_in_a_turn(dialog, backend) == ["lookup"]


# --- what the dispatcher admits ---------------------------------------------


async def test_a_call_to_a_tool_outside_the_grant_is_refused_before_it_runs(
    tmp_path: Path,
) -> None:
    project = _Project(tmp_path, ["lookup"])
    project.approve()
    await project.access.begin_turn()
    rig = _Rig(_registry(_mcp("lookup"), _mcp("other")), project.access)

    result = await rig.dispatcher.dispatch("other", {})

    assert not result.ok
    assert result.error == "Tool not granted for this project: 'other'"
    assert rig.client.calls == []
    assert [event.error for event in rig.finished] == [result.error]
    assert ui_text("mcp_call_rejected_tool_not_granted", "en", tool="other") in [
        event.message for event in rig.events
    ]


async def test_a_call_to_a_granted_enabled_tool_runs(tmp_path: Path) -> None:
    project = _Project(tmp_path, ["lookup"])
    project.approve()
    await project.access.begin_turn()
    rig = _Rig(_registry(_mcp("lookup")), project.access)

    result = await rig.dispatcher.dispatch("lookup", {})

    assert result.ok
    assert rig.client.calls == ["lookup"]


async def test_a_granted_but_disabled_tool_stays_refused_as_disabled(
    tmp_path: Path,
) -> None:
    project = _Project(tmp_path, ["lookup"])
    project.approve()
    await project.access.begin_turn()
    rig = _Rig(_registry(_mcp("lookup", enabled=False)), project.access)

    result = await rig.dispatcher.dispatch("lookup", {})

    assert result.error == "Tool disabled: 'lookup'"
    assert rig.client.calls == []


async def test_a_builtin_tool_runs_in_an_unapproved_project(tmp_path: Path) -> None:
    project = _Project(tmp_path, ["lookup"])
    await project.access.begin_turn()
    rig = _Rig(_registry(_builtin("camera_tool")), project.access)

    result = await rig.dispatcher.dispatch("camera_tool", {})

    assert result.ok


async def test_an_unapproved_project_refuses_every_mcp_call(tmp_path: Path) -> None:
    project = _Project(tmp_path, ["lookup"])
    await project.access.begin_turn()
    rig = _Rig(_registry(_mcp("lookup")), project.access)

    result = await rig.dispatcher.dispatch("lookup", {})

    assert not result.ok
    assert rig.client.calls == []


async def test_a_dispatcher_without_tool_access_admits_as_before() -> None:
    rig = _Rig(_registry(_mcp("lookup")), None)

    result = await rig.dispatcher.dispatch("lookup", {})

    assert result.ok


def test_the_refusal_text_exists_in_both_ui_languages() -> None:
    for language in ("en", "ru"):
        text = ui_text("mcp_call_rejected_tool_not_granted", language, tool="x")
        assert "x" in text


async def test_the_approved_project_flag_never_widens_access_for_an_mcp_tool(
    tmp_path: Path,
) -> None:
    project = _Project(tmp_path, ["lookup"])
    project.approve()
    await project.access.begin_turn()

    flagged_builtin = RegisteredTool(
        name="project_thing",
        description="",
        schema={},
        provider="builtin",
        provider_kind="builtin",
        requires_approved_project=True,
    )

    assert project.access.permits(_mcp("lookup", requires_approved_project=True))
    assert not project.access.permits(
        _mcp("not_requested", requires_approved_project=True)
    )
    assert project.access.permits(flagged_builtin)


async def test_a_flagged_mcp_tool_is_not_permitted_without_an_approval(
    tmp_path: Path,
) -> None:
    project = _Project(tmp_path, ["lookup"])
    await project.access.begin_turn()

    assert not project.access.permits(_mcp("lookup", requires_approved_project=True))
