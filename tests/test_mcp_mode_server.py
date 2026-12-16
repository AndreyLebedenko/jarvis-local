import asyncio
import contextlib
import gc
import inspect
import json
import logging
import socket
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
import uvicorn
from _mcp_mode_support import (
    FakeVoiceGuide,
    RunningMcpServer,
    ServerStatusLog,
    serving_mcp_server,
)
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from mcp.server.streamable_http import StreamableHTTPServerTransport

from jarvis.audio.replay import ReplayPlayer
from jarvis.audio.speech_language import TtsLanguageMode
from jarvis.audio.tts import BilingualTtsEngine
from jarvis.core.bus import EventBus
from jarvis.core.config import (
    GenerationSettings,
    McpModeSettings,
    PiperTtsSettings,
    ResponseSettings,
    SileroTtsSettings,
    TtsSettings,
    TtsSpeaker,
    TtsVoiceProfile,
    load_settings,
)
from jarvis.dialog.voice_guide import (
    GuideBackend,
    VoiceGuideRejection,
    VoiceGuideRequest,
    VoiceGuideService,
)
from jarvis.journal.external_canvas import (
    ExternalCanvasCaller,
    SpeechOrigin,
    SpeechStatus,
)
from jarvis.mcp_mode.server import (
    BearerTokenMiddleware,
    McpModeServer,
    McpPortUnavailableError,
    McpServerState,
    McpServerStatusChanged,
    SpeakQueue,
    bind_mcp_listener,
    build_speak_mcp,
    prepare_mcp_mode_server,
    speak_tool_description,
)
from jarvis.mcp_mode.token import McpTokenFileError
from jarvis.project import ProjectContext, create_project

TOKEN = "test-token-6b1f0c9d-do-not-log"
_SETTINGS = McpModeSettings(
    max_canvas_chars=40,
    max_spoken_text_chars=30,
    max_guidance_chars=20,
    max_project_chars=1000,
)
_CLIENT_INFO = types.Implementation(name="test-client", version="1.2.3")
_INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "raw", "version": "1"},
    },
}
_JSON_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}


def _serving(
    voice_guide: SpeakQueue, settings: McpModeSettings = _SETTINGS
) -> AsyncIterator[RunningMcpServer]:
    def build(bus: EventBus) -> McpModeServer:
        return McpModeServer(
            listener=bind_mcp_listener(0),
            token=TOKEN,
            settings=settings,
            voice_guide=voice_guide,
            bus=bus,
        )

    return serving_mcp_server(build=build)


@contextlib.asynccontextmanager
async def _client(
    url: str,
    *,
    on_response=None,
    terminate_on_close: bool = True,
    list_roots_callback=None,
) -> AsyncIterator[tuple[ClientSession, object]]:
    hooks = {"response": [on_response]} if on_response is not None else {}
    http = httpx.AsyncClient(
        headers={"Authorization": f"Bearer {TOKEN}"}, timeout=10, event_hooks=hooks
    )
    async with (
        http,
        streamable_http_client(
            url, http_client=http, terminate_on_close=terminate_on_close
        ) as (read, write, session_id),
        ClientSession(
            read,
            write,
            client_info=_CLIENT_INFO,
            list_roots_callback=list_roots_callback,
        ) as session,
    ):
        await session.initialize()
        yield session, session_id


async def _speak(
    url: str, *, roots: list[Path] | None = None, **arguments: str
) -> types.CallToolResult:
    """`roots` None makes a client that declares no roots capability."""
    callback = None
    if roots is not None:

        async def callback(context):
            del context
            return types.ListRootsResult(
                roots=[types.Root(uri=directory.as_uri()) for directory in roots]
            )

    async with _client(url, list_roots_callback=callback) as (session, _):
        return await asyncio.wait_for(session.call_tool("speak", arguments), 5)


def _payload(result: types.CallToolResult) -> dict[str, object]:
    assert result.isError is False
    assert isinstance(result.content[0], types.TextContent)
    return json.loads(result.content[0].text)


def _error_text(result: types.CallToolResult) -> str:
    assert result.isError is True
    assert isinstance(result.content[0], types.TextContent)
    return result.content[0].text


def _build_server(listener: socket.socket) -> McpModeServer:
    return McpModeServer(
        listener=listener,
        token=TOKEN,
        settings=_SETTINGS,
        voice_guide=FakeVoiceGuide(),
        bus=EventBus(),
    )


# --- authentication and transport security -----------------------------------


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer wrong-token"}, {"Authorization": TOKEN}],
)
async def test_a_request_without_the_right_bearer_token_gets_401(headers):
    guide = FakeVoiceGuide()
    async with _serving(guide) as running, httpx.AsyncClient() as http:
        response = await http.post(
            running.url, json=_INITIALIZE, headers={**_JSON_HEADERS, **headers}
        )

    assert response.status_code == 401
    assert TOKEN not in response.text
    assert guide.requests == []


async def test_an_unauthorized_tool_call_never_reaches_the_voice_guide():
    guide = FakeVoiceGuide()
    call = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "speak", "arguments": {"canvas": "An answer."}},
    }
    async with _serving(guide) as running, httpx.AsyncClient() as http:
        response = await http.post(
            running.url,
            json=call,
            headers={**_JSON_HEADERS, "Authorization": "Bearer wrong-token"},
        )

    assert response.status_code == 401
    assert guide.requests == []


async def test_the_bearer_scheme_is_case_insensitive():
    async with _serving(FakeVoiceGuide()) as running, httpx.AsyncClient() as http:
        response = await http.post(
            running.url,
            json=_INITIALIZE,
            headers={**_JSON_HEADERS, "Authorization": f"bearer {TOKEN}"},
        )

    assert response.status_code == 200


async def test_a_foreign_host_header_is_rejected_even_with_a_valid_token():
    async with _serving(FakeVoiceGuide()) as running, httpx.AsyncClient() as http:
        response = await http.post(
            running.url,
            json=_INITIALIZE,
            headers={
                **_JSON_HEADERS,
                "Authorization": f"Bearer {TOKEN}",
                "Host": "evil.example:80",
            },
        )

    assert response.status_code == 421


def test_the_token_is_absent_from_the_repr_and_str_of_server_objects():
    async def _app(scope, receive, send):
        del scope, receive, send

    middleware = BearerTokenMiddleware(_app, TOKEN)
    with bind_mcp_listener(0) as listener:
        server = _build_server(listener)

    for value in (middleware, server):
        assert TOKEN not in repr(value)
        assert TOKEN not in str(value)
        assert TOKEN not in repr(vars(value))


# --- the speak tool -----------------------------------------------------------


async def test_the_server_lists_speech_and_voice_discovery_tools_with_their_schemas():
    async with (
        _serving(FakeVoiceGuide()) as running,
        _client(running.url) as (
            session,
            _,
        ),
    ):
        listed = await session.list_tools()

    assert [tool.name for tool in listed.tools] == ["speak", "list_voices"]
    assert listed.tools[1].inputSchema["properties"] == {}
    schema = listed.tools[0].inputSchema
    assert schema["required"] == ["canvas"]
    assert set(schema["properties"]) == {
        "canvas",
        "spoken_text",
        "guidance",
        "project",
        "voice",
    }
    assert schema["properties"]["canvas"]["type"] == "string"
    for optional in ("spoken_text", "guidance", "project", "voice"):
        prop = schema["properties"][optional]
        assert {"type": "string"} in prop["anyOf"]
        assert prop["default"] is None


async def test_list_voices_advertises_two_russian_profiles_with_example_opt_in(
    tmp_path,
):
    example = Path(__file__).resolve().parents[1] / "config.example.toml"
    profile_lines = (
        "[mcp_mode.voice_profiles.russian_baya]",
        'name = "Baya"',
        'speakers = { ru = "baya" }',
    )
    commented = "\n".join(f"# {line}" for line in profile_lines)
    profile_example = "\n".join(profile_lines)
    config_text = example.read_text(encoding="utf-8")
    assert commented in config_text
    config = tmp_path / "config.toml"
    config.write_text(config_text.replace(commented, profile_example), encoding="utf-8")
    settings = load_settings(config, ui_path=tmp_path / "absent-ui.toml").mcp_mode
    guide = FakeVoiceGuide()
    async with (
        _serving(guide, settings) as running,
        _client(running.url) as (session, _),
    ):
        result = await session.call_tool("list_voices", {})

    assert not result.isError
    assert result.structuredContent == {
        "default_voice_id": "default",
        "voices": [
            {
                "id": "default",
                "name": "Default",
                "languages": [],
                "effective_languages": ["en", "ru"],
            },
            {
                "id": "russian_baya",
                "name": "Baya",
                "languages": ["ru"],
                "effective_languages": ["en", "ru"],
            },
        ],
    }
    assert not guide.requests


async def test_speak_rejects_unknown_voice_and_resolves_the_default_before_enqueueing():
    guide = FakeVoiceGuide()
    async with _serving(guide) as running, _client(running.url) as (session, _):
        refused = await session.call_tool(
            "speak", {"canvas": "Same", "voice": "missing"}
        )
        assert refused.isError
        assert refused.content[0].text.startswith("unknown_voice:")
        assert not guide.requests

        omitted = await session.call_tool("speak", {"canvas": "Same"})
        explicit = await session.call_tool(
            "speak", {"canvas": "Same", "voice": "default"}
        )

    assert not omitted.isError
    assert not explicit.isError
    assert guide.requests[0] == guide.requests[1]


async def test_two_mcp_clients_keep_their_voices_through_the_busy_playback_queue():
    class FakeEngine:
        def __init__(self, default: str) -> None:
            self.default = default

        async def synthesize(
            self, text: str, language: str = "ru", *, speaker: TtsSpeaker | None = None
        ) -> bytes:
            voice = self.default if speaker is None else speaker
            return f"{language}: {voice}: {text}".encode()

    class Recorder:
        async def record_external_canvas(self, canvas: str, **metadata: object) -> None:
            journaled.append((canvas, metadata["speech_status"]))
            if len(journaled) == 2:
                done.set()

    async def play(audio: bytes) -> None:
        played.append(("started", audio.decode()))
        if len(played) == 1:
            started.set()
            await release.wait()
        played.append(("finished", audio.decode()))

    async def on_error() -> None:
        pytest.fail("the voice guide could not play a queued request")

    started, release, done = asyncio.Event(), asyncio.Event(), asyncio.Event()
    played: list[tuple[str, str]] = []
    journaled: list[tuple[str, object]] = []
    tts = TtsSettings(
        languages={"ru": SileroTtsSettings(), "en": PiperTtsSettings("en.onnx")}
    )
    engine = BilingualTtsEngine(
        {"ru": FakeEngine("eugene"), "en": FakeEngine("english")}
    )
    guide = VoiceGuideService(
        backend=Mock(spec=GuideBackend),
        player=ReplayPlayer(tts, engine, play=play),
        recorder=Recorder(),
        bus=EventBus(),
        generation_settings=GenerationSettings(),
        response_settings=ResponseSettings(),
        language_mode=lambda: TtsLanguageMode.DYNAMIC,
        canvas_only_origin=SpeechOrigin.VERBATIM,
        on_error=on_error,
        capacity=_SETTINGS.queue_capacity,
    )
    settings = replace(
        _SETTINGS,
        voice_profiles={"alternate": TtsVoiceProfile("Alternate", {"ru": "baya"})},
    )
    guide.start()
    try:
        async with (
            _serving(guide, settings) as running,
            _client(running.url) as (first, first_id),
            _client(running.url) as (second, second_id),
            asyncio.timeout(5),
        ):
            assert first_id() != second_id()
            first_result = await first.call_tool(
                "speak", {"canvas": "Первый.", "voice": "default"}
            )
            await started.wait()
            second_result = await second.call_tool(
                "speak",
                {
                    "canvas": "Второй.",
                    "spoken_text": "Второй. English.",
                    "voice": "alternate",
                },
            )

            assert _payload(first_result)["position"] == 1
            assert _payload(second_result)["position"] == 2
            assert played == [("started", "ru: eugene: Первый.")]
            release.set()
            await done.wait()
    finally:
        await guide.close()

    assert played == [
        ("started", "ru: eugene: Первый."),
        ("finished", "ru: eugene: Первый."),
        ("started", "ru: baya: Второй."),
        ("finished", "ru: baya: Второй."),
        ("started", "en: english: English."),
        ("finished", "en: english: English."),
    ]
    assert journaled == [
        ("Первый.", SpeechStatus.SPOKEN),
        ("Второй.", SpeechStatus.SPOKEN),
    ]


async def test_the_tool_description_covers_what_the_caller_must_know():
    async with (
        _serving(FakeVoiceGuide()) as running,
        _client(running.url) as (
            session,
            _,
        ),
    ):
        listed = await session.list_tools()

    description = listed.tools[0].description or ""
    for fact in ("journal", "queued", "file:line", "spoken_text", "guidance"):
        assert fact in description
    for limit in (40, 30, 20, 1000):
        assert str(limit) in description


def test_the_tool_description_explains_the_project_argument_and_its_error_code():
    description = speak_tool_description(McpModeSettings())

    assert "project:" in description
    assert "MCP roots" in description
    assert "need not pass it" in description
    assert "project_arg_ignored" in description
    assert "project_too_long" in description
    assert "{id, name}" in description


def test_the_tool_description_teaches_the_emphasis_marker_rules():
    description = speak_tool_description(McpModeSettings())

    assert "*word*" in description
    assert "In a question" in description
    assert "in a statement" in description
    assert "*живёт* в *Лондоне*?" in description


async def test_a_call_enqueues_one_request_carrying_the_caller_identity():
    guide = FakeVoiceGuide()
    async with (
        _serving(guide) as running,
        _client(running.url) as (
            session,
            session_id,
        ),
    ):
        await session.call_tool("speak", {"canvas": "An answer."})
        expected_session_id = session_id()

    assert expected_session_id is not None
    assert guide.requests == [
        VoiceGuideRequest(
            canvas="An answer.",
            caller=ExternalCanvasCaller(
                name="test-client",
                version="1.2.3",
                transport_session_id=expected_session_id,
            ),
        )
    ]


def test_the_server_sees_only_a_synchronous_enqueue_so_it_cannot_wait_for_speech():
    public = {name for name in vars(SpeakQueue) if not name.startswith("_")}

    assert public == {"enqueue"}
    assert not inspect.iscoroutinefunction(SpeakQueue.enqueue)


async def test_a_call_returns_the_queue_position_and_origin_it_was_given():
    guide = FakeVoiceGuide(origin=SpeechOrigin.VERBATIM)
    async with _serving(guide) as running:
        result = await _speak(running.url, canvas="An answer.")

    assert _payload(result) == {
        "status": "queued",
        "position": 1,
        "speech_origin": "verbatim",
        "project": None,
    }


async def test_a_queued_result_carries_the_same_payload_as_structured_content():
    async with _serving(FakeVoiceGuide()) as running:
        result = await _speak(running.url, canvas="An answer.")

    assert result.structuredContent == _payload(result)


async def test_guidance_with_spoken_text_is_queued_with_guidance_ignored():
    async with _serving(FakeVoiceGuide(origin=SpeechOrigin.CALLER)) as running:
        result = await _speak(
            running.url, canvas="An answer.", spoken_text="Read.", guidance="Brief."
        )

    assert _payload(result) == {
        "status": "queued",
        "position": 1,
        "speech_origin": "caller",
        "project": None,
        "guidance_ignored": True,
    }


@pytest.mark.parametrize(
    ("arguments", "code"),
    [
        ({"canvas": "   "}, "empty_canvas"),
        ({"canvas": "x" * 41}, "canvas_too_long"),
        ({"canvas": "ok", "spoken_text": " "}, "empty_spoken_text"),
        ({"canvas": "ok", "spoken_text": "x" * 31}, "spoken_text_too_long"),
        ({"canvas": "ok", "guidance": "x" * 21}, "guidance_too_long"),
        ({"canvas": "ok", "project": "x" * 1001}, "project_too_long"),
    ],
)
async def test_an_invalid_call_is_a_tool_error_starting_with_its_code(arguments, code):
    guide = FakeVoiceGuide()
    async with _serving(guide) as running:
        result = await _speak(running.url, **arguments)

    assert _error_text(result).startswith(f"{code}: ")
    assert guide.requests == []


@pytest.mark.parametrize(
    ("rejection", "code"),
    [
        (VoiceGuideRejection.QUEUE_FULL, "queue_full"),
        (VoiceGuideRejection.CLOSED, "closed"),
    ],
)
async def test_a_rejected_enqueue_is_a_tool_error_starting_with_its_code(
    rejection, code
):
    async with _serving(FakeVoiceGuide(rejection)) as running:
        result = await _speak(running.url, canvas="An answer.")

    assert _error_text(result).startswith(f"{code}: ")


# --- project binding -------------------------------------------------------


def _make_project(parent: Path, name: str = "work") -> ProjectContext:
    directory = parent / name
    directory.mkdir()
    return ProjectContext.from_manifest(create_project(directory))


async def test_a_client_with_roots_inside_a_project_files_the_call_under_it(tmp_path):
    project = _make_project(tmp_path)
    guide = FakeVoiceGuide()
    async with _serving(guide) as running:
        result = await _speak(running.url, canvas="An answer.", roots=[project.root])

    assert _payload(result)["project"] == {"id": project.id, "name": project.name}
    assert [request.project for request in guide.requests] == [project]


async def test_a_client_with_roots_outside_any_project_is_accepted_unlabelled(
    tmp_path,
):
    guide = FakeVoiceGuide()
    async with _serving(guide) as running:
        result = await _speak(running.url, canvas="An answer.", roots=[tmp_path])

    assert _payload(result)["project"] is None
    assert [request.project for request in guide.requests] == [None]


async def test_a_client_without_roots_names_its_project_with_the_argument(tmp_path):
    project = _make_project(tmp_path)
    guide = FakeVoiceGuide()
    async with _serving(guide) as running:
        result = await _speak(
            running.url, canvas="An answer.", project=str(project.root)
        )

    payload = _payload(result)
    assert payload["project"] == {"id": project.id, "name": project.name}
    assert "project_arg_ignored" not in payload
    assert [request.project for request in guide.requests] == [project]


async def test_roots_win_over_the_argument_and_the_result_says_so(tmp_path):
    from_roots = _make_project(tmp_path, "from-roots")
    from_argument = _make_project(tmp_path, "from-argument")
    async with _serving(FakeVoiceGuide()) as running:
        result = await _speak(
            running.url,
            canvas="An answer.",
            project=str(from_argument.root),
            roots=[from_roots.root],
        )

    payload = _payload(result)
    assert payload["project"] == {"id": from_roots.id, "name": from_roots.name}
    assert payload["project_arg_ignored"] is True


async def test_a_project_argument_that_finds_no_project_is_not_an_error(tmp_path):
    guide = FakeVoiceGuide()
    async with _serving(guide) as running:
        result = await _speak(
            running.url, canvas="An answer.", project=str(tmp_path / "gone")
        )

    assert _payload(result)["project"] is None
    assert len(guide.requests) == 1


async def test_a_call_over_the_project_limit_never_asks_for_roots():
    asked = []

    async def callback(context):
        asked.append(context)
        return types.ListRootsResult(roots=[])

    async with (
        _serving(FakeVoiceGuide(), replace(_SETTINGS, max_project_chars=5)) as running,
        _client(running.url, list_roots_callback=callback) as (session, _),
    ):
        result = await session.call_tool(
            "speak", {"canvas": "An answer.", "project": "x" * 6}
        )

    assert _error_text(result).startswith("project_too_long: ")
    assert asked == []


async def test_a_full_queue_is_still_reported_for_a_call_with_a_project(tmp_path):
    project = _make_project(tmp_path)
    async with _serving(FakeVoiceGuide(VoiceGuideRejection.QUEUE_FULL)) as running:
        result = await _speak(running.url, canvas="An answer.", roots=[project.root])

    assert _error_text(result).startswith("queue_full: ")


# --- listener ------------------------------------------------------------------


def test_the_listener_binds_loopback_only():
    listener = bind_mcp_listener(0)
    try:
        assert listener.getsockname()[0] == "127.0.0.1"
    finally:
        listener.close()


def test_a_port_in_use_fails_with_the_port_and_its_config_key():
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", 0))
    holder.listen()
    port = holder.getsockname()[1]
    try:
        with pytest.raises(McpPortUnavailableError) as raised:
            bind_mcp_listener(port)
    finally:
        holder.close()

    assert str(port) in str(raised.value)
    assert "[mcp_mode].port" in str(raised.value)


# --- lifecycle -------------------------------------------------------------------


async def test_the_server_publishes_listening_with_its_port_then_stopped():
    async with _serving(FakeVoiceGuide()) as running:
        port = running.server.port

    assert running.status.events == [
        McpServerStatusChanged(McpServerState.LISTENING, port=port),
        McpServerStatusChanged(McpServerState.STOPPED),
    ]


async def test_cancelling_during_startup_still_shuts_the_server_down():
    bus = EventBus()
    status = ServerStatusLog(bus)
    server = McpModeServer(
        listener=bind_mcp_listener(0),
        token=TOKEN,
        settings=_SETTINGS,
        voice_guide=FakeVoiceGuide(),
        bus=bus,
    )
    task = server.start()
    await asyncio.sleep(0)

    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await asyncio.wait_for(task, 5)
    await asyncio.sleep(0)

    assert [event.state for event in status.events] == [
        McpServerState.LISTENING,
        McpServerState.STOPPED,
    ]
    assert asyncio.all_tasks() == {asyncio.current_task()}
    bind_mcp_listener(server.port).close()


async def test_cancelling_the_server_ends_its_task_as_cancelled():
    async with _serving(FakeVoiceGuide()) as running:
        pass

    assert running.task.cancelled()


async def test_a_server_that_cannot_serve_publishes_failed_and_raises():
    bus = EventBus()
    status = ServerStatusLog(bus)
    listener = bind_mcp_listener(0)
    server = McpModeServer(
        listener=listener,
        token=TOKEN,
        settings=_SETTINGS,
        voice_guide=FakeVoiceGuide(),
        bus=bus,
    )
    listener.close()

    with pytest.raises(OSError):
        await asyncio.wait_for(server.start(), 5)

    assert [event.state for event in status.events] == [McpServerState.FAILED]
    assert status.events[0].reason


async def test_a_server_that_cannot_serve_leaves_no_task_running():
    listener = bind_mcp_listener(0)
    server = _build_server(listener)
    listener.close()

    with pytest.raises(OSError):
        await asyncio.wait_for(server.start(), 5)
    await asyncio.sleep(0)

    assert asyncio.all_tasks() == {asyncio.current_task()}


async def test_stopping_with_an_open_session_stream_is_fast_clean_and_frees_the_port(
    caplog,
):
    caplog.set_level(logging.DEBUG)
    stream_opened = asyncio.Event()

    async def on_response(response: httpx.Response) -> None:
        if response.request.method == "GET" and response.status_code == 200:
            stream_opened.set()

    measured: dict[str, float] = {}
    async with _serving(FakeVoiceGuide()) as running:
        port = running.server.port
        # The client outlives its server here, so its own teardown may fail.
        with contextlib.suppress(Exception):
            async with _client(
                running.url, on_response=on_response, terminate_on_close=False
            ):
                await asyncio.wait_for(stream_opened.wait(), 5)
                started = time.perf_counter()
                await running.stop()
                measured["elapsed"] = time.perf_counter() - started
    server_errors = [
        record
        for record in caplog.records
        if record.levelno >= logging.ERROR and not record.name.startswith("mcp.client")
    ]

    assert measured["elapsed"] < 1.0
    assert server_errors == []
    bind_mcp_listener(port).close()


async def test_the_token_appears_in_no_log_record(caplog):
    caplog.set_level(logging.DEBUG)

    async with _serving(FakeVoiceGuide()) as running, httpx.AsyncClient() as http:
        await _speak(running.url, canvas="An answer.")
        await http.post(
            running.url,
            json=_INITIALIZE,
            headers={**_JSON_HEADERS, "Authorization": "Bearer wrong"},
        )

    for record in caplog.records:
        assert TOKEN not in record.getMessage()
        assert TOKEN not in str(record.args)


# --- logging -----------------------------------------------------------------------


def test_building_the_server_keeps_configured_root_logging_unchanged():
    root = logging.getLogger()
    handlers_before = list(root.handlers)
    level_before = root.level

    with bind_mcp_listener(0) as listener:
        _build_server(listener)

    assert root.handlers == handlers_before
    assert root.level == level_before


def test_building_the_server_installs_no_root_handler_when_there_is_none(
    monkeypatch,
):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])
    level_before = root.level

    with bind_mcp_listener(0) as listener:
        _build_server(listener)

    assert root.handlers == []
    assert root.level == level_before


# --- prepare -----------------------------------------------------------------------


async def test_prepare_returns_a_server_on_the_configured_port_and_token(tmp_path):
    token_file = tmp_path / "mcp_mode.token"
    token_file.write_text(TOKEN, encoding="utf-8")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
    settings = McpModeSettings(port=free_port)
    bus = EventBus()
    status = ServerStatusLog(bus)

    server = prepare_mcp_mode_server(settings, token_file, FakeVoiceGuide(), bus)
    running = RunningMcpServer(
        server=server, task=server.start(), bus=bus, status=status
    )
    try:
        await asyncio.wait_for(status.listening.wait(), 5)
        result = await _speak(running.url, canvas="An answer.")
    finally:
        await running.stop()

    assert server.port == free_port
    assert _payload(result)["status"] == "queued"


def test_prepare_fails_on_a_broken_token_file_without_binding_the_port(tmp_path):
    token_file = tmp_path / "mcp_mode.token"
    token_file.write_text("", encoding="utf-8")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = probe.getsockname()[1]
    settings = McpModeSettings(port=free_port)

    with pytest.raises(McpTokenFileError) as raised:
        prepare_mcp_mode_server(settings, token_file, FakeVoiceGuide(), EventBus())

    assert raised.value.token_file == token_file
    bind_mcp_listener(free_port).close()


def test_a_port_error_carries_its_port():
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", 0))
    port = holder.getsockname()[1]
    try:
        with pytest.raises(McpPortUnavailableError) as raised:
            bind_mcp_listener(port)
    finally:
        holder.close()

    assert raised.value.port == port


# --- robustness --------------------------------------------------------------------

_SERVER_LOGGER = "jarvis.mcp_mode.server"


def _running_tasks_besides_sse_watcher() -> set[asyncio.Task]:
    # sse-starlette starts one shutdown poller per event loop and never ends it.
    return {
        task
        for task in asyncio.all_tasks()
        if task is not asyncio.current_task()
        and task.get_coro().__name__ != "_shutdown_watcher"
    }


async def _until(condition, timeout: float = 5) -> None:
    deadline = time.perf_counter() + timeout
    while not condition():
        if time.perf_counter() > deadline:
            raise AssertionError("condition never became true")
        await asyncio.sleep(0.01)


def test_the_session_manager_bounds_idle_sessions_and_their_number():
    mcp = build_speak_mcp(_SETTINGS, FakeVoiceGuide())
    mcp.streamable_http_app()

    assert mcp.session_manager.session_idle_timeout == 1800
    assert mcp.session_manager.max_sessions == 10000


async def test_cancelling_the_server_task_before_it_runs_releases_the_port():
    listener = bind_mcp_listener(0)
    port = listener.getsockname()[1]
    task = _build_server(listener).start()

    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task

    bind_mcp_listener(port).close()


@pytest.mark.parametrize("further_cancels", [1, 2])
async def test_further_cancels_during_shutdown_do_not_abort_it(further_cancels):
    stream_opened = asyncio.Event()

    async def on_response(response: httpx.Response) -> None:
        if response.request.method == "GET" and response.status_code == 200:
            stream_opened.set()

    async with _serving(FakeVoiceGuide()) as running:
        port = running.server.port
        # The client outlives its server here, so its own teardown may fail.
        with contextlib.suppress(Exception):
            async with _client(
                running.url, on_response=on_response, terminate_on_close=False
            ):
                await asyncio.wait_for(stream_opened.wait(), 5)
                running.task.cancel()
                for _ in range(further_cancels):
                    await asyncio.sleep(0.02)
                    running.task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await running.task
    await asyncio.sleep(0)

    assert running.task.cancelled()
    assert running.status.events == [
        McpServerStatusChanged(McpServerState.LISTENING, port=port),
        McpServerStatusChanged(McpServerState.STOPPED),
    ]
    assert _running_tasks_besides_sse_watcher() == set()
    bind_mcp_listener(port).close()


async def test_a_failure_mid_run_is_logged_at_once_and_leaves_nothing_running(
    monkeypatch, caplog
):
    fail = asyncio.Event()

    async def failing_main_loop(self) -> None:
        await fail.wait()
        raise RuntimeError("simulated uvicorn failure")

    monkeypatch.setattr(uvicorn.Server, "main_loop", failing_main_loop)
    bus = EventBus()
    status = ServerStatusLog(bus)
    listener = bind_mcp_listener(0)
    port = listener.getsockname()[1]
    server = McpModeServer(
        listener=listener,
        token=TOKEN,
        settings=_SETTINGS,
        voice_guide=FakeVoiceGuide(),
        bus=bus,
    )
    task = server.start()
    await asyncio.wait_for(status.listening.wait(), 5)

    fail.set()
    await _until(lambda: len(status.events) == 2)
    logged_by_then = [
        record
        for record in caplog.records
        if record.name == _SERVER_LOGGER and record.levelno == logging.ERROR
    ]
    with pytest.raises(RuntimeError, match="simulated uvicorn failure"):
        await task
    await asyncio.sleep(0)

    assert status.events[1] == McpServerStatusChanged(
        McpServerState.FAILED, reason="simulated uvicorn failure"
    )
    assert len(logged_by_then) == 1
    assert _running_tasks_besides_sse_watcher() == set()
    bind_mcp_listener(port).close()


async def test_a_stop_nobody_asked_for_is_logged_as_a_warning(monkeypatch, caplog):
    async def returning_main_loop(self) -> None:
        return None

    monkeypatch.setattr(uvicorn.Server, "main_loop", returning_main_loop)
    bus = EventBus()
    status = ServerStatusLog(bus)
    listener = bind_mcp_listener(0)
    server = McpModeServer(
        listener=listener,
        token=TOKEN,
        settings=_SETTINGS,
        voice_guide=FakeVoiceGuide(),
        bus=bus,
    )

    await asyncio.wait_for(server.start(), 5)

    assert [event.state for event in status.events] == [
        McpServerState.LISTENING,
        McpServerState.STOPPED,
    ]
    warnings = [
        record
        for record in caplog.records
        if record.name == _SERVER_LOGGER and record.levelno == logging.WARNING
    ]
    assert len(warnings) == 1


async def test_the_server_task_is_named_mcp_server():
    listener = bind_mcp_listener(0)
    task = _build_server(listener).start()

    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task

    assert task.get_name() == "mcp-server"


@pytest.mark.parametrize("failure_lands", ["after_the_cancel", "with_the_cancel"])
async def test_a_failure_during_a_requested_stop_still_shuts_uvicorn_down(
    monkeypatch, caplog, failure_lands
):
    fail = asyncio.Event()

    async def main_loop_failing_on_demand(self) -> None:
        await fail.wait()
        raise RuntimeError("simulated uvicorn failure")

    monkeypatch.setattr(uvicorn.Server, "main_loop", main_loop_failing_on_demand)
    bus = EventBus()
    status = ServerStatusLog(bus)
    listener = bind_mcp_listener(0)
    port = listener.getsockname()[1]
    server = McpModeServer(
        listener=listener,
        token=TOKEN,
        settings=_SETTINGS,
        voice_guide=FakeVoiceGuide(),
        bus=bus,
    )
    task = server.start()
    await asyncio.wait_for(status.listening.wait(), 5)

    task.cancel()
    if failure_lands == "after_the_cancel":
        await asyncio.sleep(0.05)
    fail.set()
    with contextlib.suppress(asyncio.CancelledError):
        await asyncio.wait_for(task, 5)
    await asyncio.sleep(0)
    gc.collect()

    assert task.cancelled()
    assert [event.state for event in status.events] == [
        McpServerState.LISTENING,
        McpServerState.FAILED,
    ]
    assert _running_tasks_besides_sse_watcher() == set()
    assert not any("never retrieved" in message for message in caplog.messages)
    bind_mcp_listener(port).close()


async def test_a_session_that_cannot_be_terminated_does_not_block_the_stop(
    monkeypatch,
):
    async def failing_terminate(self) -> None:
        raise RuntimeError("simulated terminate failure")

    monkeypatch.setattr(StreamableHTTPServerTransport, "terminate", failing_terminate)

    async with _serving(FakeVoiceGuide()) as running:
        port = running.server.port
        with contextlib.suppress(Exception):
            async with _client(running.url, terminate_on_close=False):
                await asyncio.wait_for(running.stop(), 5)
    await asyncio.sleep(0)

    assert running.task.cancelled()
    assert running.status.events[-1] == McpServerStatusChanged(McpServerState.STOPPED)
    assert _running_tasks_besides_sse_watcher() == set()
    bind_mcp_listener(port).close()
