"""pywebview Status Console bridge and payload adapters."""

import asyncio
import concurrent.futures
import logging
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from jarvis.audio.devices import enumerate_input_devices
from jarvis.audio.tts_mute import TtsMuteState
from jarvis.core.bus import EventBus
from jarvis.core.config import (
    DEFAULT_BRAND_NAME,
    DEFAULT_UI_CONFIG_PATH,
    SUPPORTED_RESPONSE_MODES,
    SUPPORTED_TTS_ENGINES,
    SUPPORTED_TTS_LANGUAGE_MODES,
    SUPPORTED_TTS_LANGUAGES,
    SUPPORTED_UI_LANGUAGES,
    BrandSettings,
    ConfigError,
    Settings,
    TtsLanguageSettings,
    VadSettings,
    app_home,
    replace_ui_config,
    tts_route_field_specs,
    tts_route_values,
    update_ui_config_mcp_enabled,
)
from jarvis.core.lifecycle import ModelRequestPassKind
from jarvis.core.run_mode import RunMode, RunModePolicy
from jarvis.core.solo_session import SoloSessionState
from jarvis.core.system_log import publish_system_event
from jarvis.dialog.response_mode import ResponseMode, ResponseModeState
from jarvis.dialog.thinking_mode import ReasoningLevel, ReasoningLevelState
from jarvis.dialog.voice_guide import VoiceGuideQueueChanged
from jarvis.inputs.camera import (
    CameraCapture,
    CameraCaptureFailed,
    CameraState,
    CameraStateChanged,
)
from jarvis.journal.events import JournalEvent
from jarvis.journal.external_canvas import MCP_CANVAS_SOURCE
from jarvis.journal.proxy_exchange import PROXY_SENT_SOURCE, PROXY_SOURCES
from jarvis.journal.search import JournalSearchHit
from jarvis.journal.store import JournalSessionSummary, JournalStore
from jarvis.mcp_mode.server import McpServerStatusChanged
from jarvis.personal_proxy.reporting.sent_view import split_known_system_prompt
from jarvis.tools.builtin import CAMERA_TOOL_NAME
from jarvis.tools.host import McpModuleStatus, ToolEnablementChanged
from jarvis.tools.registry import RegisteredTool, ToolRegistry
from jarvis.ui.config_selection import (
    VAD_MAX_CHUNK_RANGE,
    VAD_MIN_CHUNK_RANGE,
    VAD_PADDING_NOISE_RMS_RANGE,
    VAD_REQUEST_END_PAUSE_RANGE,
    VAD_RESUME_COOLDOWN_RANGE,
    VAD_THRESHOLD_RANGE,
    UiConfigSelection,
    validate_response_mode,
    validate_selection,
)
from jarvis.ui.contract import (
    DataLocality,
    DataSource,
    EventLevel,
    JournalEventPayload,
    JournalMediaItem,
    JournalSearchHitPayload,
    JournalSessionPayload,
    ModelRequestSummary,
    ModuleHealth,
    ModuleId,
    RuntimeState,
    SystemEvent,
    VisibilityMode,
)
from jarvis.ui.text import (
    DEFAULT_UI_LANGUAGE,
    module_label,
    runtime_state_text,
    ui_text,
)
from jarvis.ui.visibility import VisibilityModeState

UI_DIR = Path(__file__).resolve().parent / "status_console_ui"
INDEX_HTML = UI_DIR / "index.html"
TOUCHSTRIP_HTML = UI_DIR / "touchstrip.html"
VOICE_ONLY_SESSION_TITLE = "Voice turn"
NEW_CONTEXT_SESSION_TITLE = "New context"
MCP_SESSION_TITLE = "MCP session"
PROXY_SESSION_TITLE = "Personal proxy session"


def runtime_state_payload(
    state: RuntimeState,
    substatus: str | None = None,
    language: str = DEFAULT_UI_LANGUAGE,
) -> dict:
    label, default_substatus = runtime_state_text(state, language)
    return {
        "state": state.value,
        "label": label,
        "substatus": default_substatus if substatus is None else substatus,
    }


def module_health_payload(health: ModuleHealth) -> dict:
    return {
        "module": health.module.value,
        "status": health.status.value,
        "detail": health.detail,
    }


def data_locality_payload(locality: DataLocality) -> dict:
    return {"locality": locality.value}


def data_source_payload(source: DataSource) -> dict:
    return {"source": source.value}


def mcp_state_payload(
    status: McpModuleStatus, tools: tuple[RegisteredTool, ...]
) -> dict:
    """Tools are grouped by provider kind, not listed together.

    `status` and `enabled` describe the MCP module, so only the tools that
    module actually governs may be shown under them. Builtin tools are
    local, always present, and unaffected by the MCP switch; presenting
    them inside a panel reading "External tools (MCP) - Off" told the
    owner that his camera was off while it was running (2026-07-24)."""
    mcp_available = status in {McpModuleStatus.ON, McpModuleStatus.DEGRADED}
    ordered = sorted(tools, key=lambda item: item.name)
    return {
        "status": status.value,
        "enabled": mcp_available,
        "tools": [
            _tool_payload(tool, available=mcp_available)
            for tool in ordered
            if tool.provider_kind != "builtin"
        ],
        "local_tools": [
            _tool_payload(tool, available=True)
            for tool in ordered
            if tool.provider_kind == "builtin"
        ],
    }


def mcp_server_payload(event: McpServerStatusChanged) -> dict:
    """The voice-guide server block. No `reason`: it is a raw English log
    string that names the token file's full path, and the localized reason
    already travels as the ERROR system event of the same startup report."""
    return {
        "state": event.state.value,
        "port": event.port,
    }


def voice_guide_queue_payload(event: VoiceGuideQueueChanged) -> dict:
    return {"length": event.length, "phase": event.phase.value}


def _tool_payload(tool: RegisteredTool, *, available: bool) -> dict:
    return {
        "name": tool.name,
        "provider": tool.provider,
        "provider_kind": tool.provider_kind,
        "enabled": tool.enabled,
        "available": available,
        # Model-facing text, shown to a human only on hover. It keeps
        # being written for the model; the tooltip shows whatever that
        # happens to be, and is never the only thing identifying a row.
        # If the two audiences ever genuinely conflict, the answer is a
        # separate ui_description - not a rewrite of this one into UI
        # copy (decision, task-tool-rows-name-capabilities).
        "description": tool.description,
    }


def model_request_payload(summary: ModelRequestSummary) -> dict:
    items = []
    for item in summary.items:
        payload = {"kind": item.kind.value}
        if item.audio_duration_seconds is not None:
            payload["duration_seconds"] = item.audio_duration_seconds
        items.append(payload)
    payload = {"timestamp": summary.timestamp, "items": items}
    if summary.prompt_budget is not None:
        payload["prompt_budget"] = dict(summary.prompt_budget)
    if summary.pass_kind is not ModelRequestPassKind.PRIMARY:
        payload["pass_kind"] = summary.pass_kind.value
    return payload


def model_request_log_payload(summary: ModelRequestSummary) -> dict:
    """story-v1.6.4-task-2: the events panel's user-facing record of one
    turn's request.

    It is a sibling of system_event_payload(), not an extension of it.
    SystemEvent.message is a free-form engine string the panel prints
    verbatim, so putting a rendered line there would either lose the
    translation or force the engine to know the interface language. This
    payload stays typed and the UI localizes it from the existing
    last_request_* catalog keys.

    Content rule: kinds, durations, and prompt-budget metadata only.
    There is deliberately no field here that could carry transcript text,
    clipboard text, a file name, or media bytes.
    """
    request = model_request_payload(summary)
    payload = {
        "entry": "model_request",
        "timestamp": request["timestamp"],
        "level": EventLevel.INFO.value,
        "items": request["items"],
    }
    if "pass_kind" in request:
        payload["pass_kind"] = request["pass_kind"]
    return payload


def system_event_payload(event: SystemEvent) -> dict:
    return {
        "timestamp": event.timestamp,
        "source": event.source,
        "level": event.level.value,
        "message": event.message,
        "correlation_id": event.correlation_id,
    }


def journal_event_payload(
    event: JournalEvent, media_url_for: Callable[[JournalEvent, str], str]
) -> dict:
    payload = JournalEventPayload(
        session_id=event.session_id,
        timestamp=event.timestamp,
        source=event.source,
        role=event.role,
        text=event.text,
        media=tuple(
            JournalMediaItem(path=path, url=media_url_for(event, path))
            for path in event.media
        ),
        transcript=event.transcript,
        metadata=event.metadata,
    )
    result = {
        "session_id": payload.session_id,
        "timestamp": payload.timestamp,
        "source": payload.source,
        "role": payload.role,
        "text": payload.text,
        "media": [asdict(item) for item in payload.media],
        "transcript": payload.transcript,
        "metadata": payload.metadata,
    }
    if event.source == PROXY_SENT_SOURCE:
        result["proxy_sent"] = _proxy_sent_view(event.text)
    return result


def _proxy_sent_view(stored_text: str) -> dict:
    split = split_known_system_prompt(stored_text)
    if split is None:
        return {"system_is_default": False}
    system_text, request_text = split
    return {
        "system_is_default": True,
        "system_text": system_text,
        "request_text": request_text,
    }


def journal_session_payload(
    summary: JournalSessionSummary, store: JournalStore
) -> dict:
    title, title_kind = _journal_session_title_and_kind(summary.session_id, store)
    user_title = store.read_session_metadata(summary.session_id).title
    payload = JournalSessionPayload(
        id=summary.session_id,
        start_timestamp=summary.first_timestamp,
        end_timestamp=summary.last_timestamp,
        title=title if user_title is None else user_title,
        title_kind=title_kind,
        has_user_title=user_title is not None,
        folder_path=str(store.root / summary.session_id),
    )
    return asdict(payload)


def journal_search_hit_payload(hit: JournalSearchHit) -> dict:
    payload = JournalSearchHitPayload(
        session_id=hit.session_id,
        timestamp=hit.timestamp,
        event_position=hit.event_position,
        snippet=hit.snippet,
        kind=hit.kind,
        canonical_text=hit.canonical_text,
        source=hit.source,
        caller_name=hit.caller_name,
    )
    return asdict(payload)


NEW_CONTEXT_TITLE_KIND = "new_context"
VOICE_ONLY_TITLE_KIND = "voice_only"
MCP_SESSION_TITLE_KIND = "mcp_session"
PROXY_SESSION_TITLE_KIND = "proxy_session"


def _proxy_session_title(session_id: str) -> str:
    """The start time of the session tells proxy sessions apart; no request
    text goes into a title."""
    day, clock = session_id.split("-")[:2]
    stamp = f"{day[:4]}-{day[4:6]}-{day[6:8]} {clock[:2]}:{clock[2:4]}"
    return f"{PROXY_SESSION_TITLE} {stamp}"


def _journal_session_title_and_kind(
    session_id: str, store: JournalStore
) -> tuple[str, str]:
    """Returns the session title and its kind. A placeholder title (a blank
    new context, a voice-only session with no text user turn, or an MCP-mode
    session of external answers, or a personal proxy session whose heard text
    must not become its title) carries a non-empty kind so the client
    localizes it to the active UI language; a real user-authored title carries
    an empty kind and is shown verbatim. The literal titles here remain the
    client's fallback for an unknown kind."""
    for event in store.read_session(session_id).events:
        if event.source == "context" and event.metadata.get("kind") == "new_context":
            return NEW_CONTEXT_SESSION_TITLE, NEW_CONTEXT_TITLE_KIND
        if event.source in PROXY_SOURCES:
            return _proxy_session_title(session_id), PROXY_SESSION_TITLE_KIND
        if event.role == "user" and event.text.strip():
            return event.text.strip(), ""
        if event.source == MCP_CANVAS_SOURCE:
            return MCP_SESSION_TITLE, MCP_SESSION_TITLE_KIND
    return VOICE_ONLY_SESSION_TITLE, VOICE_ONLY_TITLE_KIND


def _journal_session_title(session_id: str, store: JournalStore) -> str:
    user_title = store.read_session_metadata(session_id).title
    if user_title is not None:
        return user_title
    return _journal_session_title_and_kind(session_id, store)[0]


def thinking_mode_payload(level: ReasoningLevel) -> dict:
    return {"level": level.value, "is_enabled": level is not ReasoningLevel.OFF}


def response_mode_payload(mode: ResponseMode) -> dict:
    return {"mode": mode.value}


def run_mode_payload(policy: RunModePolicy) -> dict:
    return {
        "mode": policy.run_mode.value,
        "refused": [action.value for action in policy.refused_actions()],
    }


def brand_payload(brand: BrandSettings) -> dict:
    return {
        "name": brand.name,
        "monogram": brand.monogram,
        "accent": brand.accent,
        "is_default": brand == BrandSettings(),
    }


def status_console_title(brand_name: str) -> str:
    return f"{brand_name} - Status Console"


def touchstrip_title(brand_name: str) -> str:
    return f"{brand_name} - Touchstrip"


def visibility_mode_payload(mode: VisibilityMode) -> dict:
    return {"mode": mode.value}


@dataclass(frozen=True)
class ModelOptionsAvailable:
    """Published by StatusConsoleApi after request_model_options() resolves
    - options always includes current (see _request_model_options_async()),
    so the desktop dropdown never renders a selected value that is not
    actually one of its own options."""

    options: list[str]
    current: str


@dataclass(frozen=True)
class MicrophoneOption:
    """One selectable input device, in the shape config stores it.

    A device name is not an identifier: Windows lists one physical
    microphone once per host API under an identical name (see
    audio/devices.py). The selector therefore offers pairs, and saving
    writes both halves, so what the user picked is what gets opened."""

    device: str
    host_api: str = ""
    # Display only, and absent from a configured value, since config
    # stores identity rather than presentation. The front end falls back
    # to `device` when it is empty.
    label: str = ""


def microphone_option_payload(option: MicrophoneOption) -> dict:
    return {
        "device": option.device,
        "host_api": option.host_api,
        "label": option.label,
    }


@dataclass(frozen=True)
class MicrophoneOptionsAvailable:
    options: list[MicrophoneOption]
    current: MicrophoneOption


@dataclass(frozen=True)
class UiConfigSaved:
    """Published after save_config_selection() writes config.ui.toml -
    main.py's wire_status_console() reacts by showing the desktop's
    pending-restart indicator. No payload: the indicator only needs to
    know a save happened, not what changed."""


def config_values_payload(settings: Settings) -> dict:
    """Snapshot section for configuration iteration 2: current values,
    option lists, and validation ranges - the front-end renders and
    range-checks from this data instead of hardcoding a second copy of
    the contract. TTS routes carry only explicitly configured languages;
    an absent language means the Silero-only default is in effect."""
    routes = {
        language: {"engine": route.engine, **tts_route_values(route)}
        for language, route in sorted(settings.tts.languages.items())
    }
    return {
        "ui_language": settings.ui.language,
        "ui_language_options": list(SUPPORTED_UI_LANGUAGES),
        # The Settings form's restart-to-apply default (task 3b), sourced
        # from the Settings snapshot - the live session mode travels through
        # the separate response_mode state projection instead, so the two
        # meanings never collide in one payload key.
        "response_mode": settings.response.mode,
        "response_mode_options": list(SUPPORTED_RESPONSE_MODES),
        "vad": {
            "threshold": settings.vad.threshold,
            "max_chunk_seconds": settings.vad.max_chunk_seconds,
            "min_chunk_seconds": settings.vad.min_chunk_seconds,
            "padding_noise_rms": settings.vad.padding_noise_rms,
            "request_end_pause_seconds": settings.vad.request_end_pause_seconds,
            "resume_cooldown_seconds": settings.vad.resume_cooldown_seconds,
        },
        "vad_ranges": {
            "threshold": list(VAD_THRESHOLD_RANGE),
            "max_chunk_seconds": list(VAD_MAX_CHUNK_RANGE),
            "min_chunk_seconds": list(VAD_MIN_CHUNK_RANGE),
            "padding_noise_rms": list(VAD_PADDING_NOISE_RMS_RANGE),
            "request_end_pause_seconds": list(VAD_REQUEST_END_PAUSE_RANGE),
            "resume_cooldown_seconds": list(VAD_RESUME_COOLDOWN_RANGE),
        },
        "tts": {
            "enabled": settings.tts.enabled,
            "language_mode": settings.tts.language_mode,
            "language_mode_options": list(SUPPORTED_TTS_LANGUAGE_MODES),
            "languages": sorted(SUPPORTED_TTS_LANGUAGES),
            "engines": sorted(SUPPORTED_TTS_ENGINES),
            "schemas": {
                engine: [asdict(spec) for spec in tts_route_field_specs(engine)]
                for engine in sorted(SUPPORTED_TTS_ENGINES)
            },
            "routes": routes,
        },
    }


class ClosingEvent(Protocol):
    def __iadd__(self, callback: Callable[[], bool]) -> "ClosingEvent": ...


class WindowEvents(Protocol):
    closing: ClosingEvent


class WindowLike(Protocol):
    """Shape of the pywebview window object used by StatusConsoleWindow."""

    def destroy(self) -> None: ...
    def load_url(self, url: str) -> None: ...
    def show(self) -> None: ...
    def hide(self) -> None: ...

    events: WindowEvents


WindowFactory = Callable[..., WindowLike]


class StatusConsoleWindow:
    """Owns one pywebview window shell for a transport-served UI surface."""

    def __init__(
        self,
        window_factory: WindowFactory | None = None,
        title: str = status_console_title(DEFAULT_BRAND_NAME),
        url: str | Path = INDEX_HTML,
        width: int = 1040,
        height: int = 900,
        min_size: tuple[int, int] = (480, 420),
        resizable: bool = True,
        on_native_window: Callable[[int], None] | None = None,
    ) -> None:
        self._on_native_window = on_native_window
        self._window_factory = window_factory or self._default_window_factory
        self._window: WindowLike | None = None
        self._closed = False
        self._title = title
        self._url = url
        self._width = width
        self._height = height
        self._min_size = min_size
        self._resizable = resizable
        self._initially_hidden = False

    @property
    def title(self) -> str:
        return self._title

    @staticmethod
    def _default_window_factory(**kwargs) -> WindowLike:
        import webview

        return webview.create_window(**kwargs)

    def create(
        self,
        on_closed: Callable[[], None] | None = None,
        url: str | Path | None = None,
    ) -> WindowLike:
        self._window = self._window_factory(
            title=self._title,
            url=str(self._url if url is None else url),
            width=self._width,
            height=self._height,
            min_size=self._min_size,
            resizable=self._resizable,
            hidden=self._initially_hidden,
        )
        self._hook_native_closed(on_closed)
        self._hook_native_window()
        return self._window

    def _hook_native_window(self) -> None:
        """Reports the OS window handle once the GUI has created the window.
        getattr-guarded like _hook_native_closed, for the same fakes."""
        window = self._window
        shown = getattr(getattr(window, "events", None), "before_show", None)
        if shown is None or self._on_native_window is None:
            return
        report = self._on_native_window

        def handle_before_show(*_args: object) -> None:
            report(window.native.Handle.ToInt64())

        shown += handle_before_show

    def set_initial_visibility(self, visible: bool) -> None:
        if self._window is not None:
            raise RuntimeError("Initial visibility must be set before create().")
        self._initially_hidden = not visible

    def set_visible(self, visible: bool) -> None:
        if self._window is None or self._closed:
            return
        if visible:
            self._window.show()
        else:
            self._window.hide()

    def hide_on_user_close(self) -> None:
        window = self._window
        if window is None:
            raise RuntimeError("create() must precede hide_on_user_close().")

        def on_closing() -> bool:
            if self._closed:
                return True
            window.hide()
            return False

        window.events.closing += on_closing

    def _hook_native_closed(self, on_closed: Callable[[], None] | None) -> None:
        """Marks this surface closed when the user closes the real window
        (title-bar X), so the shell can notify the engine and optionally
        forwards the close to a callback (main.py routes the desktop
        console's close into the engine's clean shutdown path). Fake
        windows in tests have no `.events`, so this is getattr-guarded."""
        closed_event = getattr(getattr(self._window, "events", None), "closed", None)
        if closed_event is None:
            return

        def handle_closed(*_args: object) -> None:
            self._closed = True
            self._window = None
            if on_closed is not None:
                on_closed()

        closed_event += handle_closed

    def close(self) -> None:
        window, self._window = self._window, None
        self._closed = True
        if window is None:
            return
        window.destroy()

    def load_url(self, url: str) -> None:
        if self._closed:
            return
        if self._window is None:
            raise RuntimeError("create() must be called before load_url()")
        self._window.load_url(url)


class TouchstripWindow(StatusConsoleWindow):
    """Compact Status Console surface for touchstrip-sized displays."""

    def __init__(
        self,
        window_factory: WindowFactory | None = None,
        title: str = touchstrip_title(DEFAULT_BRAND_NAME),
        on_native_window: Callable[[int], None] | None = None,
    ) -> None:
        super().__init__(
            window_factory=window_factory,
            title=title,
            url=TOUCHSTRIP_HTML,
            width=900,
            height=230,
            min_size=(900, 230),
            resizable=False,
            on_native_window=on_native_window,
        )


class ClearableHistory(Protocol):
    """Shape StatusConsoleApi.reset_context() relies on."""

    def clear(self) -> None: ...


class McpControl(Protocol):
    status: McpModuleStatus
    registry: ToolRegistry

    @property
    def enabled(self) -> bool: ...

    async def enable(self) -> None: ...

    async def disable(self) -> None: ...

    def set_tool_enabled(self, name: str, enabled: bool) -> bool: ...


_MODULE_RESET_SOURCE: dict[ModuleId, str] = {
    ModuleId.BACKEND: "LLM",
    ModuleId.MICROPHONE: "STT",
    ModuleId.TTS: "TTS",
    ModuleId.MEMORY: "ENGINE",
    ModuleId.VISION: "CAPTURE",
    ModuleId.CAMERA: "CAMERA",
}

ModelOptionsSource = Callable[[], Awaitable[list[str]]]
MicrophoneOptionsSource = Callable[[], Awaitable[list["MicrophoneOption"]]]


async def _default_model_options_source(endpoint: str) -> list[str]:
    """Reads model options from the configured local Ollama endpoint.

    httpx is imported here, not at module level: this module is the UI
    bridge, and only the two default option sources touch the network/
    audio stacks - importing this module (e.g. from a pure test) must not
    pull them in."""
    import httpx

    async with httpx.AsyncClient(timeout=3.0) as client:
        response = await client.get(f"{endpoint}/api/tags")
        response.raise_for_status()
        data = response.json()
    return [
        name
        for entry in data.get("models", [])
        if (name := entry.get("model") or entry.get("name"))
    ]


async def _default_microphone_options_source() -> list[MicrophoneOption]:
    """Reads local input devices without blocking the asyncio loop.
    Enumeration lives in audio/devices.py, which is also what the capture
    path resolves through, so the selector cannot offer an identity the
    capture path is unable to open."""
    devices = await asyncio.to_thread(enumerate_input_devices)
    return [
        MicrophoneOption(
            device=device.name, host_api=device.host_api, label=device.label
        )
        for device in devices
    ]


class StatusConsoleApi:
    """Synchronous control facade that schedules work on the engine loop.

    Reached today via UiTransportServer's WS control dispatch (which
    validates arguments and raises ProtocolError before calling in) and,
    for request_shutdown() only, directly from pywebview's GUI thread
    through the desktop window's native on_closed hook. The historical
    pywebview js_api bridge was removed in v1.2.10; no create_window()
    call binds js_api anymore (verified for task-v1.5.1-2)."""

    def __init__(
        self,
        thinking_mode: ReasoningLevelState,
        history: ClearableHistory,
        bus: EventBus,
        logger: logging.Logger,
        visibility_mode: VisibilityModeState | None = None,
        loop: asyncio.AbstractEventLoop | None = None,
        shutdown_event: asyncio.Event | None = None,
        settings: Settings | None = None,
        ui_config_path: str | Path | None = None,
        model_options_source: ModelOptionsSource | None = None,
        microphone_options_source: MicrophoneOptionsSource | None = None,
        mcp_host: McpControl | None = None,
        camera_state: CameraState | None = None,
        camera_capture: CameraCapture | None = None,
        tts_mute_state: TtsMuteState | None = None,
        solo_session_state: SoloSessionState | None = None,
        response_mode: ResponseModeState | None = None,
        run_mode: RunMode = RunMode.NORMAL,
    ) -> None:
        self._loop = loop
        self._run_mode = run_mode
        self._thinking_mode = thinking_mode
        self._history = history
        self._bus = bus
        self._logger = logger
        self._visibility_mode = visibility_mode or VisibilityModeState(bus)
        self._response_mode = response_mode or ResponseModeState(bus)
        self._shutdown_event = shutdown_event
        self._pending_shutdown = False
        self._settings = settings or Settings()
        self._language = self._settings.ui.language
        self._ui_config_path = (
            app_home() / DEFAULT_UI_CONFIG_PATH
            if ui_config_path is None
            else Path(ui_config_path)
        )
        self._model_options_source = model_options_source or (
            lambda: _default_model_options_source(self._settings.backend.endpoint)
        )
        self._microphone_options_source = (
            microphone_options_source or _default_microphone_options_source
        )
        self._mcp_host = mcp_host
        self._camera_state = camera_state
        self._camera_capture = camera_capture
        self._tts_mute_state = tts_mute_state or TtsMuteState(bus)
        self._solo_session_state = solo_session_state or SoloSessionState(bus)

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self._dispatch_pending_shutdown()

    def set_shutdown_event(self, shutdown_event: asyncio.Event) -> None:
        self._shutdown_event = shutdown_event
        self._dispatch_pending_shutdown()

    def _schedule(self, coroutine: Coroutine) -> bool:
        """Single scheduling path for every control method: callers may be
        off the engine loop's thread (pywebview's GUI thread invokes
        request_shutdown() via the window's native on_closed hook), so
        real work always hops onto the engine loop via
        run_coroutine_threadsafe().

        Guards in one place: no loop yet (the window is closable before
        the engine loop exists), loop already closed (verified live on
        2026-07-07, then via the js_api bridge: a control after shutdown
        crashed pywebview's dispatch thread - the bridge is gone, but the
        GUI-thread on_closed path still must never raise into pywebview),
        the check-then-schedule race where the loop closes in between
        (run_coroutine_threadsafe() then raises RuntimeError
        synchronously), and scheduled coroutines whose exceptions would
        otherwise be silently dropped with the discarded future."""
        if self._loop is None or self._loop.is_closed():
            coroutine.close()
            return False
        try:
            future = asyncio.run_coroutine_threadsafe(coroutine, self._loop)
        except RuntimeError:
            coroutine.close()
            return False
        future.add_done_callback(self._log_scheduled_failure)
        return True

    def _log_scheduled_failure(self, future: concurrent.futures.Future) -> None:
        if future.cancelled():
            return
        exception = future.exception()
        if exception is not None:
            self._logger.error(
                "Status Console action failed on the engine loop", exc_info=exception
            )

    def toggle_thinking(self) -> None:
        self._schedule(self._thinking_mode.cycle_level(source="UI"))

    def set_reasoning_level(self, level_value: str) -> None:
        # Unknown values are rejected one layer up as a ProtocolError
        # (UiTransportServer._set_reasoning_level); a direct caller with a
        # bad value gets the ValueError. See the stale-guard resolution in
        # tasks/done/task-v1.5.1-2-stale-pywebview-guard.md.
        self._schedule(
            self._thinking_mode.set_level(ReasoningLevel(level_value), source="UI")
        )

    def set_response_mode(self, mode_value: str) -> None:
        # Unknown values are rejected one layer up as a ProtocolError
        # (UiTransportServer._set_response_mode); a direct caller with a bad
        # value gets the ValueError - validate_response_mode() is the one
        # shared check both layers run (story-v1.9.0 task 2's "defense on
        # both sides" requirement). Since task 3b this is the Status-tab
        # live toggle's write path (formerly the Settings drop-down's).
        problems = validate_response_mode(mode_value)
        if problems:
            raise ValueError("; ".join(problems))
        # Persistence is not scheduled here and never will be: the live
        # toggle changes only the running session (task 3b); the persisted
        # default is written exclusively by a Settings-tab Apply through
        # _save_config_selection_async() - keeping exactly one write path
        # per meaning of response_mode, as the story's boundary requires.
        self._schedule(
            self._response_mode.set_mode(ResponseMode(mode_value), source="UI")
        )

    def set_mcp_enabled(self, enabled: bool) -> None:
        if self._mcp_host is None:
            return
        self._schedule(self._set_mcp_enabled_async(enabled))

    def set_tts_enabled(self, enabled: bool) -> None:
        self._schedule(self._tts_mute_state.set_enabled(enabled))

    def set_solo_session_enabled(self, enabled: bool) -> None:
        self._schedule(self._solo_session_state.set_enabled(enabled))

    def set_tool_enabled(self, name: str, enabled: bool) -> None:
        if name == CAMERA_TOOL_NAME and self._camera_state is not None:
            self._schedule(self._set_camera_enabled(enabled))
            return
        if self._mcp_host is None:
            return
        changed = self._mcp_host.set_tool_enabled(name, enabled)
        if not changed:
            self._logger.warning("Ignoring stale tool toggle for %r", name)
        # Published even when the toggle was rejected as stale: the click
        # already moved the checkbox in the browser, so the row has to be
        # repainted from the engine's own state either way.
        self._schedule(self._publish_tool_enablement_changed())

    async def _publish_tool_enablement_changed(self) -> None:
        await self._bus.publish(ToolEnablementChanged, ToolEnablementChanged())

    async def _set_camera_enabled(self, enabled: bool) -> None:
        if self._camera_state is None or self._mcp_host is None:
            return
        unreachable: tuple[str, ...] = ()
        if enabled and self._camera_capture is not None:
            unreachable = await self._camera_capture.probe_all()
            if len(unreachable) == len(self._camera_capture.sources):
                self._camera_state.set_enabled(False)
                self._mcp_host.set_tool_enabled(CAMERA_TOOL_NAME, False)
                await self._bus.publish(CameraCaptureFailed, CameraCaptureFailed())
                await self._publish_tool_enablement_changed()
                return
            if unreachable:
                await publish_system_event(
                    self._bus,
                    self._logger,
                    source="CAMERA",
                    level=EventLevel.WARN,
                    log_message=(
                        "Camera enabled with unreachable source(s): "
                        f"{', '.join(unreachable)}"
                    ),
                    ui_message=ui_text(
                        "camera_sources_unreachable",
                        self._language,
                        sources=", ".join(unreachable),
                    ),
                )
        self._camera_state.set_enabled(enabled)
        self._mcp_host.set_tool_enabled(CAMERA_TOOL_NAME, enabled)
        await self._bus.publish(
            CameraStateChanged, CameraStateChanged(enabled, unreachable)
        )
        await self._publish_tool_enablement_changed()

    async def _set_mcp_enabled_async(self, enabled: bool) -> None:
        if self._mcp_host is None:
            return
        if enabled:
            await self._mcp_host.enable()
        else:
            await self._mcp_host.disable()
        update_ui_config_mcp_enabled(
            self._ui_config_path, enabled=self._mcp_host.enabled
        )

    def reset_context(self) -> None:
        self._schedule(self._reset_context_async())

    async def _reset_context_async(self) -> None:
        self._history.clear()
        await publish_system_event(
            self._bus,
            self._logger,
            source="ENGINE",
            level=EventLevel.INFO,
            log_message="Conversation context reset by user",
            ui_message=ui_text("context_reset", self._language),
        )

    def reset_module(self, module_id: str) -> None:
        # Unknown ids are rejected one layer up as a ProtocolError
        # (UiTransportServer._reset_module); a direct caller with a bad id
        # gets the ValueError.
        self._schedule(self._reset_module_async(ModuleId(module_id)))

    async def _reset_module_async(self, module: ModuleId) -> None:
        """Reports that per-module reset is not implemented yet."""
        await publish_system_event(
            self._bus,
            self._logger,
            source=_MODULE_RESET_SOURCE[module],
            level=EventLevel.WARN,
            log_message=(
                f"Reset requested for module {module.value}, but no engine "
                "reset API exists yet"
            ),
            ui_message=ui_text(
                "module_reset_unsupported",
                self._language,
                module=module_label(module, self._language),
            ),
        )

    def set_visibility_mode(self, mode_value: str) -> None:
        # Unknown modes are rejected one layer up as a ProtocolError
        # (UiTransportServer._set_visibility_mode); a direct caller with a
        # bad mode gets the ValueError.
        self._schedule(self._set_visibility_mode_async(VisibilityMode(mode_value)))

    async def _set_visibility_mode_async(self, mode: VisibilityMode) -> None:
        previous_mode = self._visibility_mode.mode
        await self._visibility_mode.set_mode(mode)
        if mode == previous_mode:
            # VisibilityModeState.set_mode() already no-ops on a redundant
            # call (no VisibilityModeChanged) - matching that here too, so
            # clicking the already-active mode does not also produce a
            # misleading "changed" SystemEvent.
            return
        await publish_system_event(
            self._bus,
            self._logger,
            source="ENGINE",
            level=EventLevel.INFO,
            log_message=f"Visibility mode set to {mode.value}",
            ui_message=ui_text(
                "hidden_mode_enabled"
                if mode is VisibilityMode.HIDDEN
                else "open_mode_restored",
                self._language,
            ),
        )

    def request_shutdown(self) -> None:
        """Guarded by the front-end's own confirm-before-destructive-action
        step (showShutdownConfirm()/confirmShutdown() in app.js, hold-to-
        confirm in touchstrip.js) - by the time this fires, the user has
        already deliberately confirmed. Sets the same shutdown_event
        main.py's shutdown hotkey sets (loop.call_soon_threadsafe(
        shutdown_event.set) in run()) - this class does no teardown itself,
        it only requests it, so run_until_shutdown() remains the single
        clean-shutdown implementation regardless of which trigger fired it.

        The intent is remembered, not dropped, if the engine loop or the
        shutdown event is not wired up yet (the window is clickable before
        run() reaches set_loop()/set_shutdown_event(), and the desktop
        front-end disables its Shutdown button on the first click - a
        silently dropped request would make UI shutdown permanently
        unreachable): the setter that completes the wiring dispatches it."""
        self._pending_shutdown = True
        self._dispatch_pending_shutdown()

    def _dispatch_pending_shutdown(self) -> None:
        if not self._pending_shutdown or self._shutdown_event is None:
            return
        if self._schedule(self._request_shutdown_async()):
            self._pending_shutdown = False

    async def _request_shutdown_async(self) -> None:
        await publish_system_event(
            self._bus,
            self._logger,
            source="ENGINE",
            level=EventLevel.INFO,
            log_message="Shutdown requested via Status Console",
            ui_message=ui_text("shutdown_requested", self._language),
        )
        self._shutdown_event.set()

    def request_model_options(self) -> None:
        self._schedule(self._request_model_options_async())

    async def _request_model_options_async(self) -> None:
        current = self._settings.backend.model
        try:
            options = await self._model_options_source()
        except Exception:
            self._logger.warning("Failed to enumerate Ollama models", exc_info=True)
            await publish_system_event(
                self._bus,
                self._logger,
                source="ENGINE",
                level=EventLevel.WARN,
                log_message=(
                    "Failed to enumerate Ollama models; degrading to current value"
                ),
                ui_message=ui_text("model_options_failed", self._language),
            )
            options = []
        if current not in options:
            options = [current, *options]
        await self._bus.publish(
            ModelOptionsAvailable,
            ModelOptionsAvailable(options=options, current=current),
        )

    def request_microphone_options(self) -> None:
        self._schedule(self._request_microphone_options_async())

    async def _request_microphone_options_async(self) -> None:
        current = MicrophoneOption(
            device=self._settings.microphone.device,
            host_api=self._settings.microphone.host_api,
        )
        try:
            options = await self._microphone_options_source()
        except Exception:
            self._logger.warning(
                "Failed to enumerate microphone devices", exc_info=True
            )
            await publish_system_event(
                self._bus,
                self._logger,
                source="STT",
                level=EventLevel.WARN,
                log_message=(
                    "Failed to enumerate microphone devices; degrading to current value"
                ),
                ui_message=ui_text("microphone_options_failed", self._language),
            )
            options = []
        # Identity, not the whole option: a configured device carries no
        # label, so comparing the dataclasses would list the current
        # microphone twice - once bare, once as enumerated.
        identities = {(option.device, option.host_api) for option in options}
        if (current.device, current.host_api) not in identities:
            options = [current, *options]
        await self._bus.publish(
            MicrophoneOptionsAvailable,
            MicrophoneOptionsAvailable(options=options, current=current),
        )

    def save_config_selection(
        self,
        model: str,
        microphone_device: str,
        *,
        microphone_host_api: str = "",
        ui_language: str | None = None,
        response_mode: str | None = None,
        vad: VadSettings | None = None,
        tts_routes: dict[str, TtsLanguageSettings] | None = None,
        tts_enabled: bool | None = None,
        tts_language_mode: str | None = None,
    ) -> None:
        selection = UiConfigSelection(
            model=model,
            microphone_device=microphone_device,
            microphone_host_api=microphone_host_api,
            ui_language=ui_language,
            # None (the field absent from this save) stays None through to
            # write_ui_config, which then omits the [response] section -
            # preserving config.toml's or a previously Applied default, the
            # same optional-field layering as ui_language/vad above. Only a
            # form that explicitly names a mode may rewrite it.
            response_mode=response_mode,
            vad=vad,
            tts_routes=tts_routes,
            tts_enabled=tts_enabled,
            tts_language_mode=tts_language_mode,
        )
        self._schedule(self._save_config_selection_async(selection))

    def _persisted_mcp_enabled(self) -> bool:
        # MCP mode and the personal proxy never enable the host, so its live
        # state would persist [mcp] enabled = false for the next normal start.
        if self._mcp_host is None or self._run_mode is not RunMode.NORMAL:
            return self._settings.mcp.enabled
        return self._mcp_host.enabled

    async def _save_config_selection_async(self, selection: UiConfigSelection) -> None:
        """Writes restart-to-apply UI config after validating selections.

        The front-end mirrors the same checks (defense on both sides);
        validate_selection() is the authority for what gets written."""
        problems = validate_selection(selection)
        if problems:
            self._logger.warning("Ignoring config menu save: %s", "; ".join(problems))
            rejected_key = (
                "config_save_rejected_no_model"
                if problems == ["model must not be empty"]
                else "config_save_rejected_invalid"
            )
            await publish_system_event(
                self._bus,
                self._logger,
                source="ENGINE",
                level=EventLevel.WARN,
                log_message=f"Config menu save rejected: {'; '.join(problems)}",
                ui_message=ui_text(rejected_key, self._language),
            )
            return
        try:
            replace_ui_config(
                self._ui_config_path,
                model=selection.model,
                microphone_device=selection.microphone_device,
                microphone_host_api=selection.microphone_host_api,
                ui_language=selection.ui_language,
                vad=selection.vad,
                tts_routes=selection.tts_routes,
                tts_enabled=selection.tts_enabled,
                tts_language_mode=selection.tts_language_mode,
                mcp_enabled=self._persisted_mcp_enabled(),
                # The Settings form's own restart-to-apply choice for the mode
                # a new launch starts in (task 3b) - NOT the live session
                # value, which only the Status-tab buttons and the hotkey
                # change and which no Apply may rewrite behind the user's back.
                response_mode=selection.response_mode,
            )
        except ConfigError as error:
            await publish_system_event(
                self._bus,
                self._logger,
                source="ENGINE",
                level=EventLevel.WARN,
                log_message=f"Config menu save rejected: {error}",
                ui_message=ui_text(
                    "config_save_rejected_would_not_load",
                    self._language,
                    reason=str(error),
                ),
            )
            return
        await publish_system_event(
            self._bus,
            self._logger,
            source="ENGINE",
            level=EventLevel.INFO,
            log_message=(
                "Config menu saved "
                f"(model={selection.model!r}, "
                f"microphone={selection.microphone_device!r}, "
                f"microphone_host_api={selection.microphone_host_api!r}, "
                f"ui_language={selection.ui_language!r}, "
                f"vad={'set' if selection.vad else 'default'}, "
                f"tts_routes={'set' if selection.tts_routes else 'default'}, "
                f"tts_enabled={selection.tts_enabled!r}, "
                f"tts_language_mode={selection.tts_language_mode!r}); "
                "restart to apply"
            ),
            ui_message=ui_text("config_saved_restart_to_apply", self._language),
        )
        await self._bus.publish(UiConfigSaved, UiConfigSaved())
