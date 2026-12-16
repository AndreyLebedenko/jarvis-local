import sys
import types
from dataclasses import replace
from pathlib import Path

from _support_from_test_main import _fake_app

import jarvis.app as main_module
from jarvis.app import create_live_status_console
from jarvis.core.config import BrandSettings
from jarvis.launcher.identity import LauncherIdentity
from jarvis.ui.status_console import StatusConsoleWindow, brand_payload

WORK = BrandSettings(name="Work", monogram="W", accent="#E0A03F")


def test_live_console_windows_are_titled_from_the_app_brand():
    app = _fake_app()
    app = replace(app, settings=replace(app.settings, brand=WORK))

    live_console = create_live_status_console(app)

    assert live_console.console.title == "Work - Status Console"
    assert live_console.touchstrip is not None
    assert live_console.touchstrip.title == "Work - Touchstrip"


def test_live_console_windows_of_an_unbranded_app_keep_the_current_titles():
    live_console = create_live_status_console(_fake_app())

    assert live_console.console.title == "Jarvis - Status Console"
    assert live_console.touchstrip is not None
    assert live_console.touchstrip.title == "Jarvis - Touchstrip"


def test_the_brand_reaches_the_transport_state_and_the_window_icon(monkeypatch):
    app = _fake_app()
    captured_kwargs = {}

    class _FakeUiTransportServer:
        def __init__(self, *args, **kwargs) -> None:
            del args
            captured_kwargs.update(kwargs)

        async def start(self) -> object:
            return object()

    fake_live_console = types.SimpleNamespace(
        api=object(),
        transport=None,
        create_windows=lambda: None,
        load_transport_urls=lambda info: None,
    )
    monkeypatch.setattr(main_module, "build_app", lambda settings, run_mode: app)
    monkeypatch.setattr(
        main_module,
        "create_live_status_console",
        lambda app, include_touchstrip: fake_live_console,
    )
    monkeypatch.setattr(main_module, "UiTransportServer", _FakeUiTransportServer)

    async def fake_run(
        settings=None, app=None, live_console=None, debug=False, run_mode=None
    ) -> None:
        del settings, app, live_console

    monkeypatch.setattr(main_module, "run", fake_run)
    started_icons = []

    def start_gui(callback, icon=None) -> None:
        started_icons.append(icon)
        callback()

    monkeypatch.setitem(sys.modules, "webview", types.SimpleNamespace(start=start_gui))
    monkeypatch.setattr(
        main_module,
        "load_launcher_identity",
        lambda home: LauncherIdentity("Work", Path("work.ico")),
    )

    main_module.run_with_status_console(
        settings=replace(app.settings, brand=WORK), include_touchstrip=False
    )

    assert captured_kwargs["state"].snapshot()["brand"] == brand_payload(WORK)
    assert started_icons == ["work.ico"]


class _Signal:
    def __init__(self) -> None:
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


def test_every_console_window_claims_its_taskbar_entry_when_created(monkeypatch):
    claimed = []
    monkeypatch.setattr(
        main_module,
        "load_launcher_identity",
        lambda home: LauncherIdentity("Work", Path("work.ico")),
    )
    monkeypatch.setattr(
        main_module, "set_taskbar_identity", lambda *args: claimed.append(args)
    )
    handles = iter((11, 22))

    def window_factory(**kwargs):
        handle = next(handles)
        return types.SimpleNamespace(
            events=types.SimpleNamespace(before_show=_Signal(), closing=_Signal()),
            native=types.SimpleNamespace(
                Handle=types.SimpleNamespace(ToInt64=lambda: handle)
            ),
        )

    monkeypatch.setattr(
        StatusConsoleWindow, "_default_window_factory", staticmethod(window_factory)
    )
    live_console = create_live_status_console(_fake_app())

    live_console.create_windows()
    for surface in (live_console.console, live_console.touchstrip):
        for handler in surface._window.events.before_show.handlers:
            handler()

    assert claimed == [(11, "Work", Path("work.ico")), (22, "Work", Path("work.ico"))]
