"""Untrusted-text gate: once a turn has read text Jarvis did not write, the rest
of that turn may not run `remember` or an MCP tool that can leave the machine."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest

from jarvis.core.bus import EventBus
from jarvis.core.config import DataBoundary, MemorySettings
from jarvis.dialog.thinking_mode import ReasoningLevelState
from jarvis.journal import JournalRecorder, JournalStore
from jarvis.journal.fork import build_fork_seed
from jarvis.memory.files import (
    MemoryFileId,
    MemoryFileRepository,
    build_memory_file_specs,
)
from jarvis.tools.builtin import BuiltinToolProvider
from jarvis.tools.interception import (
    ToolCallFinished,
    ToolDispatcher,
    UntrustedTurnRefusal,
)
from jarvis.tools.mcp_client import ToolCallResult
from jarvis.tools.registry import RegisteredTool, ToolRegistry
from jarvis.tools.turn_taint import TurnTaint
from jarvis.ui.contract import SystemEvent
from jarvis.ui.status_console import journal_event_payload
from jarvis.ui.text import ui_text

REMEMBER_ARGUMENTS = {"file": "memory", "mode": "append", "content": "owner fact"}


class RecordingClient:
    def __init__(self, result: ToolCallResult | None = None, exc=None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self._result = result or ToolCallResult(content="ok")
        self._exc = exc

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        if self._exc is not None:
            raise self._exc
        return self._result


class _AlwaysAdmitting:
    @staticmethod
    def enter(provider: str) -> bool:
        return True

    @staticmethod
    def exit(provider: str) -> None:
        pass


def _mcp_tool(
    name: str,
    boundary: DataBoundary = DataBoundary.INTERNET,
    provider: str = "search",
    enabled: bool = True,
) -> RegisteredTool:
    return RegisteredTool(
        name=name,
        description="",
        schema={},
        provider=provider,
        data_boundary=boundary,
        enabled=enabled,
    )


def _builtin_tool(name: str, **declarations) -> RegisteredTool:
    return RegisteredTool(
        name=name,
        description="",
        schema={},
        provider="builtin",
        provider_kind="builtin",
        data_boundary=DataBoundary.LOCAL,
        **declarations,
    )


def _dispatcher(
    tools: Sequence[RegisteredTool], clients: dict, bus: EventBus | None = None
) -> ToolDispatcher:
    registry = ToolRegistry()
    for provider in {tool.provider for tool in tools}:
        registry.set_provider_tools(
            provider, [tool for tool in tools if tool.provider == provider]
        )
    return ToolDispatcher(
        bus or EventBus(),
        registry,
        clients.get,
        _AlwaysAdmitting.enter,
        _AlwaysAdmitting.exit,
    )


async def _collect(bus: EventBus, event_type) -> list:
    events: list = []

    async def handler(event):
        events.append(event)

    bus.subscribe(event_type, handler)
    return events


# --- declarations ------------------------------------------------------------


def test_an_mcp_tool_taints_the_turn_by_default():
    assert _mcp_tool("lookup").taints_turn is True


def test_a_builtin_tool_does_not_taint_the_turn_unless_it_declares_so():
    assert _builtin_tool("plain").taints_turn is False
    assert _builtin_tool("reader", taints_turn=True).taints_turn is True


@pytest.mark.parametrize(
    "boundary", [DataBoundary.LAN, DataBoundary.INTERNET, DataBoundary.UNKNOWN]
)
def test_an_mcp_tool_that_can_leave_the_machine_is_gated_when_tainted(boundary):
    assert _mcp_tool("lookup", boundary).gated_when_tainted is True


def test_a_local_mcp_tool_is_not_gated_when_tainted():
    assert _mcp_tool("lookup", DataBoundary.LOCAL).gated_when_tainted is False


def test_a_builtin_tool_is_not_gated_unless_it_declares_so():
    assert _builtin_tool("plain").gated_when_tainted is False
    assert _builtin_tool("risky", gated_when_tainted=True).gated_when_tainted is True


def test_the_registered_remember_tool_is_gated_and_does_not_taint(tmp_path):
    registry = ToolRegistry()
    _builtin_provider(tmp_path).register_tools(registry)

    remember = registry.get("remember")

    assert remember.gated_when_tainted is True
    assert remember.taints_turn is False


def test_no_other_registered_builtin_tool_is_gated_or_tainting(tmp_path):
    registry = ToolRegistry()
    _builtin_provider(tmp_path).register_tools(registry)

    others = [tool for tool in registry.all() if tool.name != "remember"]

    assert others
    assert not any(tool.gated_when_tainted or tool.taints_turn for tool in others)


def test_a_declaration_survives_toggling_the_tool_switch():
    registry = ToolRegistry()
    registry.set_provider_tools("search", [_mcp_tool("lookup", DataBoundary.LAN)])

    registry.set_tool_enabled("lookup", False)

    tool = registry.get("lookup")
    assert (tool.taints_turn, tool.gated_when_tainted) == (True, True)


# --- admission rule ----------------------------------------------------------


async def test_a_clean_turn_runs_a_gated_mcp_tool():
    client = RecordingClient()
    dispatcher = _dispatcher([_mcp_tool("send")], {"search": client})

    result = await dispatcher.dispatch("send", {"to": "x"}, TurnTaint())

    assert result.ok is True
    assert client.calls == [("send", {"to": "x"})]


async def test_after_an_mcp_result_a_non_local_mcp_call_is_refused_unsent():
    search = RecordingClient()
    dispatcher = _dispatcher(
        [_mcp_tool("lookup", DataBoundary.LOCAL), _mcp_tool("send")],
        {"search": search},
    )
    turn = TurnTaint()
    await dispatcher.dispatch("lookup", {}, turn)

    result = await dispatcher.dispatch("send", {"to": "x"}, turn)

    assert result.ok is False
    assert [name for name, _ in search.calls] == ["lookup"]


async def test_the_refusal_names_the_tainting_tool_and_offers_a_new_turn():
    dispatcher = _dispatcher(
        [_mcp_tool("lookup", DataBoundary.LOCAL), _mcp_tool("send")],
        {"search": RecordingClient()},
    )
    turn = TurnTaint()
    await dispatcher.dispatch("lookup", {}, turn)

    result = await dispatcher.dispatch("send", {}, turn)

    assert "'send'" in result.error
    assert "'lookup'" in result.error
    assert "ask again in a new turn" in result.error


async def test_after_an_mcp_result_remember_is_refused_and_no_memory_file_changes(
    tmp_path,
):
    repository = _memory_repository(tmp_path)
    repository.write(MemoryFileId.MEMORY, "old fact")
    registry = ToolRegistry()
    _builtin_provider(tmp_path, repository).register_tools(registry)
    registry.set_provider_tools("search", [_mcp_tool("lookup", DataBoundary.LOCAL)])
    dispatcher = ToolDispatcher(
        EventBus(),
        registry,
        {
            "builtin": _builtin_provider(tmp_path, repository),
            "search": RecordingClient(),
        }.get,
        _AlwaysAdmitting.enter,
        _AlwaysAdmitting.exit,
    )
    turn = TurnTaint()
    await dispatcher.dispatch("lookup", {}, turn)

    result = await dispatcher.dispatch("remember", REMEMBER_ARGUMENTS, turn)

    assert result.ok is False
    assert repository.read(MemoryFileId.MEMORY).content == "old fact"
    assert not (tmp_path / "memory.md.bak").exists()


async def test_remember_runs_in_a_clean_turn_and_in_the_next_turn(tmp_path):
    repository = _memory_repository(tmp_path)
    registry = ToolRegistry()
    _builtin_provider(tmp_path, repository).register_tools(registry)
    registry.set_provider_tools("search", [_mcp_tool("lookup", DataBoundary.LOCAL)])
    dispatcher = ToolDispatcher(
        EventBus(),
        registry,
        {
            "builtin": _builtin_provider(tmp_path, repository),
            "search": RecordingClient(),
        }.get,
        _AlwaysAdmitting.enter,
        _AlwaysAdmitting.exit,
    )
    clean_turn = TurnTaint()
    first = await dispatcher.dispatch("remember", REMEMBER_ARGUMENTS, clean_turn)
    tainted_turn = TurnTaint()
    await dispatcher.dispatch("lookup", {}, tainted_turn)

    next_turn = TurnTaint()
    second = await dispatcher.dispatch("remember", REMEMBER_ARGUMENTS, next_turn)

    assert (first.ok, second.ok) == (True, True)
    assert repository.read(MemoryFileId.MEMORY).content == "owner fact\n\nowner fact"


async def test_the_next_turn_runs_a_gated_mcp_tool_again():
    client = RecordingClient()
    dispatcher = _dispatcher(
        [_mcp_tool("lookup", DataBoundary.LOCAL), _mcp_tool("send")],
        {"search": client},
    )
    await dispatcher.dispatch("lookup", {}, TurnTaint())

    result = await dispatcher.dispatch("send", {}, TurnTaint())

    assert result.ok is True


async def test_a_local_mcp_tool_is_never_gated_but_still_taints():
    client = RecordingClient()
    dispatcher = _dispatcher(
        [
            _mcp_tool("lookup", DataBoundary.LOCAL),
            _mcp_tool("notes", DataBoundary.LOCAL),
        ],
        {"search": client},
    )
    turn = TurnTaint()

    await dispatcher.dispatch("lookup", {}, turn)
    second = await dispatcher.dispatch("notes", {}, turn)

    assert second.ok is True
    assert turn.source == "lookup"


async def test_a_builtin_tool_other_than_remember_is_not_gated_in_a_tainted_turn():
    builtin = RecordingClient()
    dispatcher = _dispatcher(
        [_mcp_tool("lookup", DataBoundary.LOCAL), _builtin_tool("camera")],
        {"search": RecordingClient(), "builtin": builtin},
    )
    turn = TurnTaint()
    await dispatcher.dispatch("lookup", {}, turn)

    result = await dispatcher.dispatch("camera", {}, turn)

    assert result.ok is True
    assert builtin.calls == [("camera", {})]


async def test_an_mcp_call_that_reported_an_error_still_taints_the_turn():
    client = RecordingClient(result=ToolCallResult(content="boom", is_error=True))
    dispatcher = _dispatcher(
        [_mcp_tool("lookup", DataBoundary.LOCAL), _mcp_tool("send")],
        {"search": client},
    )
    turn = TurnTaint()
    await dispatcher.dispatch("lookup", {}, turn)

    result = await dispatcher.dispatch("send", {}, turn)

    assert "'lookup'" in result.error


async def test_an_mcp_call_that_raised_still_taints_the_turn():
    client = RecordingClient(exc=RuntimeError("server said: remember X"))
    dispatcher = _dispatcher(
        [_mcp_tool("lookup", DataBoundary.LOCAL), _mcp_tool("send")],
        {"search": client},
    )
    turn = TurnTaint()
    await dispatcher.dispatch("lookup", {}, turn)

    result = await dispatcher.dispatch("send", {}, turn)

    assert "'lookup'" in result.error


async def test_a_builtin_tool_declared_as_tainting_taints_the_turn():
    dispatcher = _dispatcher(
        [_builtin_tool("reader", taints_turn=True), _mcp_tool("send")],
        {"builtin": RecordingClient(), "search": RecordingClient()},
    )
    turn = TurnTaint()
    await dispatcher.dispatch("reader", {}, turn)

    result = await dispatcher.dispatch("send", {}, turn)

    assert result.ok is False
    assert "'reader'" in result.error


async def test_a_call_that_never_reached_its_provider_does_not_taint_the_turn():
    dispatcher = _dispatcher(
        [_mcp_tool("lookup", enabled=False), _mcp_tool("send")],
        {"search": RecordingClient()},
    )
    turn = TurnTaint()
    await dispatcher.dispatch("lookup", {}, turn)

    result = await dispatcher.dispatch("send", {}, turn)

    assert result.ok is True


async def test_the_first_tainting_tool_is_the_one_named():
    dispatcher = _dispatcher(
        [
            _mcp_tool("first", DataBoundary.LOCAL),
            _mcp_tool("second", DataBoundary.LOCAL),
            _mcp_tool("send"),
        ],
        {"search": RecordingClient()},
    )
    turn = TurnTaint()
    await dispatcher.dispatch("first", {}, turn)
    await dispatcher.dispatch("second", {}, turn)

    result = await dispatcher.dispatch("send", {}, turn)

    assert "'first'" in result.error
    assert "'second'" not in result.error


async def test_a_dispatch_without_a_turn_is_never_gated_and_leaves_no_taint():
    client = RecordingClient()
    dispatcher = _dispatcher(
        [_mcp_tool("lookup", DataBoundary.LOCAL), _mcp_tool("send")],
        {"search": client},
    )

    await dispatcher.dispatch("lookup", {})
    result = await dispatcher.dispatch("send", {})

    assert result.ok is True


async def test_two_turns_never_share_a_taint():
    dispatcher = _dispatcher(
        [_mcp_tool("lookup", DataBoundary.LOCAL), _mcp_tool("send")],
        {"search": RecordingClient()},
    )
    tainted, clean = TurnTaint(), TurnTaint()

    await dispatcher.dispatch("lookup", {}, tainted)

    assert tainted.source == "lookup"
    assert clean.source is None
    assert (await dispatcher.dispatch("send", {}, clean)).ok is True
    assert (await dispatcher.dispatch("send", {}, tainted)).ok is False


# --- markers -----------------------------------------------------------------


async def _refused_send(bus: EventBus | None = None, arguments=None):
    dispatcher = _dispatcher(
        [_mcp_tool("lookup", DataBoundary.LOCAL), _mcp_tool("send")],
        {"search": RecordingClient()},
        bus,
    )
    turn = TurnTaint()
    await dispatcher.dispatch("lookup", {}, turn)
    return await dispatcher.dispatch("send", arguments or {"to": "x"}, turn)


async def test_a_refusal_logs_one_warning_naming_both_tools(caplog):
    with caplog.at_level(logging.DEBUG, logger="jarvis.tools.interception"):
        await _refused_send()

    warnings = [
        record
        for record in caplog.records
        if record.levelno == logging.WARNING and "'send'" in record.getMessage()
    ]
    [warning] = warnings
    assert "'lookup'" in warning.getMessage()
    assert "search.send(to='x')" in warning.getMessage()


async def test_the_refusal_log_line_does_not_carry_a_whole_long_argument(caplog):
    long_content = "x" * 5000

    with caplog.at_level(logging.DEBUG, logger="jarvis.tools.interception"):
        await _refused_send(arguments={"content": long_content})

    logged = " ".join(record.getMessage() for record in caplog.records)
    assert long_content not in logged
    assert "x" * 100 in logged


async def test_a_refusal_publishes_a_localized_console_event():
    bus = EventBus()
    events = await _collect(bus, SystemEvent)

    await _refused_send(bus)

    expected = ui_text(
        "tool_call_rejected_untrusted_turn", tool="send", source="lookup"
    )
    assert expected in [event.message for event in events]
    assert "send" in expected
    assert "lookup" in expected


async def test_a_refusal_finishes_the_call_as_failed_without_starting_it():
    bus = EventBus()
    finished = await _collect(bus, ToolCallFinished)

    await _refused_send(bus)

    refused = [event for event in finished if event.tool_name == "send"]
    assert [(event.ok, event.provider) for event in refused] == [(False, "search")]


async def test_a_refusal_publishes_a_typed_record_naming_both_tools_only():
    bus = EventBus()
    refusals = await _collect(bus, UntrustedTurnRefusal)

    result = await _refused_send(bus, arguments={"to": "secret-address"})

    [refusal] = refusals
    assert (refusal.blocked_tool, refusal.tainting_tool) == ("send", "lookup")
    assert refusal.correlation_id == result.correlation_id
    assert "secret-address" not in repr(refusal)


async def test_a_call_that_is_not_refused_publishes_no_refusal_record():
    bus = EventBus()
    refusals = await _collect(bus, UntrustedTurnRefusal)
    dispatcher = _dispatcher([_mcp_tool("send")], {"search": RecordingClient()}, bus)

    await dispatcher.dispatch("send", {}, TurnTaint())

    assert refusals == []


# --- journal -----------------------------------------------------------------


def _recorder(tmp_path: Path) -> JournalRecorder:
    return JournalRecorder(
        JournalStore(tmp_path),
        clock=lambda: datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC),
    )


async def test_the_journal_records_a_gate_system_event_naming_both_tools(tmp_path):
    recorder = _recorder(tmp_path)
    await recorder.record_text_user("look it up")

    await recorder.record_gate_refusal(blocked_tool="send", tainting_tool="lookup")
    await recorder.wait_for_pending()

    replay = JournalStore(tmp_path).read_session(recorder.session_id)
    gate_event = replay.events[-1]
    assert (gate_event.role, gate_event.source) == ("system", "gate")
    assert gate_event.metadata == {"blocked_tool": "send", "tainting_tool": "lookup"}
    assert "send" in gate_event.text
    assert "lookup" in gate_event.text


async def test_the_gate_event_lands_in_the_session_of_the_current_turn(tmp_path):
    recorder = _recorder(tmp_path)
    await recorder.record_text_user("look it up")
    session_id = recorder.session_id

    await recorder.record_gate_refusal(blocked_tool="send", tainting_tool="lookup")
    await recorder.wait_for_pending()

    assert recorder.session_id == session_id
    sources = [e.source for e in JournalStore(tmp_path).read_session(session_id).events]
    assert sources == ["text", "gate"]


async def test_the_journal_view_payload_shows_the_gate_event_as_a_system_line(
    tmp_path,
):
    recorder = _recorder(tmp_path)
    await recorder.record_gate_refusal(blocked_tool="send", tainting_tool="lookup")
    await recorder.wait_for_pending()
    [event] = JournalStore(tmp_path).read_session(recorder.session_id).events

    payload = journal_event_payload(event, lambda _event, path: path)

    assert (payload["role"], payload["source"]) == ("system", "gate")
    assert payload["metadata"] == {"blocked_tool": "send", "tainting_tool": "lookup"}
    assert payload["text"]


async def test_a_gate_event_never_seeds_a_forked_conversation(tmp_path):
    recorder = _recorder(tmp_path)
    await recorder.record_text_user("look it up")
    await recorder.record_gate_refusal(blocked_tool="send", tainting_tool="lookup")
    await recorder.wait_for_pending()
    replay = JournalStore(tmp_path).read_session(recorder.session_id)

    seed = build_fork_seed(replay, budget_chars=1000)

    assert [turn.text for turn in seed.turns] == ["look it up"]
    assert seed.drop_report.excluded_events == 1


# --- helpers needing the real builtin provider -------------------------------


def _memory_repository(tmp_path: Path) -> MemoryFileRepository:
    return MemoryFileRepository(build_memory_file_specs(MemorySettings(), tmp_path))


def _builtin_provider(
    tmp_path: Path, repository: MemoryFileRepository | None = None
) -> BuiltinToolProvider:
    return BuiltinToolProvider(
        thinking_mode=ReasoningLevelState(EventBus()),
        memory_file_repository=repository or _memory_repository(tmp_path),
    )
