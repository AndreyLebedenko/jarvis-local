"""The two model tools: what they declare, when they are offered and admitted,
what a call returns, and that they taint the turn."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from _project_files_support import PlainForms, write_text
from _project_support import VALID_ID, make_junction, write_project

from jarvis.core.bus import EventBus
from jarvis.core.config import (
    PROJECT_FILES_TOOL_PROVIDER_NAME,
    DataBoundary,
    GenerationOptions,
    ProjectFilesSettings,
)
from jarvis.dialog.thinking_mode import ReasoningLevel
from jarvis.dialog.tool_presentation import NativeToolPresentation, ToolAwareDialog
from jarvis.project import GrantStore, RequestedScope, new_record, save_grant_store
from jarvis.project.workspace import load_workspace
from jarvis.project_files.reading import ProjectFileReader
from jarvis.project_files.search import ProjectFileSearch
from jarvis.tools.interception import ToolCallFinished, ToolDispatcher
from jarvis.tools.mcp_client import ToolCallResult
from jarvis.tools.project_access import ProjectToolAccess
from jarvis.tools.project_files import (
    READ_PROJECT_FILE_TOOL_NAME,
    SEARCH_PROJECT_FILES_TOOL_NAME,
    ProjectFileToolProvider,
)
from jarvis.tools.registry import RegisteredTool, ToolRegistry
from jarvis.tools.turn_taint import TurnTaint

APPROVED_AT = "2026-12-07T12:00:00+00:00"
READ_SCOPE = ("**",)
BOTH_TOOLS = [READ_PROJECT_FILE_TOOL_NAME, SEARCH_PROJECT_FILES_TOOL_NAME]


class _RecordingClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def call_tool(self, name, arguments):
        self.calls.append(name)
        return ToolCallResult(content="ok")


class _Rig:
    """A real project directory and grant store file, the real access, the
    real provider and the real dispatcher."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "project"
        self.root.mkdir()
        self.scope_text = '\n[scope]\nread = ["**"]\n'
        write_project(self.root, self.scope_text)
        self.grants_file = tmp_path / "grants.json"
        self.context = load_workspace(str(self.root))
        self.access = ProjectToolAccess(self.context, self.grants_file)
        settings = ProjectFilesSettings()
        self.provider = ProjectFileToolProvider(
            search=ProjectFileSearch(settings, PlainForms()),
            reader=ProjectFileReader(settings),
            grant_source=lambda: self.access.grant,
        )
        self.registry = ToolRegistry()
        self.provider.register_tools(self.registry)
        self.other_client = _RecordingClient()
        self.finished: list[ToolCallFinished] = []
        self.bus = EventBus()
        self.bus.subscribe(ToolCallFinished, self._finished)
        self.dispatcher = self.dispatcher_with(self.access)

    def dispatcher_with(self, access) -> ToolDispatcher:
        return ToolDispatcher(
            self.bus,
            self.registry,
            self._client_of,
            lambda provider: True,
            lambda provider: None,
            tool_access=access,
        )

    async def _finished(self, event: ToolCallFinished) -> None:
        self.finished.append(event)

    def _client_of(self, provider: str):
        if provider == PROJECT_FILES_TOOL_PROVIDER_NAME:
            return self.provider
        return self.other_client

    def approve(self) -> None:
        store = GrantStore().with_record(
            new_record(
                VALID_ID,
                self.context.root,
                RequestedScope(read=READ_SCOPE),
                APPROVED_AT,
            )
        )
        save_grant_store(self.grants_file, store)

    def put(self, relative: str, text: str) -> None:
        write_text(self.root, relative, text)

    async def turn(self) -> TurnTaint:
        await self.access.begin_turn()
        return TurnTaint()

    async def call(self, name: str, arguments: dict, taint: TurnTaint | None = None):
        return await self.dispatcher.dispatch(name, arguments, taint)


@pytest.fixture
def rig(tmp_path: Path) -> _Rig:
    return _Rig(tmp_path)


@pytest.fixture
async def approved(rig: _Rig) -> _Rig:
    rig.approve()
    await rig.access.begin_turn()
    return rig


# --- declarations -------------------------------------------------------------


def test_both_tools_are_registered_builtin_local_and_taint_the_turn(rig):
    tools = {tool.name: tool for tool in rig.registry.all()}

    assert sorted(tools) == BOTH_TOOLS
    for tool in tools.values():
        assert tool.provider == PROJECT_FILES_TOOL_PROVIDER_NAME
        assert tool.provider_kind == "builtin"
        assert tool.data_boundary is DataBoundary.LOCAL
        assert tool.taints_turn is True
        assert tool.gated_when_tainted is False
        assert tool.requires_approved_project is True
        assert tool.enabled is True


def test_a_tool_is_not_refused_because_it_taints_the_turn_it_is_in(rig):
    taint = TurnTaint()
    for tool in rig.registry.all():
        taint.note_call(tool)

    assert all(taint.blocked_by(tool) is None for tool in rig.registry.all())


def test_the_search_schema_takes_a_query_and_a_limit_and_the_read_schema_a_path(rig):
    search = rig.registry.get(SEARCH_PROJECT_FILES_TOOL_NAME)
    read = rig.registry.get(READ_PROJECT_FILE_TOOL_NAME)

    assert search.allowed_arguments == ("query", "limit")
    assert search.schema["required"] == ["query"]
    assert read.allowed_arguments == (
        "path",
        "start_line",
        "line_count",
        "expected_revision",
    )
    assert read.schema["required"] == ["path"]


# --- when the tools are offered and admitted ----------------------------------


@pytest.fixture
def unapproved_states(rig: _Rig):
    """One way to leave each non-approved state, applied on demand."""

    def not_approved() -> None:
        pass

    def changed() -> None:
        rig.approve()
        write_project(rig.root, rig.scope_text + 'tools = ["extra"]\n')

    def moved() -> None:
        other = rig.root.parent / "elsewhere"
        other.mkdir()
        store = GrantStore().with_record(
            new_record(VALID_ID, other.resolve(), RequestedScope(read=READ_SCOPE), "x")
        )
        save_grant_store(rig.grants_file, store)

    def unreadable_store() -> None:
        rig.grants_file.write_text("{ not json", encoding="utf-8")

    return {
        "not_approved": not_approved,
        "changed": changed,
        "moved": moved,
        "unreadable_store": unreadable_store,
    }


@pytest.mark.parametrize(
    "state", ["not_approved", "changed", "moved", "unreadable_store"]
)
async def test_neither_tool_is_permitted_unless_the_grant_is_approved(
    rig, unapproved_states, state
):
    unapproved_states[state]()

    await rig.access.begin_turn()

    for tool in rig.registry.all():
        assert not rig.access.permits(tool)


async def test_both_tools_are_permitted_under_an_approved_grant(approved):
    for tool in approved.registry.all():
        assert approved.access.permits(tool)


@pytest.mark.parametrize(
    "state", ["not_approved", "changed", "moved", "unreadable_store"]
)
async def test_a_call_naming_a_tool_is_refused_unsent_unless_approved(
    rig, unapproved_states, state
):
    rig.put("a.txt", "alpha\n")
    unapproved_states[state]()
    taint = await rig.turn()

    result = await rig.call(SEARCH_PROJECT_FILES_TOOL_NAME, {"query": "alpha"}, taint)

    assert not result.ok
    assert result.error == "Tool not granted for this project: 'search_project_files'"
    assert taint.source is None


async def test_a_revoked_grant_takes_effect_on_the_next_turn(approved):
    approved.put("a.txt", "alpha\n")
    taint = await approved.turn()
    assert (await approved.call("search_project_files", {"query": "alpha"}, taint)).ok

    approved.grants_file.unlink()
    taint = await approved.turn()
    refused = await approved.call("search_project_files", {"query": "alpha"}, taint)

    assert not refused.ok
    assert "not granted" in refused.error


async def test_an_approval_given_while_running_takes_effect_on_the_next_turn(rig):
    rig.put("a.txt", "alpha\n")
    before = await rig.turn()
    assert not (await rig.call("read_project_file", {"path": "a.txt"}, before)).ok

    rig.approve()
    after = await rig.turn()

    assert (await rig.call("read_project_file", {"path": "a.txt"}, after)).ok


class _OfferedToolsBackend:
    def __init__(self) -> None:
        self.offered: list[list[str]] = []

    async def chat(self, messages, images_b64=None, reasoning_level=None, *, options):
        return None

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


async def _offered(rig: _Rig) -> list[str]:
    """The tools the model is offered in one turn; none when the turn takes
    the plain dialog path."""
    backend = _OfferedToolsBackend()
    dialog = ToolAwareDialog(
        backend,
        EventBus(),
        rig.registry,
        dispatcher=None,
        presentation=NativeToolPresentation(),
        max_tool_calls_per_turn=3,
        tool_access=rig.access,
    )
    await dialog.chat([{"role": "user", "content": "hi"}], options=GenerationOptions())
    return backend.offered[-1] if backend.offered else []


async def test_the_model_is_offered_both_tools_only_under_an_approved_grant(rig):
    assert await _offered(rig) == []

    rig.approve()

    assert await _offered(rig) == BOTH_TOOLS


async def test_the_control_center_switch_still_turns_a_tool_off(approved):
    approved.registry.set_tool_enabled(SEARCH_PROJECT_FILES_TOOL_NAME, False)

    result = await approved.call(
        SEARCH_PROJECT_FILES_TOOL_NAME, {"query": "alpha"}, await approved.turn()
    )

    assert not result.ok
    assert result.error == "Tool disabled: 'search_project_files'"
    assert await _offered(approved) == [READ_PROJECT_FILE_TOOL_NAME]


# --- the untrusted-text gate ---------------------------------------------------


def _guarded_tools(rig: _Rig) -> None:
    rig.registry.set_provider_tools(
        "builtin",
        [
            RegisteredTool(
                name="remember",
                description="",
                schema={},
                provider="builtin",
                provider_kind="builtin",
                data_boundary=DataBoundary.LOCAL,
                gated_when_tainted=True,
            )
        ],
    )
    rig.registry.set_provider_tools(
        "web",
        [RegisteredTool(name="fetch", description="", schema={}, provider="web")],
    )


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        (SEARCH_PROJECT_FILES_TOOL_NAME, {"query": "alpha"}),
        (READ_PROJECT_FILE_TOOL_NAME, {"path": "a.txt"}),
    ],
)
async def test_after_either_tool_runs_remember_and_non_local_mcp_tools_are_refused(
    approved, tool, arguments
):
    approved.put("a.txt", "alpha\n")
    _guarded_tools(approved)
    taint = await approved.turn()

    dispatcher = approved.dispatcher_with(None)

    first = await dispatcher.dispatch(tool, arguments, taint)
    remember = await dispatcher.dispatch("remember", {"file": "memory"}, taint)
    fetch = await dispatcher.dispatch("fetch", {}, taint)

    assert first.ok
    assert taint.source == tool
    assert not remember.ok
    assert "untrusted text" in remember.error
    assert not fetch.ok
    assert "untrusted text" in fetch.error
    assert approved.other_client.calls == []


async def test_a_call_that_is_refused_before_it_runs_taints_nothing(approved):
    taint = await approved.turn()

    result = await approved.call(
        SEARCH_PROJECT_FILES_TOOL_NAME, {"query": "x", "bogus": 1}, taint
    )

    assert not result.ok
    assert "unsupported argument" in result.error
    assert taint.source is None


# --- search calls -------------------------------------------------------------


def _json(result) -> dict:
    return result.structured_content


async def test_a_search_returns_hits_with_path_lines_label_revision_and_snippet(
    approved,
):
    approved.put("src/a.py", "def alpha():\n    return 'needle here'\n")

    result = await approved.call("search_project_files", {"query": "needle"})

    assert result.ok
    (hit,) = _json(result)["hits"]
    assert (hit["path"], hit["start_line"], hit["end_line"], hit["label"]) == (
        "src/a.py",
        1,
        2,
        "alpha:1",
    )
    assert len(hit["revision"]) == 16
    assert "needle" in hit["snippet"]
    assert result.content == "1 hit(s), best first."


async def test_a_search_without_a_hit_says_so(approved):
    approved.put("a.txt", "alpha\n")

    result = await approved.call("search_project_files", {"query": "zzzz"})

    assert result.ok
    assert result.content == "No hits."
    assert _json(result)["hits"] == []


async def test_a_search_returns_ten_hits_by_default_and_honours_a_smaller_limit(
    approved,
):
    approved.put("a.txt", "".join(f"word {n}\n" for n in range(40)))
    approved.provider._search = ProjectFileSearch(
        ProjectFilesSettings(max_piece_lines=1), PlainForms()
    )

    default = await approved.call("search_project_files", {"query": "word"})
    limited = await approved.call("search_project_files", {"query": "word", "limit": 3})

    assert len(_json(default)["hits"]) == 10
    assert len(_json(limited)["hits"]) == 3


async def test_a_limit_above_the_fixed_maximum_is_lowered_to_it(approved):
    approved.put("a.txt", "".join(f"word {n}\n" for n in range(60)))
    approved.provider._search = ProjectFileSearch(
        ProjectFilesSettings(max_piece_lines=1), PlainForms()
    )

    result = await approved.call(
        "search_project_files", {"query": "word", "limit": 500}
    )

    assert len(_json(result)["hits"]) == 20


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({}, "query must be a string"),
        ({"query": 5}, "query must be a string"),
        ({"query": "x", "limit": 0}, "limit must be a positive integer"),
        ({"query": "x", "limit": "3"}, "limit must be a positive integer"),
        ({"query": "x", "limit": True}, "limit must be a positive integer"),
        (
            {"query": '"*-()'},
            "The query has no words: use letters or digits to search.",
        ),
    ],
)
async def test_a_bad_search_call_gets_a_one_sentence_error(
    approved, arguments, message
):
    result = await approved.provider.call_tool("search_project_files", arguments)

    assert result.is_error
    assert result.content == message


# --- read calls ---------------------------------------------------------------


async def test_a_read_returns_the_lines_and_describes_them_in_structured_content(
    approved,
):
    approved.put("a.txt", "one\ntwo\nthree\n")

    result = await approved.call(
        "read_project_file", {"path": "a.txt", "start_line": 2, "line_count": 1}
    )

    assert result.ok
    assert result.content == "two"
    meta = _json(result)
    assert (meta["path"], meta["start_line"], meta["end_line"]) == ("a.txt", 2, 2)
    assert (meta["total_lines"], meta["next_line"]) == (3, 3)
    assert len(meta["revision"]) == 16


async def test_a_cut_read_ends_with_a_note_naming_the_next_line(approved):
    approved.put("a.txt", "".join(f"line {n}\n" for n in range(1, 4000)))

    result = await approved.call("read_project_file", {"path": "a.txt"})

    assert result.ok
    assert result.content.endswith(
        f"Continue with start_line={_json(result)['next_line']}.]"
    )
    assert len(result.content) < 16200


async def test_the_search_revision_makes_a_later_read_detect_a_change(approved):
    path = approved.root / "a.txt"
    approved.put("a.txt", "needle one\n")
    found = await approved.call("search_project_files", {"query": "needle"})
    revision = _json(found)["hits"][0]["revision"]
    path.write_text("needle two, a different length\n", encoding="utf-8")

    stale = await approved.call(
        "read_project_file", {"path": "a.txt", "expected_revision": revision}
    )

    assert not stale.ok
    assert "search again" in stale.content
    assert stale.structured_content is None


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({}, "path must be a non-empty string"),
        ({"path": "  "}, "path must be a non-empty string"),
        ({"path": "a.txt", "start_line": 0}, "start_line must be a positive integer"),
        ({"path": "a.txt", "line_count": "2"}, "line_count must be a positive integer"),
        (
            {"path": "a.txt", "expected_revision": 5},
            "expected_revision must be a string",
        ),
        ({"path": "nope.txt"}, "'nope.txt' cannot be read: not a regular file."),
    ],
)
async def test_a_bad_read_call_gets_a_one_sentence_error(approved, arguments, message):
    approved.put("a.txt", "x\n")

    result = await approved.provider.call_tool("read_project_file", arguments)

    assert result.is_error
    assert result.content == message


# --- the provider's own guard ---------------------------------------------------


async def test_a_call_that_reaches_the_provider_without_an_approved_grant_is_refused(
    rig,
):
    result = await rig.provider.call_tool("search_project_files", {"query": "x"})

    assert result.is_error
    assert result.content == (
        "Project files are not available: the grant is not approved."
    )


async def test_an_unknown_tool_name_is_an_error(approved):
    result = await approved.provider.call_tool("delete_project_file", {})

    assert result.is_error
    assert "Unknown project file tool" in result.content


async def test_a_search_whose_index_would_leave_the_project_is_a_tool_error(
    approved, tmp_path
):
    outside = tmp_path / "outside"
    outside.mkdir()
    approved.put("a.txt", "alpha\n")
    make_junction(approved.root / ".jarvis.local" / "index", outside)

    result = await approved.provider.call_tool(
        "search_project_files", {"query": "alpha"}
    )

    assert result.is_error
    assert result.content.startswith("The project files could not be searched:")
    assert list(outside.iterdir()) == []
