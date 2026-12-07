"""Agent-run check of installer task 13 (standalone `--workspace`), the part of
manual/installer-13-standalone-workspace-handoff.md that needs no speakers, no
microphone and no live model.

It builds the real standalone app for a scratch project (build_app with the
project, wire, the real TtsOutput and McpHost), with three stand-ins: a scripted
model, a TTS engine that records the text it is given instead of voicing it,
and a temporary app home (journal and grant store), so the repository's
project_grants.json, journal and config.toml are never touched. Real: the
`python -m jarvis.project init` command, the grant and revoke commands (run
against the temporary store), the stdio probe MCP server
manual/installer_13_probe_mcp_server.py in its own process, session.json.

Run from the repository root:
    .venv\\Scripts\\python.exe manual\\installer_13_agent_run.py
It prints one line per check (PASS/FAIL, expected, actual) and exits 0 only
when every check passed. It takes no single-instance guard, registers no
hotkey and opens no window or audio device.
"""

import asyncio
import io
import json
import logging
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

import jarvis.app as app_module
from jarvis.app import build_app, unwire, wire
from jarvis.app_project import report_project_startup
from jarvis.core.bus import EventBus
from jarvis.core.config import (
    DataBoundary,
    JournalSettings,
    McpServerSettings,
    McpSettings,
    ResponseSettings,
    Settings,
    TtsSettings,
)
from jarvis.dialog.backend import OllamaBackend, ResponseToken
from jarvis.journal import JournalStore
from jarvis.project.grant_commands import CommandIo, run_grant, run_revoke
from jarvis.project.workspace import load_workspace

REPOSITORY = Path(__file__).resolve().parents[1]
PROBE_SERVER = REPOSITORY / "manual" / "installer_13_probe_mcp_server.py"
DICTIONARY = (
    '[terms]\n"nginx" = "энджин икс"\n"Kubernetes" = "кубернетис"\n"okna" = "+окна"\n'
)
REPEAT_REQUEST = "Repeat: first nginx, second Kubernetes."
REPEAT_ANSWER = "First nginx, second Kubernetes. Say okna now. "
LANGUAGE_MODES = ("dynamic", "request")
SPOKEN_AS_DICTIONARY_SAYS = [
    ("First", "en"),
    ("энджин икс,", "ru"),
    ("second", "en"),
    ("кубернетис.", "ru"),
    ("Say", "en"),
    ("+окна", "ru"),
    ("now.", "en"),
]


class ScriptedModel(OllamaBackend):
    """Answers like a model that always tries the tool it is asked about,
    offered or not, so both the offered list and the dispatcher are tested."""

    def __init__(self, bus: EventBus) -> None:
        super().__init__(bus, Settings().backend)
        self.offered: list[list[str]] = []

    async def iter_chat(  # type: ignore[override]
        self,
        messages,
        images_b64=None,
        reasoning_level=None,
        tools=None,
        *,
        options,
    ) -> AsyncIterator[dict]:
        last = messages[-1]
        if tools is not None:
            self.offered.append(sorted(t["function"]["name"] for t in tools))
        if last.get("role") == "tool":
            text = f"Tool said: {last.get('content')} "
            yield {"message": {"content": text}}
        elif "probe_" in str(last.get("content")):
            name = "probe_echo" if "probe_echo" in last["content"] else "probe_time"
            arguments = {"text": "ping"} if name == "probe_echo" else {}
            call = {"function": {"name": name, "arguments": arguments}}
            yield {"message": {"content": "", "tool_calls": [call]}}
        else:
            yield {"message": {"content": REPEAT_ANSWER}}
        yield {"message": {"content": ""}, "done": True}


class RecordingEngine:
    def __init__(self) -> None:
        self.spoken: list[tuple[str, str]] = []

    async def synthesize(self, text: str, language: str = "ru") -> bytes:
        self.spoken.append((text, language))
        return text.encode()


class LogRecords(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(f"{record.levelname} {record.name}: {record.getMessage()}")

    def matching(self, text: str) -> list[str]:
        return [line for line in self.lines if text in line]


class Report:
    def __init__(self) -> None:
        self.failed = 0

    def check(self, name: str, expected: object, actual: object) -> None:
        ok = expected == actual
        self.failed += 0 if ok else 1
        print(f"{'PASS' if ok else 'FAIL'} {name}")
        print(f"     expected: {expected!r}")
        print(f"     actual:   {actual!r}")


def command_io(answer: str = "") -> tuple[CommandIo, io.StringIO]:
    out = io.StringIO()
    return CommandIo(io.StringIO(answer), out, out), out


async def one_turn(app, text: str) -> None:
    await app.orchestrator.submit_text_input(text)
    await app.tts_output.wait_for_pending()
    await app.journal_recorder.wait_for_pending()


def build(
    home: Path,
    project_dir: Path,
    engine: RecordingEngine,
    shown: list[str],
    language_mode: str = "dynamic",
    response_mode: str = "text",
):
    settings = Settings(
        tts=TtsSettings(language_mode=language_mode),
        response=ResponseSettings(mode=response_mode),
        journal=JournalSettings(enabled=True, root=str(home / "journal")),
        config_dir=home,
        mcp=McpSettings(
            enabled=True,
            servers={
                "workspace_probe": McpServerSettings(
                    command=sys.executable,
                    args=(str(PROBE_SERVER),),
                    data_boundary=DataBoundary.LOCAL,
                )
            },
        ),
    )
    bus = EventBus()

    async def on_token(event: ResponseToken) -> None:
        shown.append(event.text)

    bus.subscribe(ResponseToken, on_token)
    model = ScriptedModel(bus)
    app = build_app(
        settings,
        bus=bus,
        backend=model,
        capture_input=object(),
        project=load_workspace(str(project_dir)),
    )
    return app, model


async def check_spoken_forms(
    report: Report, app, engine: RecordingEngine, language_mode: str
) -> None:
    engine.spoken.clear()
    await one_turn(app, REPEAT_REQUEST)
    report.check(
        f"step 5 [voice answers, language_mode {language_mode}]: each dictionary "
        "form is voiced by the route of its own script, the rest by the language "
        "of the unit",
        SPOKEN_AS_DICTIONARY_SAYS,
        engine.spoken,
    )


async def check_spoken_forms_in_every_language_mode(
    report: Report,
    home: Path,
    project_dir: Path,
    engine: RecordingEngine,
) -> None:
    for language_mode in LANGUAGE_MODES:
        app, _ = build(home, project_dir, engine, [], language_mode, "voice")
        subscriptions = wire(app)
        await check_spoken_forms(report, app, engine, language_mode)
        unwire(app, subscriptions)


async def main() -> int:
    report = Report()
    logs = LogRecords()
    logging.getLogger().addHandler(logs)
    logging.getLogger().setLevel(logging.INFO)
    engine = RecordingEngine()

    async def discard(audio: bytes) -> None:
        return None

    real_tts_output = app_module.TtsOutput
    app_module.build_tts_engine = lambda *_: engine
    app_module.TtsOutput = lambda *a, **k: real_tts_output(*a, play=discard, **k)

    with tempfile.TemporaryDirectory(prefix="jarvis-ws13-agent-") as scratch:
        home = Path(scratch) / "app_home"
        home.mkdir()
        project_dir = Path(scratch) / "project"
        project_dir.mkdir()
        grants_file = home / "project_grants.json"

        created = subprocess.run(
            [
                sys.executable,
                "-m",
                "jarvis.project",
                "init",
                str(project_dir),
                "--name",
                "AgentCheck",
            ],
            capture_output=True,
            text=True,
            cwd=REPOSITORY,
            check=False,
        )
        print(created.stdout.strip() or created.stderr.strip())
        local = project_dir / ".jarvis.local"
        with (local / "project.toml").open("a", encoding="utf-8") as manifest:
            manifest.write('\n[scope]\ntools = ["probe_echo"]\n')
        (local / "pronunciation.toml").write_text(DICTIONARY, encoding="utf-8")
        project = load_workspace(str(project_dir))

        # Step 4: start on an unapproved project.
        shown: list[str] = []
        app, model = build(home, project_dir, engine, shown)
        subscriptions = wire(app)
        await app.mcp_host.enable()
        await report_project_startup(app)
        start_lines = logs.matching("Project 'AgentCheck'")
        report.check(
            "step 4: start-up lines of an unapproved project",
            [
                f"INFO jarvis.app: Project 'AgentCheck' (id {project.id}) at "
                f"{project.root}: grant not approved",
                f"WARNING jarvis.app: Project 'AgentCheck' at {project.root} has no "
                "approved grant (not approved); no MCP tool is offered inside it. To "
                f"approve it, run: python -m jarvis.project grant {project.root}",
            ],
            start_lines,
        )
        registered = sorted(tool.name for tool in app.mcp_host.registry.all())
        report.check(
            "step 4: probe server connected, its tools registered",
            True,
            {"probe_echo", "probe_time"} <= set(registered),
        )

        # Step 5: dictionary in speech only, label, edit applies next reply.
        await check_spoken_forms_in_every_language_mode(
            report, home, project_dir, engine
        )
        engine.spoken.clear()
        shown.clear()
        await one_turn(app, REPEAT_REQUEST)
        report.check(
            "step 5: spoken text uses the dictionary",
            True,
            any("энджин икс" in t for t, _ in engine.spoken)
            and any("кубернетис" in t for t, _ in engine.spoken),
        )
        report.check("step 5: screen text as written", [REPEAT_ANSWER], shown)
        session = app.journal_recorder.session_id
        store = JournalStore(app.paths.journal_root)
        journaled = [
            r.event.text
            for r in store.read_session(session).records
            if r.event.role == "assistant"
        ]
        report.check("step 5: journal text as written", [REPEAT_ANSWER], journaled)
        metadata = json.loads(
            (app.paths.journal_root / session / "session.json").read_text("utf-8")
        )
        report.check("step 5: session label", project.id, metadata.get("project"))

        (local / "pronunciation.toml").rename(local / "pronunciation.toml.off")
        engine.spoken.clear()
        await one_turn(app, REPEAT_REQUEST)
        spoken_off = " ".join(t for t, _ in engine.spoken)
        report.check(
            "step 5: file renamed, next reply spoken as written",
            (True, False),
            (
                "nginx" in spoken_off and "Kubernetes" in spoken_off,
                "энджин" in spoken_off,
            ),
        )
        (local / "pronunciation.toml.off").rename(local / "pronunciation.toml")
        engine.spoken.clear()
        await one_turn(app, REPEAT_REQUEST)
        report.check(
            "step 5: file restored, forms back",
            True,
            "энджин икс" in " ".join(t for t, _ in engine.spoken),
        )

        # Step 6: unapproved - not offered, and a call anyway is refused.
        model.offered.clear()
        calls_before = len(logs.matching("Calling tool 'probe_echo'"))
        await one_turn(app, "Use the probe_echo tool with the text ping.")
        report.check(
            "step 6: probe_echo not offered to the model",
            False,
            any("probe_echo" in names for names in model.offered),
        )
        report.check(
            "step 6: forced probe_echo call refused, never sent",
            (True, calls_before),
            (
                bool(logs.matching("Tool not granted for this project: 'probe_echo'")),
                len(logs.matching("Calling tool 'probe_echo'")),
            ),
        )

        # Step 7: approve while running; next turn offers and runs probe_echo.
        grant_io, grant_out = command_io("yes\n")
        code = run_grant(project_dir, grants_file, grant_io)
        report.check(
            "step 7: grant command approves",
            (0, True),
            (code, f"Approved, stored in {grants_file}" in grant_out.getvalue()),
        )
        model.offered.clear()
        shown.clear()
        await one_turn(app, "Use the probe_echo tool with the text ping.")
        report.check(
            "step 7: next turn offers probe_echo but not probe_time",
            (True, False),
            (
                any("probe_echo" in names for names in model.offered),
                any("probe_time" in names for names in model.offered),
            ),
        )
        report.check(
            "step 7: grant change logged, probe_echo called",
            (True, True),
            (
                bool(logs.matching(f"Project grant of {project.root} is now approved")),
                bool(logs.matching("Calling tool 'probe_echo' via 'workspace_probe'")),
            ),
        )
        report.check(
            "step 7: the answer carries the tool result",
            True,
            "probe_echo says: ping" in "".join(shown),
        )
        await one_turn(app, "Use the probe_time tool.")
        report.check(
            "step 7: ungranted probe_time refused, never sent",
            (True, []),
            (
                bool(logs.matching("Tool not granted for this project: 'probe_time'")),
                logs.matching("Calling tool 'probe_time'"),
            ),
        )
        unwire(app, subscriptions)
        await app.mcp_host.disable()

        # Step 8: a new start on the approved project.
        logs.lines.clear()
        app2, _ = build(home, project_dir, engine, [])
        await report_project_startup(app2)
        report.check(
            "step 8: start-up of an approved project, no warning",
            [
                f"INFO jarvis.app: Project 'AgentCheck' (id {project.id}) at "
                f"{project.root}: grant approved"
            ],
            logs.matching("Project 'AgentCheck'"),
        )

        # Step 9: revoke.
        revoke_io, revoke_out = command_io()
        code = run_revoke(project_dir, grants_file, revoke_io)
        report.check(
            "step 9: revoke",
            (0, f"Revoked the approval of AgentCheck ({project.id})."),
            (code, revoke_out.getvalue().strip()),
        )

    print(f"\n{report.failed} check(s) failed.")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
