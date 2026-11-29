import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from _project_support import write_manifest_text
from mcp import types

from jarvis.mcp_mode.project_binding import ProjectBinding, resolve_project
from jarvis.project import ProjectContext, create_project

_FAST = 0.05


class _FakeSession:
    """What the binding needs of the SDK session: the client's declared
    capabilities and `list_roots()`."""

    def __init__(
        self,
        roots: list[object] | None = None,
        *,
        declares_roots: bool = True,
        failure: Exception | None = None,
        delay: float = 0,
        no_initialize_params: bool = False,
    ) -> None:
        self._roots = roots or []
        self._failure = failure
        self._delay = delay
        self._declares_roots = declares_roots
        self._no_initialize_params = no_initialize_params
        self.list_roots_calls = 0

    @property
    def client_params(self) -> types.InitializeRequestParams | None:
        if self._no_initialize_params:
            return None
        return types.InitializeRequestParams(
            protocolVersion="2025-06-18",
            capabilities=types.ClientCapabilities(
                roots=types.RootsCapability() if self._declares_roots else None
            ),
            clientInfo=types.Implementation(name="fake-client", version="1"),
        )

    async def list_roots(self) -> types.ListRootsResult:
        self.list_roots_calls += 1
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._failure is not None:
            raise self._failure
        return SimpleNamespace(roots=self._roots)  # type: ignore[return-value]


def _root(directory: Path) -> object:
    return SimpleNamespace(uri=directory.as_uri())


def _project_in(tmp_path: Path, name: str = "work") -> ProjectContext:
    directory = tmp_path / name
    directory.mkdir()
    return ProjectContext.from_manifest(create_project(directory))


def _plain_directory(tmp_path: Path, name: str = "plain") -> Path:
    directory = tmp_path / name
    directory.mkdir()
    return directory


async def _resolve(
    session: _FakeSession, project_argument: str | None = None
) -> ProjectBinding:
    return await resolve_project(session, project_argument, roots_timeout=_FAST)


# --- roots ------------------------------------------------------------------


async def test_a_root_at_a_project_root_binds_that_project(tmp_path):
    project = _project_in(tmp_path)

    binding = await _resolve(_FakeSession([_root(project.root)]))

    assert binding == ProjectBinding(project)
    assert binding.project is not None
    assert binding.project.root == project.root


async def test_a_root_inside_a_project_folder_binds_the_enclosing_project(tmp_path):
    project = _project_in(tmp_path)
    nested = project.root / "src" / "pkg"
    nested.mkdir(parents=True)

    binding = await _resolve(_FakeSession([_root(nested)]))

    assert binding.project == project


async def test_a_root_whose_path_has_an_escaped_space_still_binds(tmp_path):
    project = _project_in(tmp_path, "my project")

    binding = await _resolve(_FakeSession([_root(project.root)]))

    assert binding.project == project


async def test_a_root_outside_any_project_binds_nothing(tmp_path):
    binding = await _resolve(_FakeSession([_root(_plain_directory(tmp_path))]))

    assert binding == ProjectBinding()


async def test_a_client_that_declares_no_roots_is_not_asked(tmp_path):
    project = _project_in(tmp_path)
    session = _FakeSession([_root(project.root)], declares_roots=False)

    binding = await _resolve(session)

    assert binding == ProjectBinding()
    assert session.list_roots_calls == 0


async def test_a_session_whose_client_params_raise_binds_nothing(tmp_path):
    project = _project_in(tmp_path)

    class _BrokenSession(_FakeSession):
        @property
        def client_params(self):
            raise RuntimeError("sdk internals changed")

    binding = await _resolve(_BrokenSession([_root(project.root)]), str(project.root))

    assert binding == ProjectBinding(project)


async def test_a_session_without_initialize_params_is_not_asked(tmp_path):
    session = _FakeSession(no_initialize_params=True)

    binding = await _resolve(session)

    assert binding == ProjectBinding()
    assert session.list_roots_calls == 0


async def test_a_failing_roots_request_binds_nothing():
    session = _FakeSession(failure=RuntimeError("client went away"))

    assert await _resolve(session) == ProjectBinding()


async def test_a_slow_roots_request_binds_nothing_after_the_timeout(tmp_path):
    project = _project_in(tmp_path)
    session = _FakeSession([_root(project.root)], delay=5)

    binding = await asyncio.wait_for(_resolve(session), 2)

    assert binding == ProjectBinding()


async def test_a_client_with_no_roots_at_all_binds_nothing():
    assert await _resolve(_FakeSession([])) == ProjectBinding()


async def test_a_root_that_is_not_a_file_uri_is_skipped_for_the_next_one(tmp_path):
    project = _project_in(tmp_path)
    roots = [SimpleNamespace(uri="https://example.com/work"), _root(project.root)]

    binding = await _resolve(_FakeSession(roots))

    assert binding.project == project


async def test_only_non_file_roots_bind_nothing():
    roots = [SimpleNamespace(uri="https://example.com/work")]

    assert await _resolve(_FakeSession(roots)) == ProjectBinding()


async def test_a_file_uri_naming_another_machine_is_not_a_usable_root():
    roots = [SimpleNamespace(uri="file://fileserver/share/work")]

    assert await _resolve(_FakeSession(roots)) == ProjectBinding()


async def test_a_root_uri_that_is_not_a_valid_path_is_skipped_for_the_next_one(
    tmp_path,
):
    project = _project_in(tmp_path)
    roots = [SimpleNamespace(uri="file:///:/work"), _root(project.root)]

    binding = await _resolve(_FakeSession(roots))

    assert binding.project == project


async def test_with_several_roots_the_first_file_root_decides(tmp_path):
    first = _project_in(tmp_path, "first")
    second = _project_in(tmp_path, "second")

    binding = await _resolve(_FakeSession([_root(first.root), _root(second.root)]))

    assert binding.project == first


async def test_the_first_file_root_decides_even_when_it_is_outside_any_project(
    tmp_path,
):
    project = _project_in(tmp_path)
    plain = _plain_directory(tmp_path)

    binding = await _resolve(_FakeSession([_root(plain), _root(project.root)]))

    assert binding == ProjectBinding()


async def test_a_root_that_does_not_exist_binds_nothing_even_below_a_project(
    tmp_path,
):
    project = _project_in(tmp_path)

    binding = await _resolve(_FakeSession([_root(project.root / "gone")]))

    assert binding == ProjectBinding()


async def test_an_invalid_manifest_binds_nothing_and_warns_naming_the_file(
    tmp_path, caplog
):
    directory = _plain_directory(tmp_path, "broken")
    manifest_path = write_manifest_text(directory, "[project]\nid = 'nope'\n")

    with caplog.at_level(logging.DEBUG, logger="jarvis.mcp_mode.project_binding"):
        binding = await _resolve(_FakeSession([_root(directory)]))

    assert binding == ProjectBinding()
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert str(manifest_path) in warnings[0].getMessage()


async def test_the_ordinary_failures_log_nothing_above_debug(tmp_path, caplog):
    sessions = [
        _FakeSession(declares_roots=False),
        _FakeSession(failure=RuntimeError("gone")),
        _FakeSession([_root(_plain_directory(tmp_path))]),
        _FakeSession([SimpleNamespace(uri="https://example.com/x")]),
    ]

    with caplog.at_level(logging.DEBUG, logger="jarvis.mcp_mode.project_binding"):
        for session in sessions:
            await _resolve(session)

    assert [r for r in caplog.records if r.levelno > logging.DEBUG] == []


async def test_roots_are_asked_on_every_call_and_never_cached(tmp_path):
    first = _project_in(tmp_path, "first")
    second = _project_in(tmp_path, "second")
    roots: list[object] = [_root(first.root)]
    session = _FakeSession(roots)

    bound_first = await _resolve(session)
    roots[:] = [_root(second.root)]
    bound_second = await _resolve(session)

    assert (bound_first.project, bound_second.project) == (first, second)
    assert session.list_roots_calls == 2


# --- the project argument -----------------------------------------------------


async def test_without_roots_the_argument_names_the_project(tmp_path):
    project = _project_in(tmp_path)

    binding = await _resolve(_FakeSession(declares_roots=False), str(project.root))

    assert binding == ProjectBinding(project, argument_ignored=False)


async def test_an_argument_inside_a_project_binds_the_enclosing_project(tmp_path):
    project = _project_in(tmp_path)
    nested = project.root / "docs"
    nested.mkdir()

    binding = await _resolve(_FakeSession(declares_roots=False), str(nested))

    assert binding.project == project


@pytest.mark.parametrize(
    "session",
    [
        _FakeSession(failure=RuntimeError("gone")),
        _FakeSession(delay=5),
        _FakeSession([SimpleNamespace(uri="https://example.com/x")]),
        _FakeSession([]),
    ],
    ids=["roots failed", "roots slow", "no file root", "no roots"],
)
async def test_the_argument_is_used_when_the_roots_request_gives_nothing(
    tmp_path, session
):
    project = _project_in(tmp_path)

    binding = await _resolve(session, str(project.root))

    assert binding == ProjectBinding(project, argument_ignored=False)


async def test_usable_roots_win_and_the_argument_is_reported_ignored(tmp_path):
    from_roots = _project_in(tmp_path, "from-roots")
    from_argument = _project_in(tmp_path, "from-argument")

    binding = await _resolve(
        _FakeSession([_root(from_roots.root)]), str(from_argument.root)
    )

    assert binding == ProjectBinding(from_roots, argument_ignored=True)


async def test_the_argument_is_ignored_even_when_the_root_is_outside_any_project(
    tmp_path,
):
    project = _project_in(tmp_path)
    plain = _plain_directory(tmp_path)

    binding = await _resolve(_FakeSession([_root(plain)]), str(project.root))

    assert binding == ProjectBinding(None, argument_ignored=True)


@pytest.mark.parametrize("argument", ["", "   "])
async def test_a_blank_argument_counts_as_absent(tmp_path, argument):
    project = _project_in(tmp_path)

    binding = await _resolve(_FakeSession([_root(project.root)]), argument)

    assert binding == ProjectBinding(project, argument_ignored=False)


async def test_a_relative_argument_binds_nothing(tmp_path, monkeypatch):
    project = _project_in(tmp_path)
    monkeypatch.chdir(project.root.parent)

    binding = await _resolve(_FakeSession(declares_roots=False), project.root.name)

    assert binding == ProjectBinding()


async def test_a_non_existent_argument_binds_nothing_even_below_a_project(tmp_path):
    project = _project_in(tmp_path)

    binding = await _resolve(
        _FakeSession(declares_roots=False), str(project.root / "gone")
    )

    assert binding == ProjectBinding()


async def test_a_file_path_argument_binds_nothing(tmp_path):
    project = _project_in(tmp_path)
    file = project.root / "notes.txt"
    file.write_text("x", encoding="utf-8")

    binding = await _resolve(_FakeSession(declares_roots=False), str(file))

    assert binding == ProjectBinding()


async def test_an_argument_outside_any_project_binds_nothing(tmp_path):
    plain = _plain_directory(tmp_path)

    binding = await _resolve(_FakeSession(declares_roots=False), str(plain))

    assert binding == ProjectBinding()


async def test_an_argument_with_a_nul_character_binds_nothing():
    binding = await _resolve(_FakeSession(declares_roots=False), "C:\\work\0x")

    assert binding == ProjectBinding()


async def test_an_invalid_manifest_named_by_the_argument_warns_and_binds_nothing(
    tmp_path, caplog
):
    directory = _plain_directory(tmp_path, "broken")
    manifest_path = write_manifest_text(directory, "not toml [")

    with caplog.at_level(logging.WARNING, logger="jarvis.mcp_mode.project_binding"):
        binding = await _resolve(_FakeSession(declares_roots=False), str(directory))

    assert binding == ProjectBinding()
    assert str(manifest_path) in caplog.text


# --- per-request context, no process state ----------------------------------


async def test_concurrent_calls_each_get_their_own_project(tmp_path):
    first = _project_in(tmp_path, "first")
    second = _project_in(tmp_path, "second")

    bound = await asyncio.gather(
        _resolve(_FakeSession([_root(first.root)], delay=0.02)),
        _resolve(_FakeSession([_root(second.root)])),
        _resolve(_FakeSession(declares_roots=False)),
    )

    assert [binding.project for binding in bound] == [first, second, None]


async def test_a_call_without_a_project_after_one_with_a_project_binds_nothing(
    tmp_path,
):
    project = _project_in(tmp_path)
    await _resolve(_FakeSession([_root(project.root)]))

    binding = await _resolve(_FakeSession(declares_roots=False))

    assert binding == ProjectBinding()


async def test_no_module_of_the_mcp_mode_keeps_the_resolved_project(tmp_path):
    import jarvis.mcp_mode.project_binding as binding_module
    import jarvis.mcp_mode.server as server_module
    import jarvis.mcp_mode.speak as speak_module

    project = _project_in(tmp_path)
    await _resolve(_FakeSession([_root(project.root)]))

    for module in (binding_module, server_module, speak_module):
        assert not any(
            isinstance(value, ProjectContext | ProjectBinding)
            for value in vars(module).values()
        )
