"""Standalone `--workspace`: argument handling, one project context handed to
the components that need it, start-up lines, and no process-level state."""

import asyncio
import logging
from pathlib import Path

import pytest
from _project_support import VALID_ID, valid_manifest_text, write_project
from _support_from_test_main import (
    _FakeBackend,
    _FakeCaptureInput,
    _FakeTtsOutput,
)

import jarvis.app as main_module
import jarvis.inputs.hotkeys as hotkeys_module
from jarvis.app import build_app, parse_args, run, unwire, wire
from jarvis.app_project import (
    WORKSPACE_STARTUP_FAILED_EXIT_CODE,
    report_project_startup,
)
from jarvis.core.bus import EventBus
from jarvis.core.config import JournalSettings, Settings
from jarvis.core.lifecycle import ModelRequestStarted
from jarvis.core.run_mode import RunMode
from jarvis.core.runtime_paths import runtime_paths
from jarvis.core.single_instance import HeldInstance
from jarvis.dialog.backend import LatencyMetrics, ResponseComplete, ResponseToken
from jarvis.journal import JournalStore
from jarvis.project import (
    GrantStore,
    ProjectContext,
    RequestedScope,
    new_record,
    save_grant_store,
)
from jarvis.project.manifest import new_project_id
from jarvis.project.workspace import load_workspace
from jarvis.tools.registry import RegisteredTool

SCOPE_TEXT = '\n[scope]\ntools = ["lookup"]\n'
APPROVED_AT = "2026-12-03T12:00:00+00:00"


class _HeldGuard(HeldInstance):
    def __init__(self) -> None:
        pass

    def release(self) -> None:
        pass


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        journal=JournalSettings(enabled=True, root=str(tmp_path / "journal")),
        config_dir=tmp_path / "app_home",
    )


def _project_dir(tmp_path: Path, name: str = "project") -> Path:
    root = tmp_path / name
    root.mkdir()
    write_project(root, SCOPE_TEXT)
    return root


def _app(tmp_path: Path, project: ProjectContext | None, **overrides):
    return build_app(
        _settings(tmp_path),
        backend=_FakeBackend(),
        tts_output=_FakeTtsOutput(),
        capture_input=_FakeCaptureInput(),
        project=project,
        **overrides,
    )


def _app_records(caplog) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.name == "jarvis.app"]


def _approve(app, root: Path) -> None:
    store = GrantStore().with_record(
        new_record(
            VALID_ID, root.resolve(), RequestedScope(tools=("lookup",)), APPROVED_AT
        )
    )
    save_grant_store(app.paths.project_grants_file, store)


# --- arguments ----------------------------------------------------------------


def test_the_flag_takes_a_directory():
    assert parse_args(["--workspace", "some dir"]).workspace == "some dir"


def test_without_the_flag_there_is_no_workspace():
    assert parse_args([]).workspace is None


@pytest.mark.parametrize(
    "others",
    [["--mcp-mode"], ["--status-console", "--personal-proxy"]],
)
def test_the_flag_cannot_be_combined_with_mcp_mode_or_the_personal_proxy(
    others, capsys
):
    with pytest.raises(SystemExit) as raised:
        parse_args(["--workspace", "x", *others])

    assert raised.value.code == 2
    assert "--workspace" in capsys.readouterr().err


# --- main ---------------------------------------------------------------------


def test_main_starts_the_console_run_with_the_loaded_project(tmp_path, monkeypatch):
    root = _project_dir(tmp_path)
    launches: list[dict] = []
    monkeypatch.setattr(
        main_module, "run_with_status_console", lambda **kwargs: launches.append(kwargs)
    )

    main_module.main(["--status-console", "--workspace", str(root)], acquire=_HeldGuard)

    assert launches == [
        {
            "include_touchstrip": True,
            "debug": False,
            "run_mode": RunMode.NORMAL,
            "project": ProjectContext(id=VALID_ID, name="Demo", root=root.resolve()),
        }
    ]


def test_main_starts_the_headless_run_with_the_loaded_project(tmp_path, monkeypatch):
    root = _project_dir(tmp_path)
    runs: list[dict] = []

    async def fake_run(**kwargs) -> None:
        runs.append(kwargs)

    monkeypatch.setattr(main_module, "run", fake_run)

    main_module.main(["--workspace", str(root)], acquire=_HeldGuard)

    assert runs == [
        {
            "run_mode": RunMode.NORMAL,
            "project": ProjectContext(id=VALID_ID, name="Demo", root=root.resolve()),
        }
    ]


def test_main_without_the_flag_starts_the_headless_run_as_before(monkeypatch):
    runs: list[dict] = []

    async def fake_run(**kwargs) -> None:
        runs.append(kwargs)

    monkeypatch.setattr(main_module, "run", fake_run)

    main_module.main([], acquire=_HeldGuard)

    assert runs == [{"run_mode": RunMode.NORMAL}]


@pytest.mark.parametrize("console", [[], ["--status-console"]])
def test_a_missing_project_ends_start_up_with_one_line_and_its_own_exit_code(
    tmp_path, monkeypatch, capsys, console
):
    missing = tmp_path / "nowhere"
    started: list[str] = []

    async def fake_run(**kwargs) -> None:
        started.append("run")

    monkeypatch.setattr(main_module, "run", fake_run)
    monkeypatch.setattr(
        main_module, "run_with_status_console", lambda **kwargs: started.append("ui")
    )

    def acquire():
        started.append("guard")
        return _HeldGuard()

    with pytest.raises(SystemExit) as raised:
        main_module.main([*console, "--workspace", str(missing)], acquire=acquire)

    assert raised.value.code == WORKSPACE_STARTUP_FAILED_EXIT_CODE
    assert raised.value.code not in (
        0,
        1,
        2,
        main_module.ALREADY_RUNNING_EXIT_CODE,
        main_module.MCP_MODE_STARTUP_FAILED_EXIT_CODE,
        main_module.PERSONAL_PROXY_STARTUP_FAILED_EXIT_CODE,
    )
    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1
    assert str(missing) in lines[0]
    assert "not an existing directory" in lines[0]
    assert started == []


def test_a_directory_that_is_not_a_project_ends_start_up_naming_it(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(main_module, "run", lambda **kwargs: None)

    with pytest.raises(SystemExit) as raised:
        main_module.main(["--workspace", str(tmp_path)], acquire=_HeldGuard)

    assert raised.value.code == WORKSPACE_STARTUP_FAILED_EXIT_CODE
    assert str(tmp_path / ".jarvis.local") in capsys.readouterr().err


def test_an_invalid_manifest_ends_start_up_naming_the_file(
    tmp_path, monkeypatch, capsys
):
    (tmp_path / ".jarvis.local").mkdir()
    (tmp_path / ".jarvis.local" / "project.toml").write_text(
        "[project]\n", encoding="utf-8"
    )
    monkeypatch.setattr(main_module, "run", lambda **kwargs: None)

    with pytest.raises(SystemExit) as raised:
        main_module.main(["--workspace", str(tmp_path)], acquire=_HeldGuard)

    assert raised.value.code == WORKSPACE_STARTUP_FAILED_EXIT_CODE
    assert str(tmp_path / ".jarvis.local" / "project.toml") in capsys.readouterr().err


def test_a_running_jarvis_is_not_asked_about_a_project_that_fails_to_load(
    tmp_path, monkeypatch, capsys
):
    """The project is checked before the single-instance guard, as the
    personal proxy's settings are."""
    guards: list[str] = []

    def acquire():
        guards.append("acquired")
        return _HeldGuard()

    with pytest.raises(SystemExit):
        main_module.main(["--workspace", str(tmp_path / "x")], acquire=acquire)

    assert guards == []


# --- one context, handed to the components ---------------------------------------


async def test_the_recorder_of_a_project_run_labels_its_sessions(tmp_path):
    root = _project_dir(tmp_path)
    app = _app(tmp_path, load_workspace(str(root)))

    await app.journal_recorder.record_text_user("hello")
    await app.journal_recorder.wait_for_pending()

    session = app.journal_recorder.session_id
    assert (
        JournalStore(app.paths.journal_root).read_session_metadata(session).project
        == VALID_ID
    )


async def test_a_run_without_a_project_leaves_sessions_unlabelled(tmp_path):
    app = _app(tmp_path, None)

    await app.journal_recorder.record_text_user("hello")
    await app.journal_recorder.wait_for_pending()

    session = app.journal_recorder.session_id
    assert (
        JournalStore(app.paths.journal_root).read_session_metadata(session).project
        is None
    )
    assert app.project is None
    assert app.project_access is None


async def test_the_dispatcher_of_a_project_run_refuses_a_tool_that_is_not_granted(
    tmp_path,
):
    root = _project_dir(tmp_path)
    app = _app(tmp_path, load_workspace(str(root)))
    await app.mcp_host.enable()
    app.mcp_host.registry.set_provider_tools(
        "search",
        [RegisteredTool(name="lookup", description="", schema={}, provider="search")],
    )

    result = await app.mcp_host.dispatcher.dispatch("lookup", {})
    await app.mcp_host.disable()

    assert not result.ok
    assert result.error == "Tool not granted for this project: 'lookup'"


async def test_two_apps_in_one_process_keep_their_own_projects(tmp_path):
    first_root = _project_dir(tmp_path, "first")
    second_root = tmp_path / "second"
    second_root.mkdir()
    second_id = new_project_id()
    write_project(second_root)
    (second_root / ".jarvis.local" / "project.toml").write_text(
        valid_manifest_text(second_id), encoding="utf-8"
    )
    first_app = build_app(
        _settings(tmp_path / "one"),
        backend=_FakeBackend(),
        tts_output=_FakeTtsOutput(),
        capture_input=_FakeCaptureInput(),
        project=load_workspace(str(first_root)),
    )
    second_app = build_app(
        _settings(tmp_path / "two"),
        backend=_FakeBackend(),
        tts_output=_FakeTtsOutput(),
        capture_input=_FakeCaptureInput(),
        project=load_workspace(str(second_root)),
    )

    for app in (first_app, second_app):
        await app.journal_recorder.record_text_user("hello")
        await app.journal_recorder.wait_for_pending()

    labels = [
        JournalStore(app.paths.journal_root)
        .read_session_metadata(app.journal_recorder.session_id)
        .project
        for app in (first_app, second_app)
    ]
    assert labels == [VALID_ID, second_id]


@pytest.mark.parametrize("mode", [RunMode.MCP, RunMode.PERSONAL_PROXY])
def test_a_project_is_refused_outside_the_standalone_run(tmp_path, mode):
    root = _project_dir(tmp_path)

    with pytest.raises(ValueError, match="standalone"):
        _app(tmp_path, load_workspace(str(root)), run_mode=mode)


async def test_the_spoken_replies_of_a_project_run_use_the_dictionary_of_that_project(
    tmp_path, monkeypatch
):
    root = _project_dir(tmp_path)
    (root / ".jarvis.local" / "pronunciation.toml").write_text(
        '[terms]\n"Kubernetes" = "кубернетис"\n', encoding="utf-8"
    )
    spoken: list[tuple[str, str]] = []

    class _Engine:
        async def synthesize(self, text: str, language: str = "ru") -> bytes:
            spoken.append((text, language))
            return text.encode()

    async def discard(audio: bytes) -> None:
        return None

    real_tts_output = main_module.TtsOutput
    monkeypatch.setattr(main_module, "build_tts_engine", lambda *_: _Engine())
    monkeypatch.setattr(
        main_module,
        "TtsOutput",
        lambda *args, **kwargs: real_tts_output(*args, play=discard, **kwargs),
    )
    app = build_app(
        _settings(tmp_path),
        backend=_FakeBackend(),
        capture_input=_FakeCaptureInput(),
        project=load_workspace(str(root)),
    )

    await app.tts_output.on_request_started(
        ModelRequestStarted(timestamp=0.0, inputs=(), audio_duration_seconds=None)
    )
    await app.tts_output.on_token(ResponseToken(text="Kubernetes готов. "))
    await app.tts_output.on_response_complete(
        ResponseComplete(metrics=LatencyMetrics(0.0, 0.0, 0.0, 0), done_reason="stop")
    )
    await app.tts_output.wait_for_pending()

    assert spoken == [("кубернетис", "ru"), ("готов.", "ru")]


# --- start-up lines -----------------------------------------------------------


async def test_start_up_logs_the_project_and_warns_once_when_it_is_not_approved(
    tmp_path, caplog
):
    root = _project_dir(tmp_path)
    app = _app(tmp_path, load_workspace(str(root)))

    with caplog.at_level(logging.INFO, logger="jarvis.app"):
        await report_project_startup(app)

    records = [(r.levelno, r.getMessage()) for r in _app_records(caplog)]
    assert records == [
        (
            logging.INFO,
            f"Project 'Demo' (id {VALID_ID}) at {root.resolve()}: grant not approved",
        ),
        (
            logging.WARNING,
            f"Project 'Demo' at {root.resolve()} has no approved grant "
            "(not approved); no MCP tool is offered inside it. To approve it, "
            f"run: python -m jarvis.project grant {root.resolve()}",
        ),
    ]


async def test_start_up_logs_one_info_line_and_no_warning_for_an_approved_project(
    tmp_path, caplog
):
    root = _project_dir(tmp_path)
    app = _app(tmp_path, load_workspace(str(root)))
    _approve(app, root)

    with caplog.at_level(logging.INFO, logger="jarvis.app"):
        await report_project_startup(app)

    assert [(r.levelno, r.getMessage()) for r in _app_records(caplog)] == [
        (
            logging.INFO,
            f"Project 'Demo' (id {VALID_ID}) at {root.resolve()}: grant approved",
        )
    ]


async def test_a_project_changed_after_approval_is_started_with_a_warning(
    tmp_path, caplog
):
    root = _project_dir(tmp_path)
    app = _app(tmp_path, load_workspace(str(root)))
    _approve(app, root)
    write_project(root, '\n[scope]\ntools = ["lookup", "more"]\n')

    with caplog.at_level(logging.INFO, logger="jarvis.app"):
        await report_project_startup(app)

    records = _app_records(caplog)
    assert [r.levelno for r in records] == [logging.INFO, logging.WARNING]
    assert "grant changed since approval" in records[0].getMessage()


async def test_a_run_without_a_project_says_nothing_about_one(tmp_path, caplog):
    app = _app(tmp_path, None)

    with caplog.at_level(logging.INFO, logger="jarvis.app"):
        await report_project_startup(app)

    assert _app_records(caplog) == []


async def test_run_reports_the_project_before_it_starts_working(
    tmp_path, monkeypatch, caplog
):
    root = _project_dir(tmp_path)
    app = _app(tmp_path, load_workspace(str(root)))
    app.history_projection_lifecycle = None
    registered: dict = {}

    class _Hotkeys:
        def register(self, binding, callback) -> None:
            registered[binding] = callback

        def start(self) -> None:
            pass

        def stop(self) -> None:
            pass

    monkeypatch.setattr(main_module, "configure_logging", lambda *_: None)
    monkeypatch.setattr(main_module, "ensure_generated", lambda *_: None)
    monkeypatch.setattr(main_module, "_background_work", lambda app, settings: [])
    monkeypatch.setattr(hotkeys_module, "WindowsHotkeyProvider", lambda: _Hotkeys())
    settings = app.settings

    with caplog.at_level(logging.INFO, logger="jarvis.app"):
        running = asyncio.create_task(
            run(settings=settings, app=app, shutdown_provider=_Hotkeys())
        )
        for _ in range(500):
            if settings.hotkeys.shutdown in registered:
                break
            await asyncio.sleep(0.01)
        registered[settings.hotkeys.shutdown]()
        await asyncio.wait_for(running, timeout=5)

    records = _app_records(caplog)
    assert any("grant not approved" in r.getMessage() for r in records)
    assert (
        sum(
            1
            for r in records
            if r.levelno == logging.WARNING and "approve" in r.getMessage()
        )
        == 1
    )


async def test_run_refuses_a_project_other_than_the_one_its_app_was_built_for(
    tmp_path, monkeypatch
):
    root = _project_dir(tmp_path)
    app = _app(tmp_path, None)
    monkeypatch.setattr(main_module, "configure_logging", lambda *_: None)
    monkeypatch.setattr(main_module, "ensure_generated", lambda *_: None)

    with pytest.raises(ValueError, match="another project"):
        await run(settings=app.settings, app=app, project=load_workspace(str(root)))


def test_the_grant_store_of_a_project_run_is_the_one_the_grant_command_writes(
    tmp_path,
):
    settings = _settings(tmp_path)

    assert runtime_paths(settings).project_grants_file == (
        tmp_path / "app_home" / "project_grants.json"
    )


async def test_a_reply_is_spoken_with_the_dictionary_but_shown_and_journaled_as_written(
    tmp_path, monkeypatch
):
    root = _project_dir(tmp_path)
    (root / ".jarvis.local" / "pronunciation.toml").write_text(
        '[terms]\n"Kubernetes" = "кубернетис"\n', encoding="utf-8"
    )
    spoken: list[str] = []
    shown: list[str] = []

    class _Engine:
        async def synthesize(self, text: str, language: str = "ru") -> bytes:
            spoken.append(text)
            return text.encode()

    async def discard(audio: bytes) -> None:
        return None

    real_tts_output = main_module.TtsOutput
    monkeypatch.setattr(main_module, "build_tts_engine", lambda *_: _Engine())
    monkeypatch.setattr(
        main_module,
        "TtsOutput",
        lambda *args, **kwargs: real_tts_output(*args, play=discard, **kwargs),
    )
    bus = EventBus()

    class _AnsweringBackend(_FakeBackend):
        async def iter_chat(
            self,
            messages,
            images_b64=None,
            reasoning_level=None,
            tools=None,
            *,
            options,
        ):
            yield {"message": {"content": "Kubernetes готов. "}}
            yield {"message": {"content": ""}, "done": True}

    async def on_token(event: ResponseToken) -> None:
        shown.append(event.text)

    bus.subscribe(ResponseToken, on_token)
    app = build_app(
        _settings(tmp_path),
        bus=bus,
        backend=_AnsweringBackend(),
        capture_input=_FakeCaptureInput(),
        project=load_workspace(str(root)),
    )
    subscriptions = wire(app)

    await app.orchestrator.submit_text_input("hello")
    await app.tts_output.wait_for_pending()
    await app.journal_recorder.wait_for_pending()
    unwire(app, subscriptions)

    session = app.journal_recorder.session_id
    journaled = [
        record.event.text
        for record in JournalStore(app.paths.journal_root).read_session(session).records
        if record.event.role == "assistant"
    ]
    assert shown == ["Kubernetes готов. "]
    assert journaled == ["Kubernetes готов. "]
    assert spoken == ["кубернетис", "готов."]
