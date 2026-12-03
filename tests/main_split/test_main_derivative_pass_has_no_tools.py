import pytest
from _support_from_test_main import (
    _complete_event,
    _FakeSoundCues,
    _generation_with,
)

from jarvis.app import ConversationHistory, Orchestrator
from jarvis.audio.input import UtteranceChunk
from jarvis.core.bus import EventBus
from jarvis.dialog.backend import ResponseComplete, ResponseToken
from jarvis.dialog.response_mode import ResponseMode, ResponseModeState
from jarvis.dialog.tool_presentation import NativeToolPresentation, ToolAwareDialog
from jarvis.tools.interception import ToolDispatchResult
from jarvis.tools.registry import RegisteredTool, ToolRegistry


class _ScriptedTransport:
    """The tool loop reads `iter_chat`; a request that bypasses the loop
    arrives at `chat`. Each side records what it was asked."""

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self.loop_requests: list[list] = []
        self.direct_requests: list[list] = []

    async def iter_chat(
        self, messages, images_b64=None, reasoning_level=None, tools=None, *, options
    ):
        self.loop_requests.append(tools)
        yield {"message": {"content": "canonical reply"}}
        yield {"message": {"content": ""}, "done": True}

    async def chat(
        self, messages, images_b64=None, reasoning_level=None, *, options
    ) -> ResponseComplete:
        self.direct_requests.append(messages)
        await self._bus.publish(ResponseToken, ResponseToken(text="derivative reply"))
        return _complete_event()


class _CountingDispatcher:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def dispatch(self, tool_name, arguments, turn_taint) -> ToolDispatchResult:
        self.calls.append(tool_name)
        return ToolDispatchResult(ok=True, correlation_id="1", content="ok")


@pytest.fixture
async def mode3_turn():
    bus = EventBus()
    transport = _ScriptedTransport(bus)
    registry = ToolRegistry()
    registry.set_provider_tools(
        "search",
        [RegisteredTool("search_web", "d", {"type": "object"}, provider="search")],
    )
    dispatcher = _CountingDispatcher()
    dialog = ToolAwareDialog(
        transport, bus, registry, dispatcher, NativeToolPresentation(), 3
    )
    orchestrator = Orchestrator(
        dialog,
        ConversationHistory(),
        _FakeSoundCues(),
        response_mode=ResponseModeState(bus=bus, initial_mode=ResponseMode.TEXT_VOICE),
        generation_settings=_generation_with({"spoken_derivative": "contract"}),
        bus=bus,
        toolless_backend=transport,
    )
    bus.subscribe(ResponseToken, orchestrator.on_response_token)
    await orchestrator.on_utterance(
        UtteranceChunk(wav_bytes=b"a", start_seconds=0, end_seconds=1)
    )
    await orchestrator.on_response_complete(_complete_event())
    await orchestrator.run_derivative_pass()
    return transport, dispatcher


async def test_the_primary_pass_offers_tools_and_the_derivative_pass_offers_none(
    mode3_turn,
):
    transport, _dispatcher = mode3_turn

    [offered_to_primary] = transport.loop_requests
    assert [tool["function"]["name"] for tool in offered_to_primary] == ["search_web"]
    [derivative_messages] = transport.direct_requests
    assert derivative_messages[-1] == {"role": "user", "content": "canonical reply"}


async def test_the_derivative_pass_never_enters_the_tool_loop(mode3_turn):
    transport, dispatcher = mode3_turn

    assert len(transport.loop_requests) == 1
    assert dispatcher.calls == []
