import asyncio
import logging
import re
from dataclasses import replace

import pytest
from _mcp_mode_support import DERIVATIVE_TEXT, external_canvas_event

from jarvis.audio.tts_mute import TtsMuteState, TtsSpeechEnabledChanged
from jarvis.core.bus import EventBus
from jarvis.core.config import (
    LanCameraSource,
    McpSettings,
    MicrophoneSettings,
    PiperTtsSettings,
    Settings,
    SileroTtsSettings,
    UsbCameraSource,
    VadSettings,
    load_settings,
)
from jarvis.core.lifecycle import ModelRequestInput, ModelRequestPassKind
from jarvis.core.run_mode import RunMode, RunModePolicy
from jarvis.core.solo_session import SoloSessionChanged, SoloSessionState
from jarvis.dialog.response_mode import ResponseMode, ResponseModeState
from jarvis.dialog.thinking_mode import (
    ReasoningLevel,
    ReasoningLevelChanged,
    ReasoningLevelState,
)
from jarvis.dialog.voice_guide import VoiceGuidePhase, VoiceGuideQueueChanged
from jarvis.inputs.camera import (
    CameraCapture,
    CameraCaptureFailed,
    CameraError,
    CameraState,
    CameraStateChanged,
)
from jarvis.journal import JournalEvent, JournalSearchHit, JournalStore
from jarvis.journal.external_canvas import (
    MCP_CANVAS_SOURCE,
    SpeechOrigin,
    SpeechStatus,
)
from jarvis.mcp_mode.server import McpServerState, McpServerStatusChanged
from jarvis.personal_proxy.common.payload import DEFAULT_SYSTEM_PROMPT
from jarvis.tools.host import McpModuleStatus, ToolEnablementChanged
from jarvis.tools.registry import RegisteredTool, ToolRegistry
from jarvis.ui.contract import (
    DataLocality,
    DataSource,
    EventLevel,
    HealthStatus,
    ModelRequestItem,
    ModelRequestSummary,
    ModuleHealth,
    ModuleId,
    RuntimeState,
    SystemEvent,
    VisibilityMode,
)
from jarvis.ui.status_console import (
    INDEX_HTML,
    UI_DIR,
    MicrophoneOption,
    MicrophoneOptionsAvailable,
    ModelOptionsAvailable,
    StatusConsoleApi,
    StatusConsoleWindow,
    UiConfigSaved,
    _journal_session_title,
    config_values_payload,
    data_locality_payload,
    data_source_payload,
    journal_event_payload,
    journal_search_hit_payload,
    journal_session_payload,
    mcp_server_payload,
    mcp_state_payload,
    microphone_option_payload,
    model_request_log_payload,
    model_request_payload,
    module_health_payload,
    response_mode_payload,
    runtime_state_payload,
    system_event_payload,
    thinking_mode_payload,
    visibility_mode_payload,
    voice_guide_queue_payload,
)
from jarvis.ui.transport import ROUTES, UiStateStore
from jarvis.ui.visibility import VisibilityModeState

logger = logging.getLogger("test_status_console")


@pytest.mark.parametrize("state", list(RuntimeState))
def test_runtime_state_payload_covers_every_contract_state(state):
    payload = runtime_state_payload(state)

    assert payload["state"] == state.value
    assert payload["label"]  # every state has a non-empty label
    assert "substatus" in payload


def test_runtime_state_payload_uses_given_substatus_over_the_default():
    payload = runtime_state_payload(
        RuntimeState.ERROR, substatus="TTS: device not found"
    )

    assert payload["substatus"] == "TTS: device not found"


def test_an_mcp_session_is_titled_as_its_own_placeholder(tmp_path):
    session_id = "20260719-100000-ab12"
    store = JournalStore(tmp_path)
    store.append(
        external_canvas_event(
            session_id=session_id,
            timestamp="2026-07-19T10:00:00+01:00",
            speech_origin=SpeechOrigin.DERIVATIVE,
            speech_status=SpeechStatus.SPOKEN,
            derivative=DERIVATIVE_TEXT,
        )
    )
    summary = store.list_sessions()[0]

    payload = journal_session_payload(summary, store)

    # An --mcp-mode session has no user turn at all, so the voice-only
    # placeholder would name it a voice turn it never had.
    assert payload["title"] == "MCP session"
    assert payload["title_kind"] == "mcp_session"


def test_a_voice_only_session_keeps_the_voice_only_placeholder(tmp_path):
    session_id = "20260719-100000-ab12"
    store = JournalStore(tmp_path)
    store.append(
        JournalEvent(
            session_id=session_id,
            timestamp="2026-07-19T10:00:00+01:00",
            source="assistant",
            role="assistant",
            text="Ответ.",
            media=[],
            transcript=None,
        )
    )
    summary = store.list_sessions()[0]

    payload = journal_session_payload(summary, store)

    assert payload["title"] == "Voice turn"
    assert payload["title_kind"] == "voice_only"


def test_blank_context_session_title_is_not_voice_fallback(tmp_path):
    session_id = "20260719-100000-ab12"
    store = JournalStore(tmp_path)
    store.append(
        JournalEvent(
            session_id=session_id,
            timestamp="2026-07-19T10:00:00+01:00",
            source="context",
            role="system",
            text="Новый пустой контекст создан пользователем.",
            media=[],
            transcript=None,
            metadata={"kind": "new_context"},
        )
    )

    assert _journal_session_title(session_id, store) == "New context"


def test_blank_context_session_payload_carries_new_context_title_kind(tmp_path):
    session_id = "20260719-100000-ab12"
    store = JournalStore(tmp_path)
    store.append(
        JournalEvent(
            session_id=session_id,
            timestamp="2026-07-19T10:00:00+01:00",
            source="context",
            role="system",
            text="Новый пустой контекст создан пользователем.",
            media=[],
            transcript=None,
            metadata={"kind": "new_context"},
        )
    )
    summary = store.list_sessions()[0]

    payload = journal_session_payload(summary, store)

    assert payload["title"] == "New context"
    assert payload["title_kind"] == "new_context"


def test_external_canvas_feed_payload_carries_its_caller_and_speech():
    payload = journal_event_payload(_external_canvas_event(), _media_url)

    assert payload["source"] == MCP_CANVAS_SOURCE
    assert payload["metadata"]["caller"]["name"] == "claude-code"
    assert payload["metadata"]["speech_origin"] == "derivative"
    assert payload["metadata"]["speech_status"] == "muted"


def test_normal_assistant_feed_payload_carries_no_external_answer_fields():
    payload = journal_event_payload(_assistant_event(), _media_url)

    # The exact key set: an external answer needs nothing added to the feed
    # payload - source and the recorded metadata already carry everything the
    # row needs - so this payload's shape must not drift for normal turns.
    assert set(payload) == {
        "session_id",
        "timestamp",
        "source",
        "role",
        "text",
        "media",
        "transcript",
        "metadata",
    }
    assert payload["source"] == "assistant"
    assert payload["metadata"] == {}


def test_external_canvas_search_hit_payload_carries_its_caller():
    payload = journal_search_hit_payload(
        JournalSearchHit(
            session_id="20260719-100000-ab12",
            timestamp="2026-07-19T10:00:00+01:00",
            event_position=0,
            snippet="Реле перегрелось",
            source="mcp_canvas",
            caller_name="claude-code",
        )
    )

    assert payload["source"] == "mcp_canvas"
    assert payload["caller_name"] == "claude-code"


def test_assistant_search_hit_payload_names_no_caller():
    payload = journal_search_hit_payload(
        JournalSearchHit(
            session_id="20260719-100000-ab12",
            timestamp="2026-07-19T10:00:00+01:00",
            event_position=0,
            snippet="Реле перегрелось",
            source="assistant",
        )
    )

    assert payload["source"] == "assistant"
    assert payload["caller_name"] is None


def _media_url(event: JournalEvent, path: str) -> str:
    return f"/api/journal/media/{event.session_id}/{path}"


def _assistant_event() -> JournalEvent:
    return JournalEvent(
        session_id="20260719-100000-ab12",
        timestamp="2026-07-19T10:00:00+01:00",
        source="assistant",
        role="assistant",
        text="Реле перегрелось после обеда.",
        media=[],
        transcript=None,
        metadata={},
    )


def _external_canvas_event() -> JournalEvent:
    return external_canvas_event(
        session_id="20260719-100000-ab12",
        timestamp="2026-07-19T10:00:00+01:00",
        speech_origin=SpeechOrigin.DERIVATIVE,
        speech_status=SpeechStatus.MUTED,
        derivative=DERIVATIVE_TEXT,
    )


def test_mcp_server_payload_reports_a_listening_port():
    payload = mcp_server_payload(
        McpServerStatusChanged(McpServerState.LISTENING, port=8765)
    )

    assert payload == {"state": "listening", "port": 8765}


def test_mcp_server_payload_never_carries_the_failure_reason():
    """The reason is a raw English log string that names the token file's full
    path; the localized detail already travels as an ERROR system event."""
    payload = mcp_server_payload(
        McpServerStatusChanged(
            McpServerState.FAILED, reason="/home/user/.jarvis/mcp_mode.token"
        )
    )

    assert payload == {"state": "failed", "port": None}
    assert "reason" not in payload


def test_voice_guide_queue_payload_reports_length_and_the_phase():
    payload = voice_guide_queue_payload(
        VoiceGuideQueueChanged(length=2, phase=VoiceGuidePhase.SPEAKING)
    )

    assert payload == {"length": 2, "phase": "speaking"}


def test_the_snapshot_carries_explicit_initial_values_for_the_voice_guide_blocks():
    """The client renders both blocks from the snapshot before any event has
    arrived, so a missing key would leave it reading undefined."""
    snapshot = UiStateStore().snapshot()

    assert snapshot["mcp_server"] == {"state": "unknown", "port": None}
    assert snapshot["voice_guide_queue"] == {"length": 0, "phase": "idle"}


def test_module_health_payload_shape():
    health = ModuleHealth(
        module=ModuleId.TTS, status=HealthStatus.DEGRADED, detail="slow"
    )

    assert module_health_payload(health) == {
        "module": "tts",
        "status": "degraded",
        "detail": "slow",
    }


def test_data_locality_payload_shape():
    assert data_locality_payload(DataLocality.EXTERNAL) == {"locality": "external"}


def test_data_source_payload_shape():
    assert data_source_payload(DataSource.INTERNET) == {"source": "internet"}


def test_mcp_state_payload_groups_local_tools_apart_from_external_ones():
    """The MCP status line and button describe the MCP module, so only
    the tools that module governs may travel under them."""
    tools = (
        RegisteredTool("web_search", "Search", {}, "search", enabled=True),
        RegisteredTool(
            "remember",
            "Remember",
            {},
            "builtin",
            provider_kind="builtin",
            enabled=True,
        ),
    )

    payload = mcp_state_payload(McpModuleStatus.OFF, tools)

    assert payload["status"] == "off"
    assert payload["enabled"] is False
    assert [tool["name"] for tool in payload["tools"]] == ["web_search"]
    assert [tool["name"] for tool in payload["local_tools"]] == ["remember"]


def test_mcp_state_payload_keeps_builtin_tools_available_when_mcp_is_off():
    tools = (
        RegisteredTool("web_search", "Search", {}, "search", enabled=True),
        RegisteredTool(
            "remember",
            "Remember",
            {},
            "builtin",
            provider_kind="builtin",
            enabled=True,
        ),
    )

    off = mcp_state_payload(McpModuleStatus.OFF, tools)
    degraded = mcp_state_payload(McpModuleStatus.DEGRADED, tools)

    assert off["local_tools"][0]["available"] is True
    assert off["tools"][0]["available"] is False
    assert degraded["tools"][0]["available"] is True


def test_mcp_state_payload_carries_each_tool_description_for_the_tooltip():
    """The row shows a capability label, so the identifier and the tool's
    own description have to reach the UI to be shown on hover."""
    tools = (
        RegisteredTool(
            "capture_camera_image",
            "Capture one image from a named camera.",
            {},
            "builtin",
            provider_kind="builtin",
            enabled=False,
        ),
    )

    local = mcp_state_payload(McpModuleStatus.OFF, tools)["local_tools"]

    assert local[0]["name"] == "capture_camera_image"
    assert local[0]["description"] == "Capture one image from a named camera."


def test_model_request_payload_shape_contains_only_metadata():
    assert model_request_payload(
        ModelRequestSummary(
            timestamp=123.0,
            items=(
                ModelRequestItem(ModelRequestInput.AUDIO, audio_duration_seconds=4.25),
                ModelRequestItem(ModelRequestInput.SCREENSHOT),
            ),
            prompt_budget={
                "prompt_capacity_tokens": 49152,
                "available_prompt_tokens": 39936,
                "tool_result_reserve_tokens": 8192,
                "reasoning_generation_reserve_tokens": 16384,
                "estimator_safety_margin_tokens": 1024,
                "estimated_prompt_tokens": 24000,
                "headroom_tokens": 15936,
                "base_prompt_tokens": 1200,
                "recent_history_tokens": 20000,
                "retrieval_tokens": 800,
                "recent_history_message_count": 8,
                "retrieval_message_count": 1,
                "truncated_recent_history": True,
                "blank_context_cleared": False,
            },
        )
    ) == {
        "timestamp": 123.0,
        "items": [
            {"kind": "audio", "duration_seconds": 4.25},
            {"kind": "screenshot"},
        ],
        "prompt_budget": {
            "prompt_capacity_tokens": 49152,
            "available_prompt_tokens": 39936,
            "tool_result_reserve_tokens": 8192,
            "reasoning_generation_reserve_tokens": 16384,
            "estimator_safety_margin_tokens": 1024,
            "estimated_prompt_tokens": 24000,
            "headroom_tokens": 15936,
            "base_prompt_tokens": 1200,
            "recent_history_tokens": 20000,
            "retrieval_tokens": 800,
            "recent_history_message_count": 8,
            "retrieval_message_count": 1,
            "truncated_recent_history": True,
            "blank_context_cleared": False,
        },
    }


def test_model_request_payload_omits_pass_kind_for_a_primary_pass():
    payload = model_request_payload(
        ModelRequestSummary(
            timestamp=1.0, items=(), pass_kind=ModelRequestPassKind.PRIMARY
        )
    )

    assert "pass_kind" not in payload


def test_model_request_payload_tags_the_derivative_sub_pass():
    """story-v1.9.0 task 3: mode 3's derivative pass must be tagged so the
    panel does not read it as a second turn."""
    payload = model_request_payload(
        ModelRequestSummary(
            timestamp=1.0, items=(), pass_kind=ModelRequestPassKind.DERIVATIVE
        )
    )

    assert payload["pass_kind"] == "derivative"


def test_model_request_log_payload_carries_the_pass_kind_tag_through():
    payload = model_request_log_payload(
        ModelRequestSummary(
            timestamp=1.0, items=(), pass_kind=ModelRequestPassKind.DERIVATIVE
        )
    )

    assert payload["pass_kind"] == "derivative"


def test_system_event_payload_shape():
    event = SystemEvent(
        timestamp=1234.5,
        source="WARMUP",
        level=EventLevel.WARN,
        message="слишком долго",
    )

    assert system_event_payload(event) == {
        "timestamp": 1234.5,
        "source": "WARMUP",
        "level": "warn",
        "message": "слишком долго",
        "correlation_id": None,
    }


def test_visibility_mode_payload_shape():
    assert visibility_mode_payload(VisibilityMode.HIDDEN) == {"mode": "hidden"}


@pytest.mark.parametrize(
    "level,expected_is_enabled",
    [
        (ReasoningLevel.OFF, False),
        (ReasoningLevel.LOW, True),
        (ReasoningLevel.MEDIUM, True),
        (ReasoningLevel.HIGH, True),
    ],
)
def test_thinking_mode_payload_carries_level_and_derived_is_enabled(
    level, expected_is_enabled
):
    assert thinking_mode_payload(level) == {
        "level": level.value,
        "is_enabled": expected_is_enabled,
    }


@pytest.mark.parametrize(
    "mode", [ResponseMode.TEXT, ResponseMode.VOICE, ResponseMode.TEXT_VOICE]
)
def test_response_mode_payload_carries_the_mode_value(mode):
    assert response_mode_payload(mode) == {"mode": mode.value}


# --- config_values_payload (task 3b) ---------------------------------------


def test_config_values_payload_carries_the_persisted_response_mode():
    settings = _settings_with_response_mode("text_voice")

    payload = config_values_payload(settings)

    assert payload["response_mode"] == "text_voice"
    assert payload["response_mode_options"] == ["text", "voice", "text_voice"]


def test_config_values_payload_response_mode_is_the_persisted_default():
    """The stop-condition ambiguity in reverse: config_values_payload()
    takes a Settings snapshot and must report the *persisted default* the
    next launch starts in - the live value lives only in the separate
    response_mode state projection, never in this payload key."""
    settings = _settings_with_response_mode("voice")

    payload = config_values_payload(settings)

    assert payload["response_mode"] == "voice"
    assert payload["response_mode"] == settings.response.mode


def test_config_values_payload_carries_the_tts_language_mode_and_options():
    settings = replace(Settings(), tts=replace(Settings().tts, language_mode="request"))

    payload = config_values_payload(settings)

    assert payload["tts"]["language_mode"] == "request"
    assert payload["tts"]["language_mode_options"] == [
        "dynamic",
        "request",
        "ru",
        "en",
    ]


def _settings_with_response_mode(mode: str) -> Settings:
    return replace(Settings(), response=replace(Settings().response, mode=mode))


# --- StatusConsoleApi (task-ui-04: JS -> Python bridge) ---------------------


class _FakeHistory:
    def __init__(self) -> None:
        self.cleared = False

    def clear(self) -> None:
        self.cleared = True


class _FakeMcpHost:
    def __init__(self) -> None:
        self.status = McpModuleStatus.OFF
        self.registry = ToolRegistry()
        self.tool_toggles: list[tuple[str, bool]] = []

    @property
    def enabled(self) -> bool:
        return self.status in {McpModuleStatus.ON, McpModuleStatus.DEGRADED}

    async def enable(self) -> None:
        self.status = McpModuleStatus.DEGRADED

    async def disable(self) -> None:
        self.status = McpModuleStatus.OFF

    def set_tool_enabled(self, name: str, enabled: bool) -> bool:
        self.tool_toggles.append((name, enabled))
        return True


@pytest.mark.asyncio
async def test_mcp_control_applies_live_then_persists_authoritative_state(tmp_path):
    bus = EventBus()
    host = _FakeMcpHost()
    ui_config_path = tmp_path / "config.ui.toml"
    api = StatusConsoleApi(
        thinking_mode=ReasoningLevelState(bus=bus),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        loop=asyncio.get_running_loop(),
        settings=Settings(mcp=McpSettings(enabled=False)),
        ui_config_path=ui_config_path,
        mcp_host=host,
    )

    api.set_mcp_enabled(True)
    await asyncio.sleep(0.05)

    assert host.status is McpModuleStatus.DEGRADED
    contents = ui_config_path.read_text(encoding="utf-8")
    assert "[mcp]\nenabled = true" in contents
    assert "[backend]" not in contents
    assert "[microphone]" not in contents
    assert "[ui]" not in contents
    assert "[vad]" not in contents
    assert "[tts" not in contents
    assert (
        load_settings(
            tmp_path / "does-not-exist.toml", ui_path=ui_config_path
        ).mcp.enabled
        is True
    )

    api.set_mcp_enabled(False)
    await asyncio.sleep(0.05)

    assert host.status is McpModuleStatus.OFF
    assert (
        load_settings(
            tmp_path / "does-not-exist.toml", ui_path=ui_config_path
        ).mcp.enabled
        is False
    )


def test_tool_enabled_control_reaches_mcp_host_registry_owner():
    bus = EventBus()
    host = _FakeMcpHost()
    api = StatusConsoleApi(
        thinking_mode=ReasoningLevelState(bus=bus),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        mcp_host=host,
    )

    api.set_tool_enabled("remember", False)

    assert host.tool_toggles == [("remember", False)]


@pytest.mark.asyncio
async def test_camera_toggle_probes_before_enabling_and_publishes_state():
    class ProbeBackend:
        def probe_usb(self, device_index: int) -> None:
            assert device_index == 0

        def capture_usb(self, *args: object) -> bytes:
            raise AssertionError("toggle must probe, not capture")

    bus = EventBus()
    events: list[CameraStateChanged] = []
    bus.subscribe(CameraStateChanged, lambda event: events.append(event))
    host = _FakeMcpHost()
    state = CameraState()
    api = StatusConsoleApi(
        thinking_mode=ReasoningLevelState(bus=bus),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        loop=asyncio.get_running_loop(),
        mcp_host=host,
        camera_state=state,
        camera_capture=CameraCapture(Settings().camera, state, ProbeBackend()),
    )

    api.set_tool_enabled("capture_camera_image", True)
    await asyncio.sleep(0.05)

    assert state.enabled is True
    assert host.tool_toggles == [("capture_camera_image", True)]
    assert events == [CameraStateChanged(True)]


@pytest.mark.asyncio
async def test_camera_toggle_failure_keeps_tool_disabled_and_publishes_failure():
    class MissingCameraBackend:
        def probe_usb(self, device_index: int) -> None:
            del device_index
            raise CameraError("missing")

        def capture_usb(self, *args: object) -> bytes:
            raise AssertionError("toggle must probe, not capture")

    bus = EventBus()
    failures: list[CameraCaptureFailed] = []
    bus.subscribe(CameraCaptureFailed, lambda event: failures.append(event))
    host = _FakeMcpHost()
    state = CameraState()
    api = StatusConsoleApi(
        thinking_mode=ReasoningLevelState(bus=bus),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        loop=asyncio.get_running_loop(),
        mcp_host=host,
        camera_state=state,
        camera_capture=CameraCapture(Settings().camera, state, MissingCameraBackend()),
    )

    api.set_tool_enabled("capture_camera_image", True)
    await asyncio.sleep(0.05)

    assert state.enabled is False
    assert host.tool_toggles == [("capture_camera_image", False)]
    assert failures == [CameraCaptureFailed()]


async def test_api_methods_are_a_no_op_before_set_loop_is_called():
    """Chicken-and-egg ordering (see StatusConsoleApi's docstring):
    the control client may send a command before the real asyncio loop exists.
    Nothing should raise, and nothing should happen,
    until set_loop() runs."""
    thinking_mode = ReasoningLevelState(bus=EventBus())
    api = StatusConsoleApi(
        thinking_mode=thinking_mode,
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
    )

    api.toggle_thinking()
    api.set_reasoning_level("high")
    api.reset_context()
    api.reset_module("backend")
    api.request_shutdown()
    await asyncio.sleep(0.05)

    assert thinking_mode.level is ReasoningLevel.OFF


@pytest.mark.parametrize(
    ("method_name", "bad_value"),
    [
        ("set_reasoning_level", "max"),
        ("reset_module", "not-a-real-module"),
        ("set_visibility_mode", "invisible"),
    ],
)
async def test_direct_call_with_an_unknown_value_raises_value_error(
    method_name, bad_value
):
    """task-v1.5.1-2: the old "log a warning and silently return" guard
    carried a stale justification (the pywebview js_api bridge removed in
    v1.2.10). The WS control path rejects unknown values one layer up as
    a ProtocolError (see test_ui_transport.py); a direct programmatic
    call now fails loudly instead of silently doing nothing."""
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
    )

    with pytest.raises(ValueError):
        getattr(api, method_name)(bad_value)


def test_api_methods_are_a_safe_no_op_after_the_loop_has_closed():
    """Regression for a real live-session bug (2026-07-07): after a
    successful shutdown, a duplicate UI call can still race with the
    already-closed asyncio loop. This used to crash with "RuntimeError:
    Event loop is closed" raised synchronously inside pywebview's own
    dispatch thread (call_soon_threadsafe() -> _check_closed()), at the
    time reachable through the since-removed js_api bridge. The guard is
    still required: pywebview's GUI thread calls request_shutdown()
    directly via the window's native on_closed hook (task-v1.5.1-2
    resolution), and that path must never raise into pywebview. No await
    here: everything must return immediately without ever touching the
    closed loop."""
    closed_loop = asyncio.new_event_loop()
    closed_loop.close()
    thinking_mode = ReasoningLevelState(bus=EventBus())
    api = StatusConsoleApi(
        thinking_mode=thinking_mode,
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
        loop=closed_loop,
        shutdown_event=asyncio.Event(),
    )

    api.toggle_thinking()
    api.set_reasoning_level("high")
    api.reset_context()
    api.reset_module("backend")
    api.set_visibility_mode("open")
    api.request_shutdown()
    api.request_model_options()
    api.request_microphone_options()
    api.save_config_selection("model", "device")

    assert thinking_mode.level is ReasoningLevel.OFF


async def test_toggle_thinking_schedules_a_real_toggle_after_set_loop():
    bus = EventBus()
    thinking_mode = ReasoningLevelState(bus=bus)
    api = StatusConsoleApi(
        thinking_mode=thinking_mode,
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
    )
    api.set_loop(asyncio.get_running_loop())

    api.toggle_thinking()
    await asyncio.sleep(0.05)

    assert thinking_mode.level is ReasoningLevel.LOW


@pytest.mark.parametrize(
    "trigger",
    ["toggle_thinking", "set_reasoning_level"],
)
async def test_status_console_api_reasoning_level_changes_are_tagged_ui_not_hotkey(
    trigger,
):
    """Regression (live human check, 2026-07-13): both StatusConsoleApi
    entry points - the touchstrip/compat cycle and Control Center's direct
    selection - go through this API, never through the global hotkey, so
    the resulting event must carry source="UI", not the hotkey's tag."""
    bus = EventBus()
    thinking_mode = ReasoningLevelState(bus=bus)
    received: list[ReasoningLevelChanged] = []

    async def on_event(event: ReasoningLevelChanged) -> None:
        received.append(event)

    bus.subscribe(ReasoningLevelChanged, on_event)
    api = StatusConsoleApi(
        thinking_mode=thinking_mode,
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
    )
    api.set_loop(asyncio.get_running_loop())

    if trigger == "toggle_thinking":
        api.toggle_thinking()
    else:
        api.set_reasoning_level("medium")
    await asyncio.sleep(0.05)

    assert len(received) == 1
    assert received[0].source == "UI"


async def test_reset_context_clears_history_and_publishes_an_info_event():
    bus = EventBus()
    received: list[SystemEvent] = []

    async def on_event(event: SystemEvent) -> None:
        received.append(event)

    bus.subscribe(SystemEvent, on_event)
    history = _FakeHistory()
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=history,
        bus=bus,
        logger=logger,
    )

    api.reset_context()
    await asyncio.sleep(0.05)

    assert history.cleared is True
    assert len(received) == 1
    assert received[0].level is EventLevel.INFO


@pytest.mark.parametrize("module", list(ModuleId))
async def test_reset_module_never_claims_success_and_reports_a_warn_event(module):
    bus = EventBus()
    received: list[SystemEvent] = []

    async def on_event(event: SystemEvent) -> None:
        received.append(event)

    bus.subscribe(SystemEvent, on_event)
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
    )

    api.reset_module(module.value)
    await asyncio.sleep(0.05)

    assert len(received) == 1
    assert received[0].level is EventLevel.WARN
    assert "успеш" not in received[0].message.lower()


async def test_set_visibility_mode_changes_state_and_publishes_a_system_event():
    bus = EventBus()
    received: list[SystemEvent] = []

    async def on_event(event: SystemEvent) -> None:
        received.append(event)

    bus.subscribe(SystemEvent, on_event)
    visibility_mode = VisibilityModeState(bus=bus)
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        visibility_mode=visibility_mode,
    )

    api.set_visibility_mode("hidden")
    await asyncio.sleep(0.05)

    assert visibility_mode.mode is VisibilityMode.HIDDEN
    assert len(received) == 1
    assert received[0].level is EventLevel.INFO


async def test_set_visibility_mode_to_the_current_mode_does_not_publish():
    bus = EventBus()
    received: list[SystemEvent] = []

    async def on_event(event: SystemEvent) -> None:
        received.append(event)

    bus.subscribe(SystemEvent, on_event)
    visibility_mode = VisibilityModeState(bus=bus)  # starts OPEN
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        visibility_mode=visibility_mode,
    )

    api.set_visibility_mode("open")  # already OPEN
    await asyncio.sleep(0.05)

    assert received == []


@pytest.mark.parametrize(
    "level_value,expected_level",
    [
        ("off", ReasoningLevel.OFF),
        ("low", ReasoningLevel.LOW),
        ("medium", ReasoningLevel.MEDIUM),
        ("high", ReasoningLevel.HIGH),
    ],
)
async def test_set_reasoning_level_accepts_every_product_value(
    level_value, expected_level
):
    thinking_mode = ReasoningLevelState(bus=EventBus())
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=thinking_mode,
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
    )

    api.set_reasoning_level(level_value)
    await asyncio.sleep(0.05)

    assert thinking_mode.level is expected_level


async def test_set_reasoning_level_with_unknown_value_does_not_change_state():
    """The real protocol-error rejection for an unknown level happens one
    layer up, in UiTransportServer._set_reasoning_level() (see
    test_ui_transport.py) - a WS client gets a ProtocolError, not a silent
    no-op. Since task-v1.5.1-2, a direct call with a bad value raises
    ValueError (the old silent warn-and-return guard carried a stale
    pywebview-bridge justification); either way, engine state must not
    change."""
    thinking_mode = ReasoningLevelState(bus=EventBus())
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=thinking_mode,
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
    )

    with pytest.raises(ValueError):
        api.set_reasoning_level("max")  # not a supported product value
    await asyncio.sleep(0.05)

    assert thinking_mode.level is ReasoningLevel.OFF


async def test_hotkey_cycle_after_a_direct_control_center_selection_continues_from_it():
    """story-v1.3.1 task 3 acceptance criterion: Control Center's
    set_reasoning_level and the global hotkey's cycle_level() share one
    ReasoningLevelState (constructed once in build_app()'s composition
    root), so a hotkey cycle right after a direct selection must continue
    the off -> low -> medium -> high -> off order from the selected level,
    not from wherever the hotkey last left off. The hotkey callback itself
    only ever calls cycle_level() (see run_hotkey_listener) - exercised
    directly here rather than through a fake keyboard provider, since that
    binding is already covered by test_thinking_mode.py."""
    thinking_mode = ReasoningLevelState(bus=EventBus())
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=thinking_mode,
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
    )

    api.set_reasoning_level("medium")
    await asyncio.sleep(0.05)
    assert thinking_mode.level is ReasoningLevel.MEDIUM

    await thinking_mode.cycle_level(
        source="HOTKEY"
    )  # what the hotkey callback triggers

    assert thinking_mode.level is ReasoningLevel.HIGH


# --- response mode (story-v1.9.0 task 2) ------------------------------------


@pytest.mark.parametrize(
    "mode_value,expected_mode",
    [
        ("text", ResponseMode.TEXT),
        ("voice", ResponseMode.VOICE),
        ("text_voice", ResponseMode.TEXT_VOICE),
    ],
)
async def test_set_response_mode_accepts_every_product_value(mode_value, expected_mode):
    response_mode = ResponseModeState(bus=EventBus())
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        response_mode=response_mode,
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
    )

    api.set_response_mode(mode_value)
    await asyncio.sleep(0.05)

    assert response_mode.mode is expected_mode


async def test_set_response_mode_with_unknown_value_does_not_change_state():
    """Mirrors set_reasoning_level's own contract: the real ProtocolError
    rejection for an unknown mode happens one layer up, in
    UiTransportServer._set_response_mode() (see test_ui_transport.py); a
    direct call with a bad value raises ValueError and engine state must
    not change."""
    response_mode = ResponseModeState(bus=EventBus())
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        response_mode=response_mode,
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
    )

    with pytest.raises(ValueError):
        api.set_response_mode("spoken")  # not a supported product value
    await asyncio.sleep(0.05)

    assert response_mode.mode is ResponseMode.TEXT


async def test_set_response_mode_does_not_write_the_config_file_itself(tmp_path):
    """Unlike set_mcp_enabled (which persists directly), set_response_mode()
    only updates engine state and publishes ResponseModeChanged - the write
    to config.ui.toml happens exactly once, in app.py's
    _on_response_mode_changed() bus handler (see test_main.py), regardless
    of which channel (hotkey or UI) triggered the change (review finding,
    task-v1.9.0-2)."""
    response_mode = ResponseModeState(bus=EventBus())
    ui_config_path = tmp_path / "config.ui.toml"
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        response_mode=response_mode,
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
        ui_config_path=ui_config_path,
    )

    api.set_response_mode("voice")
    await asyncio.sleep(0.05)

    assert response_mode.mode is ResponseMode.VOICE
    assert not ui_config_path.exists()


async def test_request_shutdown_sets_the_given_event_and_publishes_an_info_event():
    bus = EventBus()
    received: list[SystemEvent] = []

    async def on_event(event: SystemEvent) -> None:
        received.append(event)

    bus.subscribe(SystemEvent, on_event)
    shutdown_event = asyncio.Event()
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        shutdown_event=shutdown_event,
    )

    api.request_shutdown()
    await asyncio.sleep(0.05)

    assert shutdown_event.is_set()
    assert len(received) == 1
    assert received[0].level is EventLevel.INFO


async def test_set_shutdown_event_wires_up_a_previously_unset_api():
    """Mirrors set_loop()'s own chicken-and-egg ordering test: main.py's
    real StatusConsoleApi is constructed (create_live_status_console())
    before run() creates the real shutdown_event, so set_shutdown_event()
    must be able to wire it up after construction, not only via the
    constructor kwarg."""
    shutdown_event = asyncio.Event()
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
    )

    api.set_shutdown_event(shutdown_event)
    api.request_shutdown()
    await asyncio.sleep(0.05)

    assert shutdown_event.is_set()


async def test_request_shutdown_is_a_no_op_without_a_shutdown_event_even_with_a_loop():
    """set_loop() alone is not enough - request_shutdown() must not raise
    or silently swallow the request if set_shutdown_event() was never
    called (e.g. a live_console built without going through main.py's
    run()); it must simply do nothing, the same "no-op until fully wired"
    rule set_loop()'s own docstring already promises for every method."""
    shutdown_event_never_set = asyncio.Event()
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
    )

    api.request_shutdown()
    await asyncio.sleep(0.05)

    assert shutdown_event_never_set.is_set() is False


def test_index_html_has_no_hardcoded_model_name():
    html = INDEX_HTML.read_text(encoding="utf-8")

    assert "gemma" not in html.lower()


def test_index_html_has_no_google_fonts_or_cdn_reference():
    html = INDEX_HTML.read_text(encoding="utf-8")

    assert "fonts.googleapis.com" not in html
    assert "http://" not in html
    assert "https://" not in html


def test_style_css_has_no_network_loaded_assets():
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")

    assert "@import" not in css
    assert "http://" not in css
    assert "https://" not in css


def test_style_css_gives_warming_a_distinct_color_from_error_and_speaking():
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")

    def live_color_for(state: str) -> str:
        marker = f'html[data-state="{state}"]'
        start = css.index(marker)
        line_end = css.index("}", start)
        rule = css[start:line_end]
        color_start = rule.index("--live:") + len("--live:")
        return rule[color_start : rule.index(";", color_start)].strip()

    warming_color = live_color_for("warming")
    error_color = live_color_for("error")
    speaking_color = live_color_for("speaking")

    assert warming_color != error_color
    assert warming_color != speaking_color


def test_style_css_has_a_narrow_width_media_query():
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")

    assert "@media" in css
    assert "grid-template-areas" in css.split("@media", 1)[1]


def test_app_js_clears_module_detail_when_payload_detail_is_empty():
    js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    assert 'const detail = module === "backend" && _modelLabel ? ' in js
    assert "meta.textContent = _moduleDetail(module, detail);" in js
    assert "if (payload.detail)" not in js


def test_index_html_has_a_real_events_panel_not_a_placeholder():
    html = INDEX_HTML.read_text(encoding="utf-8")

    assert 'id="logList"' in html
    assert "task-ui-03" not in html


def test_app_js_caps_the_number_of_rendered_log_entries():
    js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    assert "MAX_LOG_ENTRIES" in js
    assert "while (list.children.length > MAX_LOG_ENTRIES)" in js
    assert "list.removeChild(list.lastChild)" in js


def test_style_css_gives_error_and_warn_log_levels_distinct_colors():
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")

    def color_for_level(level: str) -> str:
        marker = f'.log-entry[data-level="{level}"] .log-msg'
        start = css.index(marker)
        rule_start = css.index("{", start)
        rule_end = css.index("}", rule_start)
        rule = css[rule_start:rule_end]
        color_start = rule.index("color:") + len("color:")
        return rule[color_start : rule.index(";", color_start)].strip()

    assert color_for_level("warn") != color_for_level("error")


def test_index_html_has_a_real_reasoning_level_toggle_not_a_disabled_placeholder():
    html = INDEX_HTML.read_text(encoding="utf-8")

    assert 'id="reasoningLevelToggle"' in html
    for level in ("off", "low", "medium", "high"):
        assert f'data-level="{level}"' in html
        assert f"setReasoningLevel('{level}')" in html
    assert "task-ui-04" not in html
    assert "placeholder-switch" not in html
    # Scoped to the think-card block, not the whole page: story-v1.2.4-
    # task-3's Apply button is legitimately disabled elsewhere until its
    # dropdowns actually load (a real fix, not a placeholder leftover) -
    # a blanket "disabled" not in html check would misfire on that.
    think_card_start = html.index('<div class="think-card">')
    action_row_start = html.index('<div class="action-row">', think_card_start)
    think_card_html = html[think_card_start:action_row_start]
    assert "disabled" not in think_card_html


def test_reasoning_level_toggle_has_no_optimistic_initial_selection():
    """Stop condition: 'UI controls can become selected before authoritative
    state arrives'. Reopening the Status Console while Jarvis keeps running
    at a non-off level must not flash "Off" as selected before the real
    snapshot corrects it - so the static markup must not preselect any
    button; applyThinkingMode() is the only thing that ever adds "sel"."""
    html = INDEX_HTML.read_text(encoding="utf-8")

    toggle_start = html.index('id="reasoningLevelToggle"')
    toggle_end = html.index("</div>", toggle_start)
    toggle_html = html[toggle_start:toggle_end]
    assert "sel" not in toggle_html


def test_set_reasoning_level_sends_the_control_command_with_the_clicked_level():
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    assert "function setReasoningLevel(levelValue)" in app_js
    assert '_sendControl("set_reasoning_level", { level: levelValue })' in app_js


def test_response_mode_toggle_buttons_send_the_control_command_with_the_clicked_mode():
    """task 3b: the Status-tab live toggle mirrors the reasoning-level
    radiogroup's interaction shape - a button's onclick sends the requested
    mode via the same set_response_mode control message the drop-down used
    to call, and never updates the DOM itself (confirmed-push-only)."""
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    assert "function setResponseMode(modeValue)" in app_js
    set_start = app_js.index("function setResponseMode(modeValue)")
    set_end = app_js.index("\n}\n", set_start)
    body = app_js[set_start:set_end]
    assert '_sendControl("set_response_mode", { mode: modeValue })' in body
    # Non-optimistic rule: the click handler itself must not touch "sel".
    assert "classList" not in body


def test_status_tab_has_a_live_response_mode_button_group_like_the_reasoning_toggle():
    """task 3b: the live response-mode toggle is a role="radiogroup" of
    three buttons next to the reasoning-level card, mirroring
    #reasoningLevelToggle structurally; no optimistic preselection in
    markup - applyResponseMode() is the only thing that ever adds "sel"."""
    html = INDEX_HTML.read_text(encoding="utf-8")

    assert 'id="responseModeToggle"' in html
    toggle_start = html.index('id="responseModeToggle"')
    toggle_end = html.index("</div>", toggle_start)
    toggle_html = html[toggle_start:toggle_end]
    assert 'role="radiogroup"' in html[toggle_start - 200 : toggle_end]
    assert "sel" not in toggle_html
    for mode in ("text", "voice", "text_voice"):
        assert f'data-mode="{mode}"' in toggle_html
        assert f"setResponseMode('{mode}')" in toggle_html


def test_response_mode_control_is_a_select_in_the_settings_form():
    """task 3b: the Settings drop-down stays a <select> - it is now an
    ordinary restart-to-apply batch field like model/microphone/ui_language,
    wired into the same config-form onchange/applyConfigSelection() flow
    instead of the live setResponseMode() path."""
    html = INDEX_HTML.read_text(encoding="utf-8")

    assert '<select id="responseModeSelect"' in html
    select_start = html.index('id="responseModeSelect"')
    select_end = html.index("</select>", select_start)
    select_html = html[select_start:select_end]
    assert 'onchange="onConfigInputChanged()"' in select_html
    assert 'value="text"' in select_html
    assert 'value="voice"' in select_html
    assert 'value="text_voice"' in select_html


def test_apply_config_selection_sends_the_form_response_mode():
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    start = app_js.index("function applyConfigSelection()")
    body = app_js[start : app_js.index("\n}", start)]

    assert 'response_mode: document.getElementById("responseModeSelect").value' in body


def test_apply_config_values_populates_the_response_mode_select_from_the_payload():
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    start = app_js.index("function applyConfigValues(payload)")
    body = app_js[start : app_js.index("\n}\n", start)]

    assert "payload.response_mode_options" in body
    assert "payload.response_mode" in body


def test_tts_language_mode_control_is_a_select_in_the_settings_form():
    html = INDEX_HTML.read_text(encoding="utf-8")

    select_start = html.index('<select id="ttsLanguageModeSelect"')
    select_html = html[select_start : html.index("</select>", select_start)]
    assert 'onchange="onConfigInputChanged()"' in select_html
    for mode in ("dynamic", "request", "ru", "en"):
        assert f'value="{mode}"' in select_html


def test_apply_config_selection_sends_the_form_tts_language_mode():
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    start = app_js.index("function applyConfigSelection()")
    body = app_js[start : app_js.index("\n}", start)]

    assert (
        'tts_language_mode: document.getElementById("ttsLanguageModeSelect").value'
        in body
    )


def test_apply_config_values_populates_the_tts_language_mode_select():
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    start = app_js.index("function applyConfigValues(payload)")
    body = app_js[start : app_js.index("\n}\n", start)]

    assert "payload.tts.language_mode_options" in body
    assert "payload.tts.language_mode" in body


def test_apply_response_mode_drives_the_status_tab_buttons_not_the_select():
    """The confirmed ResponseModeChanged push may only ever highlight the
    live Status-tab button group - touching the Settings drop-down from the
    live path is exactly the coupling task 3b splits (settings selection is
    seeded by applyConfigValues() from config_values, not by the live push)."""
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    start = app_js.index("function applyResponseMode(payload)")
    body = app_js[start : app_js.index("\n}\n", start)]

    assert "responseModeSelect" not in body
    assert 'querySelectorAll("#responseModeToggle button")' in body
    assert 'syncRadioGroup(document.getElementById("responseModeToggle"))' in body


def test_status_tab_response_mode_toggle_is_in_the_radio_group_foundation():
    """interaction.js's roving tabindex/arrow-key behavior must cover the
    new group at first paint, same as the reasoning-level toggle."""
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    assert 'initRadioGroup(document.getElementById("responseModeToggle"));' in app_js
    assert 'syncRadioGroup(document.getElementById("responseModeToggle"));' in app_js


def test_desktop_reasoning_level_selection_updates_only_from_the_payload():
    """task 4 item 3 / stop condition: never optimistic on click - the
    selected button changes only inside applyThinkingMode(), driven by the
    authoritative snapshot/delta, not inside setReasoningLevel()'s click
    handler itself."""
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    set_level_start = app_js.index("function setReasoningLevel(")
    set_level_end = app_js.index("\n}\n", set_level_start)
    assert "classList" not in app_js[set_level_start:set_level_end]

    assert "REASONING_LEVELS.includes(payload.level)" in app_js
    assert "button.dataset.level === payload.level" in app_js


def test_the_voice_guide_block_is_rendered_only_in_mcp_run_mode():
    """In NORMAL run mode nothing is created at all: there is no voice guide
    server and no queue, so a block would only ever be a stale truth."""
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    body = app_js.split("function renderVoiceGuideBlock(")[1].split("\n}")[0]
    card = app_js.split("function _voiceGuideCard(")[1].split("\n}")[0]

    assert 'data-run-mode") !== RUN_MODE.MCP' in body
    assert "return;" in body
    assert body.index("return;") < body.index("_voiceGuideCard()")
    assert 'document.createElement("section")' in card


def test_the_run_mode_and_external_source_vocabulary_lives_in_one_js_contract():
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    contract_js = (UI_DIR / "contract.js").read_text(encoding="utf-8")

    assert (
        'const RUN_MODE = { NORMAL: "normal", MCP: "mcp", '
        'PERSONAL_PROXY: "personal_proxy" };'
    ) in contract_js
    assert 'const MCP_CANVAS_SOURCE = "mcp_canvas";' in contract_js
    # Both surfaces compare against the constants, never against a literal.
    for function_body in (
        app_js.split("function applyRunMode(")[1].split("\n}")[0],
        app_js.split("function renderVoiceGuideBlock(")[1].split("\n}")[0],
        app_js.split("function _journalExternalAnswerLabel(")[1].split("\n}")[0],
        app_js.split("function _journalExternalAnswerDetail(")[1].split("\n}")[0],
    ):
        assert '"mcp"' not in function_body
    for filename in ("app.js", "touchstrip.js"):
        source = (UI_DIR / filename).read_text(encoding="utf-8")
        assert '"mcp_canvas"' not in source, filename


def test_the_js_contract_run_mode_and_source_match_python():
    """Same guard as test_ui_qa.py's RUNTIME_STATES check: the JS mirror is a
    hand-written copy, so it is pinned to the Python values it mirrors."""
    contract_js = (UI_DIR / "contract.js").read_text(encoding="utf-8")

    run_mode = re.search(r"const RUN_MODE = \{(.*?)\};", contract_js, re.S)
    assert run_mode is not None
    assert re.findall(r': "([a-z_]+)"', run_mode.group(1)) == [
        mode.value for mode in RunMode
    ]
    source = re.search(r'const MCP_CANVAS_SOURCE = "(\w+)";', contract_js)
    assert source is not None
    assert source.group(1) == MCP_CANVAS_SOURCE


def test_a_failed_voice_guide_server_points_at_the_event_log_instead_of_a_reason():
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    body = app_js.split("function renderVoiceGuideBlock(")[1].split("\n}")[0]
    assert "server.reason" not in body
    assert 'server.state === "failed"' in body
    assert 'uiString("voice_guide_server_failed_note")' in body
    strings_js = (UI_DIR / "strings.js").read_text(encoding="utf-8")
    assert strings_js.count("voice_guide_server_failed_note:") == 2


def test_the_queue_row_reads_the_phase_from_the_payload():
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    body = app_js.split("function _voiceGuideQueueText(")[1].split("\n}")[0]

    assert 'queue.phase === "speaking"' in body
    assert "queue.in_flight" not in body
    assert 'uiString("voice_guide_queue_speaking")' in body


def test_the_voice_guide_block_drops_the_queue_in_hidden_mode():
    """The queue counts what Jarvis is about to say out loud, so Hidden drops
    it the way it drops the Journal; the server's own line stays, like the rest
    of the Status tab."""
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    visibility = app_js.split("function applyVisibilityMode(")[1].split("\n}")[0]

    assert 'if (payload.mode === "hidden") _clearVoiceGuideBlock();' in visibility
    clear = app_js.split("function _clearVoiceGuideBlock(")[1].split("\n}")[0]
    assert "_voiceGuideQueue = null;" in clear
    assert "renderVoiceGuideBlock()" in clear


def test_voice_guide_strings_present_in_both_languages():
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    strings_js = (UI_DIR / "strings.js").read_text(encoding="utf-8")

    for key in (
        "voice_guide_block_title",
        "voice_guide_server_label",
        "voice_guide_port_label",
        "voice_guide_queue_label",
        "voice_guide_queue_speaking",
        "voice_guide_server_unknown",
        "voice_guide_server_listening",
        "voice_guide_server_stopped",
        "voice_guide_server_failed",
        "voice_guide_server_failed_note",
    ):
        assert strings_js.count(key + ":") == 2, key
    assert 'uiString("voice_guide_block_title")' in app_js


def test_modules_panel_is_rendered_from_the_shared_module_contract():
    html = INDEX_HTML.read_text(encoding="utf-8")
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    assert 'id="modulesPanel"' in html
    assert 'id="chip-backend"' not in html
    assert "for (const module of MODULE_IDS)" in app_js
    assert 'status: "unavailable"' in app_js


def test_last_model_request_renders_the_timestamp_before_metadata():
    html = INDEX_HTML.read_text(encoding="utf-8")
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    assert 'id="lastRequestList"' in html
    assert "function applyLastModelRequest(payload)" in app_js
    assert 'formatLogTime(payload.timestamp) + " - "' in app_js
    assert 'uiString("last_request_" + item.kind)' in app_js


def test_app_js_renders_request_log_entries_from_the_catalog():
    """story-v1.6.4-task-2: SystemEvent.message is a free-form engine
    string the panel prints verbatim, so a pre-rendered request line would
    be English forever. The entry arrives typed and the UI localizes it
    from the same last_request_* keys the chip strip uses."""
    js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    start = js.index("function appendSystemEvent")
    body = js[start : js.index("\n}\n", start)]

    assert 'payload.entry === "model_request"' in body
    assert "_appendModelRequestEntry(payload)" in body

    entry_start = js.index("function _appendModelRequestEntry")
    entry_body = js[entry_start : js.index("\n}\n", entry_start)]
    assert "_requestItemText" in entry_body
    assert 'uiString("log_source_model_request")' in entry_body
    assert "payload.message" not in entry_body


def test_app_js_renders_a_modality_through_one_shared_formatter():
    """The chip strip and the log entry describe the same fact; two
    renderers would drift into two wordings for one modality."""
    js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    start = js.index("function _requestItemText")
    body = js[start : js.index("\n}\n", start)]

    assert 'uiString("last_request_" + item.kind)' in body
    assert "_AUDIO_DURATION_KINDS.has(item.kind)" in body

    strip_start = js.index("function applyLastModelRequest")
    strip_body = js[strip_start : js.index("\n}\n", strip_start)]
    entry_start = js.index("function _appendModelRequestEntry")
    entry_body = js[entry_start : js.index("\n}\n", entry_start)]
    assert "_requestItemText" in strip_body
    assert "_requestItemText" in entry_body


def test_derivative_pass_is_tagged_in_the_chip_strip_and_the_events_panel():
    """story-v1.9.0 task 3: mode 3's derivative sub-pass carries no
    modality items of its own, so both renderers must read pass_kind
    rather than silently rendering a blank row."""
    js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    suffix_start = js.index("function _passKindSuffix")
    suffix_body = js[suffix_start : js.index("\n}\n", suffix_start)]
    assert 'payload.pass_kind === "derivative"' in suffix_body
    assert 'uiString("model_request_pass_derivative")' in suffix_body

    strip_start = js.index("function applyLastModelRequest")
    strip_body = js[strip_start : js.index("\n}\n", strip_start)]
    assert "_passKindSuffix(payload)" in strip_body

    entry_start = js.index("function _appendModelRequestEntry")
    entry_body = js[entry_start : js.index("\n}\n", entry_start)]
    assert "_passKindSuffix(payload)" in entry_body
    assert 'uiString("model_request_pass_derivative")' in entry_body


def test_status_tab_mode_toggle_strings_exist_in_both_languages():
    """task 3b: the Status-tab button group gets its own short labels -
    the drop-down's response_mode_*_option strings stay on the Settings
    form, too long for a button."""
    strings = (UI_DIR / "strings.js").read_text(encoding="utf-8")

    for key in ("mode_text:", "mode_voice:", "mode_text_voice:"):
        assert strings.count(key) == 2, key


def test_request_log_entry_strings_exist_in_both_languages():
    strings = (UI_DIR / "strings.js").read_text(encoding="utf-8")

    assert strings.count("log_source_model_request:") == 2


def test_audio_duration_unit_comes_from_the_catalog():
    """Pre-existing gap surfaced by story-v1.6.4-task-2: the unit was
    hardcoded English, so the Russian UI read "Голос: 3.2 s". Harmless
    while it appeared once under the orb, wrong twice over once the same
    text is also rendered into the events panel."""
    js = (UI_DIR / "app.js").read_text(encoding="utf-8")
    strings = (UI_DIR / "strings.js").read_text(encoding="utf-8")

    assert 'uiString("unit_seconds")' in js
    assert '" s"' not in js
    assert strings.count("unit_seconds:") == 2


def test_style_css_distinguishes_request_entries_from_diagnostics():
    """A user-facing record of what was sent to the model is not a warning
    or an error; it must not read as one in a panel full of diagnostics."""
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")

    assert '.log-entry[data-entry="model_request"]' in css


def test_last_model_request_is_a_chip_strip_under_the_orb_not_a_section():
    """task-v1.6.3-4: the record is one wrapping row of chips directly
    under the orb state, not a titled section - it costs a heading, a
    section, and a column gap for a single line of content."""
    html = INDEX_HTML.read_text(encoding="utf-8")
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")

    assert "last-request-panel" not in html
    assert "last-request-panel" not in css
    assert 'id="lastRequestHeading"' not in html
    assert 'data-i18n="last_request_title"' not in html

    orb_state_end = html.index('id="orbSub"')
    strip_start = html.index('id="lastRequestList"')
    modules_start = html.index('id="modulesPanel"')
    assert orb_state_end < strip_start < modules_start

    strip_start_css = css.index(".last-request-strip {")
    strip_rule = css[strip_start_css : css.index("}", strip_start_css)]
    assert "flex-wrap: wrap" in strip_rule


def test_last_request_title_string_is_dropped_from_both_catalogs():
    """The chip strip has no heading, and no other surface used the key -
    leaving it behind would be an orphaned catalog entry."""
    strings = (UI_DIR / "strings.js").read_text(encoding="utf-8")

    assert "last_request_title" not in strings
    assert strings.count("last_request_screenshot:") == 2
    assert strings.count("last_request_audio:") == 2


def test_status_console_does_not_render_the_observed_input_panel():
    html = INDEX_HTML.read_text(encoding="utf-8")
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    assert "dataPresenceList" not in html
    assert "applyDataPresence" not in app_js


def test_demo_html_mirrors_the_tab_structure_it_can_actually_render():
    """task-ui-07 precedent: a QA harness that no longer shows what the
    product shows hides real bugs instead of catching them. The demo gets
    the Status and Settings tabs and the same Settings placement.

    It deliberately does not get a Journal tab: the harness has never
    carried journal markup, so the button would hide .main and render a
    blank page - a worse harness than none."""
    demo = (UI_DIR / "demo.html").read_text(encoding="utf-8")

    assert 'data-view="status"' in demo
    for view in ("status", "settings"):
        assert f"setActiveView('{view}')" in demo
    assert "setActiveView('journal')" not in demo
    assert 'id="journalView"' not in demo

    settings_start = demo.index('id="settingsView"')
    assert demo.index('id="configPanel"') > settings_start
    assert demo.index('id="btnShutdown"') < settings_start


def test_demo_harness_drives_both_surfaces_a_real_request_reaches():
    """Same task-ui-07 precedent as the tab structure above: the engine
    projects one ModelRequestSummary onto the chip strip and the events
    panel, so a harness that only produced the strip would leave the panel
    entry unverifiable without a live turn."""
    demo_js = (UI_DIR / "demo.js").read_text(encoding="utf-8")

    assert "applyLastModelRequest(payload)" in demo_js
    assert 'entry: "model_request"' in demo_js


def test_demo_harness_covers_every_request_modality_the_ui_can_localize():
    """A modality with no sample is a label nobody looks at until a user
    hits it in a language nobody checked."""
    demo_js = (UI_DIR / "demo.js").read_text(encoding="utf-8")
    strings_js = (UI_DIR / "strings.js").read_text(encoding="utf-8")

    catalog_kinds = set(re.findall(r"last_request_(\w+):", strings_js))

    for kind in catalog_kinds:
        assert f'kind: "{kind}"' in demo_js, f"demo.js has no sample for {kind}"


def test_demo_config_values_mirror_the_real_payload_contract():
    """demo.js's _demoConfigValues() must carry the same response_mode /
    response_mode_options keys config_values_payload() does, or the demo
    page's Settings tab silently diverges from the real one (task 3b)."""
    demo_js = (UI_DIR / "demo.js").read_text(encoding="utf-8")

    assert 'response_mode: "text"' in demo_js
    assert 'response_mode_options: ["text", "voice", "text_voice"]' in demo_js


def test_demo_config_values_carry_the_tts_language_mode_contract():
    demo_js = (UI_DIR / "demo.js").read_text(encoding="utf-8")

    assert 'language_mode: "dynamic"' in demo_js
    assert 'language_mode_options: ["dynamic", "request", "ru", "en"]' in demo_js


def test_index_html_status_view_does_not_render_duplicate_context_reset():
    html = INDEX_HTML.read_text(encoding="utf-8")

    assert 'id="btnResetGlobal"' not in html
    assert 'id="confirmRow"' not in html
    assert "showResetConfirm()" not in html
    assert "confirmContextReset()" not in html


def test_index_html_uses_open_hidden_labels_not_the_old_ones():
    html = INDEX_HTML.read_text(encoding="utf-8")

    assert ">Open<" in html
    assert ">Hidden<" in html
    assert "Приватно" not in html
    assert "На людях" not in html
    assert "task-ui-05" not in html


def test_app_js_visibility_mode_never_touches_the_locality_badge():
    """task-ui-05 AC: 'Hidden does not imply cloud/offline status' - data
    locality and visibility mode must stay structurally independent, not
    just independent by convention."""
    js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    apply_visibility_start = js.index("function applyVisibilityMode")
    apply_visibility_end = js.index("\n}\n", apply_visibility_start)
    body = js[apply_visibility_start:apply_visibility_end]
    code_lines = [
        line for line in body.splitlines() if not line.strip().startswith("//")
    ]
    code_only = "\n".join(code_lines)

    assert 'getElementById("localityBadge")' not in code_only
    assert "applyDataLocality(" not in code_only


def test_style_css_hidden_uses_violet_not_amber():
    """Amber is reserved for warning/cloud/warmup-adjacent per
    tasks/task-ui-privacy-and-touchstrip-requirements.md - Hidden must not
    look like a cloud/error state."""
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")

    marker = '.visibility-toggle button.sel[data-mode="hidden"]'
    start = css.index(marker)
    rule = css[start : css.index("}", start)]

    assert "var(--violet)" in rule
    assert "var(--amber)" not in rule


# --- story-v1.2.4-task-3: configuration menu (model/microphone) ------------


def test_microphone_option_payload_carries_both_halves_of_the_identity():
    assert microphone_option_payload(
        MicrophoneOption(device="Microphone (Yeti X)", host_api="MME")
    ) == {"device": "Microphone (Yeti X)", "host_api": "MME", "label": ""}


def test_microphone_option_payload_carries_a_display_label_beside_identity():
    """A configured value has no label; an enumerated one does. The front
    end falls back to the raw name, so the two shapes are the same
    payload."""
    assert microphone_option_payload(
        MicrophoneOption(
            device="Headset (@System32...;(Galaxy Buds Live))",
            host_api="Windows WDM-KS",
            label="Headset (Galaxy Buds Live)",
        )
    ) == {
        "device": "Headset (@System32...;(Galaxy Buds Live))",
        "host_api": "Windows WDM-KS",
        "label": "Headset (Galaxy Buds Live)",
    }


async def test_request_model_options_publishes_current_plus_fetched_options():
    bus = EventBus()
    received: list[ModelOptionsAvailable] = []

    async def on_event(event: ModelOptionsAvailable) -> None:
        received.append(event)

    bus.subscribe(ModelOptionsAvailable, on_event)

    async def fake_source() -> list[str]:
        return ["model-a", "model-b"]

    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        settings=Settings(),  # default backend.model is not in fake_source()'s list
        model_options_source=fake_source,
    )

    api.request_model_options()
    await asyncio.sleep(0.05)

    assert len(received) == 1
    assert received[0].current == Settings().backend.model
    assert received[0].options == [Settings().backend.model, "model-a", "model-b"]


async def test_request_model_options_degrades_to_current_value_on_failure():
    """AC: 'Source failure degrades each selector to the current
    configured value' - never live Ollama in a pure test, so the
    injectable source simply raises to simulate a real network failure."""
    bus = EventBus()
    received: list[ModelOptionsAvailable] = []
    system_events: list[SystemEvent] = []

    async def on_options(event: ModelOptionsAvailable) -> None:
        received.append(event)

    async def on_system_event(event: SystemEvent) -> None:
        system_events.append(event)

    bus.subscribe(ModelOptionsAvailable, on_options)
    bus.subscribe(SystemEvent, on_system_event)

    async def failing_source() -> list[str]:
        raise ConnectionError("Ollama unreachable")

    settings = Settings()
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        settings=settings,
        model_options_source=failing_source,
    )

    api.request_model_options()
    await asyncio.sleep(0.05)

    assert received == [
        ModelOptionsAvailable(
            options=[settings.backend.model], current=settings.backend.model
        )
    ]
    assert len(system_events) == 1
    assert system_events[0].level is EventLevel.WARN


async def test_request_microphone_options_publishes_current_plus_fetched_options():
    bus = EventBus()
    received: list[MicrophoneOptionsAvailable] = []

    async def on_event(event: MicrophoneOptionsAvailable) -> None:
        received.append(event)

    bus.subscribe(MicrophoneOptionsAvailable, on_event)

    async def fake_source() -> list[MicrophoneOption]:
        return [
            MicrophoneOption(device="Built-in Microphone", host_api="MME"),
            MicrophoneOption(device="USB Headset", host_api="MME"),
        ]

    settings = Settings()
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        settings=settings,
        microphone_options_source=fake_source,
    )

    api.request_microphone_options()
    await asyncio.sleep(0.05)

    assert len(received) == 1
    assert received[0].current == MicrophoneOption(device="", host_api="")  # default
    assert received[0].options == [
        MicrophoneOption(device="", host_api=""),
        MicrophoneOption(device="Built-in Microphone", host_api="MME"),
        MicrophoneOption(device="USB Headset", host_api="MME"),
    ]


async def test_request_microphone_options_offers_one_entry_per_host_api_copy():
    """The bug this contract exists for: four identical names for one
    physical microphone. Each must arrive as its own selectable identity,
    so the selection the user makes is one the capture path can resolve."""
    bus = EventBus()
    received: list[MicrophoneOptionsAvailable] = []

    async def on_event(event: MicrophoneOptionsAvailable) -> None:
        received.append(event)

    bus.subscribe(MicrophoneOptionsAvailable, on_event)

    async def fake_source() -> list[MicrophoneOption]:
        return [
            MicrophoneOption(device="Microphone (Yeti X)", host_api="MME"),
            MicrophoneOption(device="Microphone (Yeti X)", host_api="Windows WASAPI"),
        ]

    settings = Settings(
        microphone=MicrophoneSettings(
            device="Microphone (Yeti X)", host_api="Windows WASAPI"
        )
    )
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        settings=settings,
        microphone_options_source=fake_source,
    )

    api.request_microphone_options()
    await asyncio.sleep(0.05)

    assert received[0].options == [
        MicrophoneOption(device="Microphone (Yeti X)", host_api="MME"),
        MicrophoneOption(device="Microphone (Yeti X)", host_api="Windows WASAPI"),
    ]
    # The configured pair is already among them, so it is not prepended
    # a second time.
    assert received[0].current == MicrophoneOption(
        device="Microphone (Yeti X)", host_api="Windows WASAPI"
    )


async def test_a_labelled_option_still_matches_the_unlabelled_configured_value():
    """Config stores identity and no label, enumeration produces both. A
    Bluetooth headset would otherwise appear twice - once as the raw
    configured name, once as its readable self."""
    bus = EventBus()
    received: list[MicrophoneOptionsAvailable] = []

    async def on_event(event: MicrophoneOptionsAvailable) -> None:
        received.append(event)

    bus.subscribe(MicrophoneOptionsAvailable, on_event)
    raw_name = "Headset (@System32...;(Galaxy Buds Live))"

    async def fake_source() -> list[MicrophoneOption]:
        return [
            MicrophoneOption(
                device=raw_name,
                host_api="Windows WDM-KS",
                label="Headset (Galaxy Buds Live)",
            )
        ]

    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        settings=Settings(
            microphone=MicrophoneSettings(device=raw_name, host_api="Windows WDM-KS")
        ),
        microphone_options_source=fake_source,
    )

    api.request_microphone_options()
    await asyncio.sleep(0.05)

    assert len(received[0].options) == 1
    assert received[0].options[0].label == "Headset (Galaxy Buds Live)"


async def test_request_microphone_options_degrades_to_current_value_on_failure():
    bus = EventBus()
    received: list[MicrophoneOptionsAvailable] = []

    async def on_event(event: MicrophoneOptionsAvailable) -> None:
        received.append(event)

    bus.subscribe(MicrophoneOptionsAvailable, on_event)

    async def failing_source() -> list[MicrophoneOption]:
        raise OSError("no PortAudio backend")

    settings = Settings()
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        settings=settings,
        microphone_options_source=failing_source,
    )

    api.request_microphone_options()
    await asyncio.sleep(0.05)

    current = MicrophoneOption(
        device=settings.microphone.device, host_api=settings.microphone.host_api
    )
    assert received == [MicrophoneOptionsAvailable(options=[current], current=current)]


async def test_save_config_selection_writes_only_ui_config_and_publishes_saved_event(
    tmp_path,
):
    bus = EventBus()
    saved_events: list[UiConfigSaved] = []
    system_events: list[SystemEvent] = []

    async def on_saved(event: UiConfigSaved) -> None:
        saved_events.append(event)

    async def on_system_event(event: SystemEvent) -> None:
        system_events.append(event)

    bus.subscribe(UiConfigSaved, on_saved)
    bus.subscribe(SystemEvent, on_system_event)

    ui_config_path = tmp_path / "config.ui.toml"
    base_config_path = tmp_path / "config.toml"
    base_config_path.write_text('[backend]\nmodel = "do-not-touch"\n', encoding="utf-8")

    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        ui_config_path=ui_config_path,
    )

    api.save_config_selection("new-model", "USB Headset")
    await asyncio.sleep(0.05)

    assert ui_config_path.exists()
    written = ui_config_path.read_text(encoding="utf-8")
    assert "new-model" in written
    assert "USB Headset" in written
    # never touched the base config.toml-shaped file
    assert (
        base_config_path.read_text(encoding="utf-8")
        == '[backend]\nmodel = "do-not-touch"\n'
    )
    assert len(saved_events) == 1
    assert len(system_events) == 1


@pytest.mark.parametrize(
    ("run_mode", "persisted"),
    [
        (RunMode.NORMAL, "enabled = false"),
        (RunMode.MCP, "enabled = true"),
        (RunMode.PERSONAL_PROXY, "enabled = true"),
    ],
)
async def test_save_config_selection_persists_the_configured_mcp_switch_in_mcp_mode(
    tmp_path, run_mode, persisted
):
    """MCP mode never enables the host, so saving its live (off) state would
    turn MCP off for the next normal start. Normal mode keeps saving the live
    state."""
    bus = EventBus()
    ui_config_path = tmp_path / "config.ui.toml"
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=bus),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        settings=Settings(mcp=McpSettings(enabled=True)),
        ui_config_path=ui_config_path,
        mcp_host=_FakeMcpHost(),
        run_mode=run_mode,
    )

    api.save_config_selection("new-model", "USB Headset")
    await asyncio.sleep(0.05)

    written = ui_config_path.read_text(encoding="utf-8")
    assert f"[mcp]\n{persisted}" in written


async def test_save_config_selection_preserves_the_current_response_mode(tmp_path):
    """Split of task 3b: the Settings form now carries its own restart-to-
    apply choice, so an unrelated Apply must persist the form's choice (not
    the live state's) - the live mode is owned by the Status-tab buttons and
    never rewritten by a Settings save."""
    ui_config_path = tmp_path / "config.ui.toml"
    response_mode = ResponseModeState(bus=EventBus(), initial_mode=ResponseMode.VOICE)
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        response_mode=response_mode,
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
        ui_config_path=ui_config_path,
    )

    api.save_config_selection("new-model", "USB Headset", response_mode="text_voice")
    await asyncio.sleep(0.05)

    written = ui_config_path.read_text(encoding="utf-8")
    assert '[response]\nmode = "text_voice"' in written


async def test_save_config_selection_without_response_mode_omits_the_section(tmp_path):
    """A caller that does not name a response mode (older front-end, a
    transport not updated in step with this field) must not have the
    omission coerced into a text override: write_ui_config then omits the
    [response] section, the same optional-field contract as ui_language/
    vad. Coercing the omission to a text override would silently reset a
    user's saved voice default on any unrelated Apply (Codex review
    finding, task 3b); the full-snapshot rewrite dropping an unnamed field
    is write_ui_config's established whole-file contract for every
    optional here."""
    ui_config_path = tmp_path / "config.ui.toml"
    response_mode = ResponseModeState(bus=EventBus(), initial_mode=ResponseMode.VOICE)
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        response_mode=response_mode,
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
        ui_config_path=ui_config_path,
    )

    api.save_config_selection("new-model", "USB Headset")
    await asyncio.sleep(0.05)

    written = ui_config_path.read_text(encoding="utf-8")
    assert "[response]" not in written
    settings = load_settings(tmp_path / "does-not-exist.toml", ui_path=ui_config_path)
    assert settings.response.mode == "text"


async def test_save_config_selection_rejects_an_unknown_response_mode(tmp_path):
    """The Settings form's response-mode choice validates through the same
    validate_response_mode() check the live control message runs (defense
    on both sides) - a bad value must abort the whole batch save, the same
    as an out-of-range VAD field does, not silently fall back to default."""
    bus = EventBus()
    system_events: list[SystemEvent] = []
    saved_events: list[UiConfigSaved] = []

    async def on_system_event(event: SystemEvent) -> None:
        system_events.append(event)

    async def on_saved(event: UiConfigSaved) -> None:
        saved_events.append(event)

    bus.subscribe(SystemEvent, on_system_event)
    bus.subscribe(UiConfigSaved, on_saved)
    ui_config_path = tmp_path / "config.ui.toml"
    api = _iteration_2_api(bus, ui_config_path)

    api.save_config_selection("new-model", "USB Headset", response_mode="spoken")
    await asyncio.sleep(0.05)

    assert not ui_config_path.exists()
    assert saved_events == []
    assert len(system_events) == 1
    assert system_events[0].level is EventLevel.WARN


@pytest.mark.parametrize("empty_model", ["", "   "])
async def test_save_config_selection_rejects_an_empty_model(tmp_path, empty_model):
    """Regression for a real live-session bug (2026-07-07): app.js's
    "Применить" button used to be clickable before either <select> ever
    received real options, reading modelSelect.value as "" and saving an
    empty backend.model that broke the next startup. app.js now disables
    the button until both selectors load (front-end guard); this is the
    Python-side backstop for any other caller that might not respect it -
    an empty model must never reach write_ui_config()."""
    bus = EventBus()
    saved_events: list[UiConfigSaved] = []
    system_events: list[SystemEvent] = []

    async def on_saved(event: UiConfigSaved) -> None:
        saved_events.append(event)

    async def on_system_event(event: SystemEvent) -> None:
        system_events.append(event)

    bus.subscribe(UiConfigSaved, on_saved)
    bus.subscribe(SystemEvent, on_system_event)

    ui_config_path = tmp_path / "config.ui.toml"
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        ui_config_path=ui_config_path,
    )

    api.save_config_selection(empty_model, "USB Headset")
    await asyncio.sleep(0.05)

    assert not ui_config_path.exists()
    assert saved_events == []
    assert len(system_events) == 1
    assert system_events[0].level is EventLevel.WARN


async def test_save_config_selection_allows_an_empty_microphone_device(tmp_path):
    """ "" is the legitimate system-default sentinel for microphone
    (MicrophoneSettings.device's own default) - only an empty model is
    ever rejected."""
    bus = EventBus()
    saved_events: list[UiConfigSaved] = []
    system_events: list[SystemEvent] = []

    async def on_saved(event: UiConfigSaved) -> None:
        saved_events.append(event)

    async def on_system_event(event: SystemEvent) -> None:
        system_events.append(event)

    bus.subscribe(UiConfigSaved, on_saved)
    bus.subscribe(SystemEvent, on_system_event)

    ui_config_path = tmp_path / "config.ui.toml"
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        ui_config_path=ui_config_path,
    )

    api.save_config_selection("some-model", "")
    await asyncio.sleep(0.05)

    assert ui_config_path.exists()
    assert len(saved_events) == 1
    assert system_events[0].level is EventLevel.INFO


async def test_config_menu_methods_are_a_no_op_before_set_loop_is_called():
    api = StatusConsoleApi(
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=EventBus(),
        logger=logger,
    )

    api.request_model_options()
    api.request_microphone_options()
    api.save_config_selection("x", "y")
    await asyncio.sleep(0.05)  # nothing should raise or run


def test_index_html_has_a_real_config_menu_not_a_placeholder():
    html = INDEX_HTML.read_text(encoding="utf-8")
    settings_start = html.index('id="settingsView"')
    journal_start = html.index('id="journalView"', settings_start)
    settings_markup = html[settings_start:journal_start]

    assert 'id="modelSelect"' in settings_markup
    assert 'id="micSelect"' in settings_markup
    assert "toggleConfigMenu()" not in html
    assert "applyConfigSelection()" in settings_markup
    assert "task-3" not in html


def test_index_html_keeps_only_shutdown_in_the_status_action_row():
    html = INDEX_HTML.read_text(encoding="utf-8")
    row_start = html.index('<div class="action-row">')
    confirm_start = html.index('id="shutdownConfirmRow"', row_start)
    action_row = html[row_start:confirm_start]

    assert 'id="btnConfigToggle"' not in action_row
    assert 'id="btnResetGlobal"' not in action_row
    assert 'id="btnShutdown"' in action_row


def test_style_css_action_row_is_centered_and_wraps_at_narrow_widths():
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")
    marker = ".action-row {"
    start = css.index(marker)
    rule = css[start : css.index("}", start)]

    assert "display: flex" in rule
    assert "flex-wrap: nowrap" in rule
    assert "justify-content: center" in rule
    responsive_css = css[css.index("@media") :]
    assert ".action-row" in responsive_css
    assert "flex-wrap: wrap" in responsive_css


def test_index_html_keeps_confirmation_panels_below_the_action_row():
    html = INDEX_HTML.read_text(encoding="utf-8")
    row_start = html.index('<div class="action-row">')
    confirm_start = html.index('id="shutdownConfirmRow"', row_start)
    action_row = html[row_start:confirm_start]

    assert 'id="confirmRow"' not in action_row
    assert 'id="shutdownConfirmRow"' not in action_row


def test_confirmation_is_a_direct_column_child_so_it_costs_no_gap():
    """task-v1.6.3-4: the old .action-feedback wrapper was always in the
    markup while its only child stayed display:none, so it claimed one
    column gap for nothing. A display:none element is not a flex item."""
    html = INDEX_HTML.read_text(encoding="utf-8")
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")

    assert "action-feedback" not in html
    assert ".action-feedback {" not in css
    row_end = html.index("</div>", html.index('<div class="action-row">'))
    assert html.index('id="shutdownConfirmRow"') > row_end


def test_style_css_confirmation_spans_the_action_area():
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")
    confirm_start = css.index(".confirm-row {")
    confirm_rule = css[confirm_start : css.index("}", confirm_start)]

    assert "width: 100%" in confirm_rule
    assert "max-width: 760px" in confirm_rule


def test_status_console_default_height_fits_a_1080p_display():
    """task-v1.6.3-4: 1020 does not reliably fit 1080p once the taskbar
    and window frame are subtracted. Status is made to fit 900 by
    density instead (chip strip, tighter rhythm, bounded MCP list)."""
    captured: dict[str, object] = {}

    def window_factory(**kwargs: object) -> object:
        captured.update(kwargs)
        return object()

    StatusConsoleWindow(window_factory=window_factory).create()

    assert captured["height"] == 900


def test_status_console_default_width_fits_the_mcp_mode_topbar_on_one_line():
    """Measured in the browser: the Russian topbar with the "РЕЖИМ MCP"
    badge needs about 1000 px of viewport; 1040 leaves room for the frame."""
    captured: dict[str, object] = {}

    def window_factory(**kwargs: object) -> object:
        captured.update(kwargs)
        return object()

    StatusConsoleWindow(window_factory=window_factory).create()

    assert captured["width"] == 1040


def test_style_css_topbar_badges_never_wrap_their_text():
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")

    assert ".brand-name, .topbar-right > * { white-space: nowrap; }" in css


def test_style_css_main_column_rhythm_is_tight_enough_for_900px():
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")
    start = css.index(".main {")
    rule = css[start : css.index("}", start)]

    assert "gap: 16px" in rule


def test_style_css_status_column_children_never_squash_to_fit():
    """Found in browser verification of task-v1.6.3-4: .main scrolls, but
    its children were shrinkable, so an overflowing column stole 25px of
    height from the orb while its absolutely positioned 132px ring kept
    its size - a round ring around an ellipse, and a shifted column."""
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")
    start = css.index(".main > * {")
    rule = css[start : css.index("}", start)]

    assert "flex-shrink: 0" in rule


def test_style_css_mcp_tool_list_scrolls_inside_its_own_card():
    """Regression guard for v1.6.1: builtin tools will lengthen this list,
    and an unbounded list pushes Shutdown off the column."""
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")
    start = css.index(".mcp-tools {")
    rule = css[start : css.index("}", start)]

    assert "max-height" in rule
    assert "overflow-y: auto" in rule


def test_style_css_action_row_is_not_bottom_pinned():
    """Regression guard, task-v1.6.3-4: a bottom-pinned action row absorbs
    the confirmation's height out of the column's free space, so opening
    the confirmation moves the Shutdown button up by its own height
    (measured at 63px in the browser). story-v1.2.10-task-5's guarantee
    that a confirmation never moves a primary action wins over the
    cosmetics of pinning."""
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")
    start = css.index(".action-row {")
    rule = css[start : css.index("}", start)]

    assert "margin-top: auto" not in rule


def test_style_css_scrollbars_use_the_status_console_theme():
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")

    assert "scrollbar-color: var(--border) var(--panel);" in css
    assert "scrollbar-width: thin;" in css
    assert "*::-webkit-scrollbar-thumb" in css
    thumb_start = css.index("*::-webkit-scrollbar-thumb {")
    thumb_rule = css[thumb_start : css.index("}", thumb_start)]
    assert "background: var(--border)" in thumb_rule
    assert "border: 2px solid var(--panel)" in thumb_rule


def test_app_js_settings_tab_refetches_options_when_entered():
    """Entering Settings re-fetches model and microphone options, preserving
    the old fresh-on-open behavior without keeping a Settings button."""
    js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    start = js.index("function refreshSettingsOptions")
    end = js.index("\n}\n", start)
    body = js[start:end]

    assert "request_model_options" in body
    assert "request_microphone_options" in body
    # Regression (2026-07-07): must re-arm the Apply button to disabled
    # on every open, not just leave whatever loaded state survived from
    # before - otherwise a fast reopen-then-click could apply stale/
    # not-yet-refreshed selections as if they were current.
    assert "_modelOptionsLoaded = false;" in body
    assert "_microphoneOptionsLoaded = false;" in body

    view_start = js.index("function setActiveView")
    view_end = js.index("\n}\n", view_start)
    view_body = js[view_start:view_end]
    assert 'view === "settings"' in view_body
    assert "refreshSettingsOptions();" in view_body


def test_index_html_config_apply_button_starts_disabled():
    """Regression for a real live-session bug (2026-07-07): the Apply
    button used to be clickable immediately, before either <select> ever
    received real options - clicking it then saved an empty
    backend.model. Must start disabled in markup, not rely solely on JS
    running first."""
    html = INDEX_HTML.read_text(encoding="utf-8")

    apply_button_start = html.index('id="btnConfigApply"')
    apply_button_tag = html[
        html.rindex("<button", 0, apply_button_start) : html.index(
            ">", apply_button_start
        )
    ]
    assert "disabled" in apply_button_tag


def test_app_js_only_enables_apply_once_both_selectors_have_loaded():
    js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    update_fn_start = js.index("function _updateApplyButtonEnabled")
    update_fn_end = js.index("\n}\n", update_fn_start)
    update_body = js[update_fn_start:update_fn_end]
    assert "_modelOptionsLoaded && _microphoneOptionsLoaded" in update_body

    model_fn_start = js.index("function applyModelOptions")
    model_fn_end = js.index("\n}\n", model_fn_start)
    assert "_modelOptionsLoaded = true;" in js[model_fn_start:model_fn_end]

    mic_fn_start = js.index("function applyMicrophoneOptions")
    mic_fn_end = js.index("\n}\n", mic_fn_start)
    assert "_microphoneOptionsLoaded = true;" in js[mic_fn_start:mic_fn_end]


def test_style_css_config_apply_button_looks_visibly_disabled():
    """A technically-disabled button that looks identical to an enabled
    one gives the user no signal for why clicking does nothing."""
    css = (UI_DIR / "style.css").read_text(encoding="utf-8")

    marker = ".btn-config-apply:disabled {"
    start = css.index(marker)
    rule = css[start : css.index("}", start)]

    assert "cursor: not-allowed" in rule


def test_app_js_disables_shutdown_button_immediately_on_confirm():
    """Regression for a real live-session bug (2026-07-07): with no
    engine confirmation to wait for, a confused repeat click on Shutdown
    used to crash pywebview's JS-API dispatch thread once the loop was
    already closed. status_console.py now guards against a closed loop
    (the real fix); disabling the button is the cosmetic layer on top
    that keeps a user from triggering the (now-safe) no-op at all."""
    js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    start = js.index("function confirmShutdown")
    end = js.index("\n}\n", start)
    body = js[start:end]

    assert 'getElementById("btnShutdown").disabled = true' in body


def test_touchstrip_js_ignores_shutdown_hold_after_first_request():
    js = (UI_DIR / "touchstrip.js").read_text(encoding="utf-8")

    start = js.index("function onShutdownHoldStart")
    end = js.index("\n}\n", start)
    body = js[start:end]

    assert "if (_shutdownRequested) return;" in body
    assert "_shutdownRequested = true;" in body


async def test_shutdown_click_before_engine_wiring_is_queued_not_dropped():
    """The window is clickable before run() reaches set_loop()/
    set_shutdown_event(), and the desktop front-end disables its Shutdown
    button on the first click - so a silently dropped early request would
    make UI shutdown permanently unreachable. The request must be
    remembered and dispatched once the wiring completes."""
    bus = EventBus()
    api = StatusConsoleApi(
        thinking_mode=ReasoningLevelState(bus=bus),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
    )

    api.request_shutdown()  # neither loop nor shutdown_event wired yet

    shutdown_event = asyncio.Event()
    api.set_shutdown_event(shutdown_event)
    api.set_loop(asyncio.get_running_loop())

    await asyncio.wait_for(shutdown_event.wait(), timeout=2.0)


def test_status_console_app_uses_ws_transport_instead_of_the_pywebview_api():
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    transport_js = (UI_DIR / "transport.js").read_text(encoding="utf-8")

    assert "new WebSocket" in transport_js
    assert 'channel: "control"' in transport_js
    assert "createTransportStatusHandler" in transport_js
    assert "dispatchStateDelta" in transport_js
    assert "status-console" in app_js
    assert 'default: throw new Error("Unknown state delta' not in app_js
    assert "window.pywebview" not in app_js


def test_mcp_control_waits_for_authoritative_state_instead_of_updating_dom():
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    start = app_js.index("function setMcpEnabled")
    end = app_js.index("\n}", start)
    body = app_js[start:end]

    assert '_sendControl("set_mcp_enabled"' in body
    assert "applyMcpState" not in body


def test_visibility_rendering_does_not_mutate_the_data_source_axis():
    app_js = (UI_DIR / "app.js").read_text(encoding="utf-8")

    start = app_js.index("function applyVisibilityMode")
    end = app_js.index("\n}", start)
    body = app_js[start:end]

    assert "dataSource" not in body
    assert "applyDataSource" not in body


# --- story-v1.3.0-task-2: configuration iteration 2 save path ---------------


def _iteration_2_api(bus, ui_config_path):
    return StatusConsoleApi(
        loop=asyncio.get_event_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        ui_config_path=ui_config_path,
    )


async def test_save_config_selection_writes_iteration_2_sections(tmp_path):
    bus = EventBus()
    ui_config_path = tmp_path / "config.ui.toml"
    api = _iteration_2_api(bus, ui_config_path)

    api.save_config_selection(
        "new-model",
        "USB Headset",
        ui_language="ru",
        vad=VadSettings(threshold=0.7),
        tts_routes={
            "ru": SileroTtsSettings(model="custom_ru", speaker="eugene"),
            "en": PiperTtsSettings(
                model="voices/en.onnx", length_scale=1.2, normalize_audio=False
            ),
        },
    )
    await asyncio.sleep(0.05)

    settings = load_settings(tmp_path / "does-not-exist.toml", ui_path=ui_config_path)
    assert settings.ui.language == "ru"
    assert settings.vad.threshold == 0.7
    assert settings.vad.min_chunk_seconds == 3.0
    assert settings.vad.padding_noise_rms == 0.002
    assert settings.tts.languages["en"].model == "voices/en.onnx"


async def test_save_config_selection_writes_tts_enabled(tmp_path):
    bus = EventBus()
    ui_config_path = tmp_path / "config.ui.toml"
    api = _iteration_2_api(bus, ui_config_path)

    api.save_config_selection("new-model", "USB Headset", tts_enabled=False)
    await asyncio.sleep(0.05)

    settings = load_settings(tmp_path / "does-not-exist.toml", ui_path=ui_config_path)
    assert settings.tts.enabled is False


async def test_save_config_selection_writes_tts_language_mode(tmp_path):
    bus = EventBus()
    ui_config_path = tmp_path / "config.ui.toml"
    api = _iteration_2_api(bus, ui_config_path)

    api.save_config_selection("new-model", "USB Headset", tts_language_mode="ru")
    await asyncio.sleep(0.05)

    settings = load_settings(tmp_path / "does-not-exist.toml", ui_path=ui_config_path)
    assert settings.tts.language_mode == "ru"


async def test_save_config_selection_rejects_an_unknown_tts_language_mode(tmp_path):
    bus = EventBus()
    ui_config_path = tmp_path / "config.ui.toml"
    api = _iteration_2_api(bus, ui_config_path)

    api.save_config_selection("new-model", "USB Headset", tts_language_mode="de")
    await asyncio.sleep(0.05)

    assert not ui_config_path.exists()


async def test_set_tts_enabled_schedules_the_mute_state_transition():
    bus = EventBus()
    changes: list[TtsSpeechEnabledChanged] = []

    async def on_changed(event: TtsSpeechEnabledChanged) -> None:
        changes.append(event)

    bus.subscribe(TtsSpeechEnabledChanged, on_changed)
    tts_mute_state = TtsMuteState(bus)
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        tts_mute_state=tts_mute_state,
    )

    api.set_tts_enabled(False)
    await asyncio.sleep(0.05)

    assert tts_mute_state.enabled is False
    assert changes == [TtsSpeechEnabledChanged(enabled=False)]


async def test_set_solo_session_enabled_schedules_the_state_transition():
    bus = EventBus()
    changes: list[SoloSessionChanged] = []

    async def on_changed(event: SoloSessionChanged) -> None:
        changes.append(event)

    bus.subscribe(SoloSessionChanged, on_changed)
    solo_session_state = SoloSessionState(bus)
    api = StatusConsoleApi(
        loop=asyncio.get_running_loop(),
        thinking_mode=ReasoningLevelState(bus=EventBus()),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        solo_session_state=solo_session_state,
    )

    api.set_solo_session_enabled(True)
    await asyncio.sleep(0.05)

    assert solo_session_state.enabled is True
    assert changes == [SoloSessionChanged(enabled=True)]


async def test_save_config_selection_rejects_out_of_range_vad(tmp_path):
    bus = EventBus()
    system_events: list[SystemEvent] = []
    saved_events: list[UiConfigSaved] = []

    async def on_system_event(event: SystemEvent) -> None:
        system_events.append(event)

    async def on_saved(event: UiConfigSaved) -> None:
        saved_events.append(event)

    bus.subscribe(SystemEvent, on_system_event)
    bus.subscribe(UiConfigSaved, on_saved)
    ui_config_path = tmp_path / "config.ui.toml"
    api = _iteration_2_api(bus, ui_config_path)

    api.save_config_selection(
        "new-model", "USB Headset", vad=VadSettings(threshold=5.0)
    )
    await asyncio.sleep(0.05)

    assert not ui_config_path.exists()
    assert saved_events == []
    assert len(system_events) == 1
    assert system_events[0].level is EventLevel.WARN


async def test_save_config_selection_rejects_partial_tts_routes(tmp_path):
    bus = EventBus()
    ui_config_path = tmp_path / "config.ui.toml"
    api = _iteration_2_api(bus, ui_config_path)

    api.save_config_selection(
        "new-model",
        "USB Headset",
        tts_routes={"ru": SileroTtsSettings()},
    )
    await asyncio.sleep(0.05)

    assert not ui_config_path.exists()


@pytest.mark.asyncio
async def test_camera_toggle_enables_with_a_degraded_chip_when_one_source_is_gone():
    """A LAN camera out of reach must not block the cameras that answer,
    and must not be reported as ready either."""

    class PartialBackend:
        def probe_usb(self, device_index: int) -> None:
            del device_index

        def probe_lan(self, url: str, timeout_seconds: float) -> None:
            del url, timeout_seconds
            raise CameraError("unreachable")

        def capture_usb(self, *args: object) -> bytes:
            raise AssertionError("toggle must probe, not capture")

        def capture_lan(self, *args: object) -> bytes:
            raise AssertionError("toggle must probe, not capture")

    bus = EventBus()
    events: list[CameraStateChanged] = []
    bus.subscribe(CameraStateChanged, lambda event: events.append(event))
    host = _FakeMcpHost()
    state = CameraState()
    settings = replace(
        Settings().camera,
        sources=(
            UsbCameraSource(name="desk"),
            LanCameraSource(name="wide", host="10.0.0.9", stream_path="/live"),
        ),
    )
    api = StatusConsoleApi(
        thinking_mode=ReasoningLevelState(bus=bus),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        loop=asyncio.get_running_loop(),
        mcp_host=host,
        camera_state=state,
        camera_capture=CameraCapture(settings, state, PartialBackend()),
    )

    api.set_tool_enabled("capture_camera_image", True)
    await asyncio.sleep(0.05)

    assert state.enabled is True
    assert host.tool_toggles == [("capture_camera_image", True)]
    assert events == [CameraStateChanged(True, ("wide",))]


@pytest.mark.asyncio
async def test_camera_toggle_refuses_when_no_source_answers_at_all():
    class DeadBackend:
        def probe_usb(self, device_index: int) -> None:
            del device_index
            raise CameraError("missing")

        def probe_lan(self, url: str, timeout_seconds: float) -> None:
            del url, timeout_seconds
            raise CameraError("unreachable")

        def capture_usb(self, *args: object) -> bytes:
            raise AssertionError("toggle must probe, not capture")

        def capture_lan(self, *args: object) -> bytes:
            raise AssertionError("toggle must probe, not capture")

    bus = EventBus()
    failures: list[CameraCaptureFailed] = []
    bus.subscribe(CameraCaptureFailed, lambda event: failures.append(event))
    host = _FakeMcpHost()
    state = CameraState()
    settings = replace(
        Settings().camera,
        sources=(
            UsbCameraSource(name="desk"),
            LanCameraSource(name="wide", host="10.0.0.9", stream_path="/live"),
        ),
    )
    api = StatusConsoleApi(
        thinking_mode=ReasoningLevelState(bus=bus),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        loop=asyncio.get_running_loop(),
        mcp_host=host,
        camera_state=state,
        camera_capture=CameraCapture(settings, state, DeadBackend()),
    )

    api.set_tool_enabled("capture_camera_image", True)
    await asyncio.sleep(0.05)

    assert state.enabled is False
    assert host.tool_toggles == [("capture_camera_image", False)]
    assert failures == [CameraCaptureFailed()]


@pytest.mark.asyncio
async def test_toggling_a_tool_asks_the_ui_to_repaint_from_engine_state():
    """The click already moved the checkbox in the browser, so the engine
    must publish regardless - otherwise a row keeps a label that
    contradicts its own box."""
    bus = EventBus()
    events: list[ToolEnablementChanged] = []
    bus.subscribe(ToolEnablementChanged, lambda event: events.append(event))
    api = StatusConsoleApi(
        thinking_mode=ReasoningLevelState(bus=bus),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        loop=asyncio.get_running_loop(),
        mcp_host=_FakeMcpHost(),
    )

    api.set_tool_enabled("remember", False)
    await asyncio.sleep(0.05)

    assert len(events) == 1


@pytest.mark.asyncio
async def test_a_stale_tool_toggle_still_repaints_the_row():
    class RejectingHost(_FakeMcpHost):
        def set_tool_enabled(self, name: str, enabled: bool) -> bool:
            super().set_tool_enabled(name, enabled)
            return False

    bus = EventBus()
    events: list[ToolEnablementChanged] = []
    bus.subscribe(ToolEnablementChanged, lambda event: events.append(event))
    api = StatusConsoleApi(
        thinking_mode=ReasoningLevelState(bus=bus),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        loop=asyncio.get_running_loop(),
        mcp_host=RejectingHost(),
    )

    api.set_tool_enabled("gone", True)
    await asyncio.sleep(0.05)

    assert len(events) == 1


@pytest.mark.asyncio
async def test_the_camera_toggle_also_repaints_the_tool_rows():
    class ProbeBackend:
        def probe_usb(self, device_index: int) -> None:
            del device_index

        def capture_usb(self, *args: object) -> bytes:
            raise AssertionError("toggle must probe, not capture")

    bus = EventBus()
    events: list[ToolEnablementChanged] = []
    bus.subscribe(ToolEnablementChanged, lambda event: events.append(event))
    state = CameraState()
    api = StatusConsoleApi(
        thinking_mode=ReasoningLevelState(bus=bus),
        history=_FakeHistory(),
        bus=bus,
        logger=logger,
        loop=asyncio.get_running_loop(),
        mcp_host=_FakeMcpHost(),
        camera_state=state,
        camera_capture=CameraCapture(Settings().camera, state, ProbeBackend()),
    )

    api.set_tool_enabled("capture_camera_image", True)
    await asyncio.sleep(0.05)

    assert len(events) == 1


# --- story-v2.0 task 4: run mode in the UI ------------------------------------


_MCP_REFUSED = {action.value for action in RunModePolicy(RunMode.MCP).refused_actions()}

# How each surface sends a control command, and how it marks a control
# disabled for a refused action (a click guard alone is not a marking).
_UI_SURFACES = {
    "app.js": (
        r'_sendControl\("([a-z_]+)"',
        r'disabled\s*[=:][^;{}]*?isActionRefused\("([a-z_]+)"\)',
    ),
    "touchstrip.js": (
        r'sendUiControl\("([a-z_]+)"',
        r'_markRefused\("[A-Za-z]+", "([a-z_]+)"\)',
    ),
}


def _refused_route_actions() -> set[str]:
    return {route.action.value for route in ROUTES} & _MCP_REFUSED


@pytest.mark.parametrize("surface", sorted(_UI_SURFACES))
def test_each_surface_marks_disabled_every_refused_action_it_can_send(surface):
    """The engine refuses these actions (core/run_mode.py); each surface
    disables, not just guards, every control that would send one. Only the
    console calls the journal API, so the refused routes are its to mark."""
    script = (UI_DIR / surface).read_text(encoding="utf-8")
    send_pattern, marking_pattern = _UI_SURFACES[surface]
    sent = set(re.findall(send_pattern, script))
    calls_the_journal_api = "/api/journal/" in script

    expected = (sent & _MCP_REFUSED) | (
        _refused_route_actions() if calls_the_journal_api else set()
    )

    assert set(re.findall(marking_pattern, script, re.S)) == expected


def test_every_refused_action_is_marked_on_some_surface():
    marked = set()
    for surface, (_, marking_pattern) in _UI_SURFACES.items():
        script = (UI_DIR / surface).read_text(encoding="utf-8")
        marked |= set(re.findall(marking_pattern, script, re.S))

    assert marked == _MCP_REFUSED


def test_the_touchstrip_marking_disables_the_control_it_names():
    script = (UI_DIR / "touchstrip.js").read_text(encoding="utf-8")
    marking = re.search(r"function _markRefused\(.*?\n\}", script, re.S).group(0)

    assert 'classList.toggle("disabled", isActionRefused(action))' in marking
    assert 'setAttribute("aria-disabled"' in marking


def test_both_ui_surfaces_apply_the_run_mode_from_snapshot_and_delta():
    for name in ("app.js", "touchstrip.js"):
        script = (UI_DIR / name).read_text(encoding="utf-8")
        assert "applyRunMode(state.run_mode" in script
        assert "run_mode: applyRunMode" in script


def test_index_html_has_a_run_mode_label():
    html = (UI_DIR / "index.html").read_text(encoding="utf-8")

    assert 'id="runModeBadge"' in html
    assert 'data-i18n="run_mode_mcp_label"' in html


def _proxy_event(session_id, source, role, text, **metadata):
    return JournalEvent(
        session_id=session_id,
        timestamp="2026-10-22T10:00:00+01:00",
        source=source,
        role=role,
        text=text,
        media=[],
        transcript=None,
        metadata=metadata,
    )


def test_a_proxy_session_is_titled_as_its_own_placeholder_not_by_the_heard_text(
    tmp_path,
):
    session_id = "20260722-100000-ab12"
    store = JournalStore(tmp_path)
    store.append(
        _proxy_event(session_id, "proxy_heard", "user", "Передай Марине Крыловой")
    )
    store.append(_proxy_event(session_id, "proxy_answer", "assistant", "Хорошо."))
    summary = store.list_sessions()[0]

    payload = journal_session_payload(summary, store)

    assert payload["title"] == "Personal proxy session 2026-07-22 10:00"
    assert payload["title_kind"] == "proxy_session"
    assert "Марине" not in payload["title"]


def test_two_proxy_sessions_are_told_apart_by_start_time_alone(tmp_path):
    store = JournalStore(tmp_path)
    for session_id in ("20260722-100000-ab12", "20260722-153000-cd34"):
        store.append(_proxy_event(session_id, "proxy_heard", "user", "Секрет"))

    titles = sorted(
        journal_session_payload(summary, store)["title"]
        for summary in store.list_sessions()
    )

    assert titles == [
        "Personal proxy session 2026-07-22 10:00",
        "Personal proxy session 2026-07-22 15:30",
    ]
    assert all("Секрет" not in title for title in titles)


def _sent_text(system, request="user: Hello <PERSON_1>"):
    return f"system: {system}\n\n{request}"


def test_a_stored_sent_record_with_the_default_prompt_gets_a_split_view():
    event = _proxy_event(
        "20260722-100000-ab12",
        "proxy_sent",
        "system",
        _sent_text(DEFAULT_SYSTEM_PROMPT),
        message_count=2,
    )

    payload = journal_event_payload(event, _media_url)

    assert payload["proxy_sent"] == {
        "system_is_default": True,
        "system_text": DEFAULT_SYSTEM_PROMPT,
        "request_text": "user: Hello <PERSON_1>",
    }


def test_a_stored_sent_record_is_never_changed_by_the_split_view():
    text = _sent_text(DEFAULT_SYSTEM_PROMPT)
    event = _proxy_event("20260722-100000-ab12", "proxy_sent", "system", text)

    payload = journal_event_payload(event, _media_url)

    assert payload["text"] == text
    assert event.text == text


def test_a_stored_sent_record_with_another_system_prompt_is_not_marked_default():
    event = _proxy_event(
        "20260722-100000-ab12",
        "proxy_sent",
        "system",
        _sent_text("Answer briefly."),
    )

    payload = journal_event_payload(event, _media_url)

    assert payload["proxy_sent"] == {"system_is_default": False}


def test_a_default_prompt_with_extra_text_after_it_is_not_marked_default():
    event = _proxy_event(
        "20260722-100000-ab12",
        "proxy_sent",
        "system",
        _sent_text(DEFAULT_SYSTEM_PROMPT + " Extra."),
    )

    payload = journal_event_payload(event, _media_url)

    assert payload["proxy_sent"] == {"system_is_default": False}


@pytest.mark.parametrize("source", ["proxy_heard", "proxy_answer", "proxy_notice"])
def test_only_a_sent_record_carries_the_split_view(source):
    event = _proxy_event("20260722-100000-ab12", source, "system", _sent_text("x"))

    assert "proxy_sent" not in journal_event_payload(event, _media_url)


def _session_with_title_state(tmp_path, source, role, text, metadata=None):
    session_id = "20260724-100000-ab12"
    store = JournalStore(tmp_path)
    store.append(
        JournalEvent(
            session_id=session_id,
            timestamp="2026-10-24T10:00:00+01:00",
            source=source,
            role=role,
            text=text,
            media=[],
            transcript=None,
            metadata=metadata or {},
        )
    )
    return session_id, store


def test_session_payload_without_a_user_title_has_the_automatic_one(tmp_path):
    session_id, store = _session_with_title_state(
        tmp_path, "user", "user", "first question"
    )

    payload = journal_session_payload(store.list_sessions()[0], store)

    assert payload["title"] == "first question"
    assert payload["has_user_title"] is False


def test_user_title_wins_over_the_text_title_in_the_session_payload(tmp_path):
    session_id, store = _session_with_title_state(
        tmp_path, "user", "user", "first question"
    )
    store.rename_session(session_id, "Pump notes")

    payload = journal_session_payload(store.list_sessions()[0], store)

    assert payload["title"] == "Pump notes"
    assert payload["has_user_title"] is True


@pytest.mark.parametrize(
    ("source", "role", "metadata", "kind"),
    [
        ("context", "system", {"kind": "new_context"}, "new_context"),
        ("proxy_heard", "user", {}, "proxy_session"),
        ("mcp_canvas", "assistant", {}, "mcp_session"),
    ],
)
def test_user_title_wins_for_placeholder_sessions_and_keeps_their_kind(
    tmp_path, source, role, metadata, kind
):
    session_id, store = _session_with_title_state(
        tmp_path, source, role, "text", metadata
    )
    store.rename_session(session_id, "Mine")

    payload = journal_session_payload(store.list_sessions()[0], store)

    assert payload["title"] == "Mine"
    assert payload["has_user_title"] is True
    assert payload["title_kind"] == kind


def test_reset_restores_the_automatic_proxy_title_with_its_date_stamp(tmp_path):
    session_id, store = _session_with_title_state(
        tmp_path, "proxy_heard", "user", "private words"
    )
    store.rename_session(session_id, "Mine")
    store.rename_session(session_id, "")

    payload = journal_session_payload(store.list_sessions()[0], store)

    assert payload["title"] == "Personal proxy session 2026-07-24 10:00"
    assert payload["has_user_title"] is False


def test_corrupted_metadata_file_leaves_the_session_list_working(tmp_path):
    session_id, store = _session_with_title_state(
        tmp_path, "user", "user", "first question"
    )
    (tmp_path / session_id / "session.json").write_text("{broken", encoding="utf-8")

    payload = journal_session_payload(store.list_sessions()[0], store)

    assert payload["title"] == "first question"


def test_display_title_helper_prefers_the_user_title(tmp_path):
    session_id, store = _session_with_title_state(
        tmp_path, "user", "user", "first question"
    )
    store.rename_session(session_id, "Mine")

    assert _journal_session_title(session_id, store) == "Mine"


_PROFILE = (
    '[mcp_mode.voice_profiles.russian_baya]\nname = "Baya"\n'
    'speakers = { ru = "baya" }\n'
)
_PIPER_ROUTES = {
    "ru": PiperTtsSettings(model="ru.onnx"),
    "en": PiperTtsSettings(model="en.onnx"),
}


@pytest.mark.parametrize(
    ("base_config", "saved_before", "tts_routes"),
    [
        (_PROFILE, "", _PIPER_ROUTES),
        (
            '[tts.languages.ru]\nengine = "piper"\nmodel = "ru.onnx"\n' + _PROFILE,
            '[tts.languages.ru]\nengine = "silero"\nmodel = "v3_1_ru"\n'
            'language = "ru"\nspeaker = "eugene"\nsample_rate = 48000\n',
            None,
        ),
    ],
    ids=["engine switched in the form", "form falls back to the base engine"],
)
async def test_save_config_selection_never_saves_what_the_next_start_would_refuse(
    tmp_path, base_config, saved_before, tts_routes
):
    bus = EventBus()
    events: list[SystemEvent] = []

    async def on_system_event(event: SystemEvent) -> None:
        events.append(event)

    bus.subscribe(SystemEvent, on_system_event)
    (tmp_path / "config.toml").write_text(base_config, encoding="utf-8")
    ui_config_path = tmp_path / "config.ui.toml"
    ui_config_path.write_text(saved_before, encoding="utf-8")
    api = _iteration_2_api(bus, ui_config_path)

    api.save_config_selection("new-model", "USB Headset", tts_routes=tts_routes)
    await asyncio.sleep(0.05)

    assert ui_config_path.read_text(encoding="utf-8") == saved_before
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "config.toml",
        "config.ui.toml",
    ]
    assert [event.level for event in events] == [EventLevel.WARN]
    assert "voice_profiles.russian_baya" in events[0].message
