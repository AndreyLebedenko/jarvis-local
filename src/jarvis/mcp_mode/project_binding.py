"""Which project an MCP `speak` call works in, resolved for that one call.

The caller's project is read from its MCP roots (the first `file://` root is
its working directory). A client that sends no usable roots may pass the
`project` argument instead. The result is a value for this request; nothing
here, or anywhere in the process, remembers it. Every failure gives "no
project": a call is never refused because of its project.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse
from urllib.request import url2pathname

from mcp import types

from jarvis.project import ProjectContext, ProjectError, find_project, load_project

logger = logging.getLogger(__name__)

ROOTS_TIMEOUT_SECONDS = 2.0
_LOCAL_HOSTS = ("", "localhost")


class RootsSession(Protocol):
    """The part of the SDK's server session the binding uses."""

    @property
    def client_params(self) -> types.InitializeRequestParams | None: ...

    async def list_roots(self) -> types.ListRootsResult: ...


@dataclass(frozen=True)
class ProjectBinding:
    """`argument_ignored` is True when a `project` argument was given but the
    caller's roots decided the project."""

    project: ProjectContext | None = None
    argument_ignored: bool = False


async def resolve_project(
    session: RootsSession,
    project_argument: str | None,
    *,
    roots_timeout: float = ROOTS_TIMEOUT_SECONDS,
) -> ProjectBinding:
    """Roots are asked on every call and never cached: the caller may have
    changed directory since the last one."""
    argument = project_argument if _has_text(project_argument) else None
    roots_directory = await _first_file_root(session, roots_timeout)
    if roots_directory is not None:
        project = await asyncio.to_thread(_project_around, roots_directory)
        return ProjectBinding(project, argument_ignored=argument is not None)
    if argument is None:
        return ProjectBinding()
    return ProjectBinding(await asyncio.to_thread(_project_around, Path(argument)))


def _has_text(value: str | None) -> bool:
    return value is not None and bool(value.strip())


async def _first_file_root(session: RootsSession, timeout: float) -> Path | None:
    try:
        if not _declares_roots(session):
            logger.debug("MCP client declares no roots capability")
            return None
        result = await asyncio.wait_for(session.list_roots(), timeout)
    except Exception as error:
        logger.debug("MCP roots/list gave no roots: %r", error)
        return None
    for root in result.roots:
        directory = _local_path_of(str(root.uri))
        if directory is not None:
            return directory
    logger.debug("MCP client sent no usable file:// root")
    return None


def _declares_roots(session: RootsSession) -> bool:
    params = session.client_params
    return params is not None and params.capabilities.roots is not None


def _local_path_of(uri: str) -> Path | None:
    parsed = urlparse(uri)
    if parsed.scheme != "file" or parsed.netloc.lower() not in _LOCAL_HOSTS:
        return None
    try:
        return Path(url2pathname(parsed.path))
    except OSError:
        return None


def _project_around(directory: Path) -> ProjectContext | None:
    """Disk work: runs in a thread."""
    try:
        if not (directory.is_absolute() and directory.is_dir()):
            logger.debug(
                "No project: %s is not an existing absolute directory", directory
            )
            return None
        root = find_project(directory)
        if root is None:
            logger.debug("No project at or above %s", directory)
            return None
        return ProjectContext.from_manifest(load_project(root))
    except ProjectError as error:
        logger.warning("Ignoring an invalid project: %s", error)
    except (OSError, ValueError) as error:
        logger.debug("No project for %s: %r", directory, error)
    return None
