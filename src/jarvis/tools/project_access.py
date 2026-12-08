"""Tool access inside one project: an MCP tool is usable only if it is
globally enabled AND granted to the project. This class decides the second
half; the enable switch stays with the registry.

Builtin tools (camera, memory, history, thinking) are not filtered: the grant
limits the tools a project's own request can name, which are the MCP tools.
The exception is a builtin that declares `requires_approved_project` (the
project file tools): it is permitted only while the grant is APPROVED, and its
access to files is then the grant's `[scope].read`, not `[scope].tools`.
A grant matches the name the model sees, `RegisteredTool.name` (the adapter's
public name), not the upstream server's name.
"""

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path

from jarvis.project import ProjectContext, may_use_tool
from jarvis.project.grant_reading import GrantReading, read_project_grant
from jarvis.project.grants import EffectiveGrant, GrantState
from jarvis.tools.registry import RegisteredTool

logger = logging.getLogger(__name__)

GrantReader = Callable[[ProjectContext, Path], GrantReading]


class ProjectToolAccess:
    """Holds the project's effective grant as of the last read. Until a read
    succeeds there is none, and no MCP tool is permitted."""

    def __init__(
        self,
        project: ProjectContext,
        grants_file: Path,
        reader: GrantReader = read_project_grant,
    ) -> None:
        self._project = project
        self._grants_file = grants_file
        self._reader = reader
        self._grant: EffectiveGrant | None = None

    @property
    def grant(self) -> EffectiveGrant | None:
        return self._grant

    async def refresh(self) -> GrantReading:
        """Reads the grant now and keeps it. A failure of any kind keeps no
        grant, so it can only take access away."""
        try:
            reading = await asyncio.to_thread(
                self._reader, self._project, self._grants_file
            )
        except Exception as error:
            logger.exception(
                "Project grant of %s could not be read", self._project.root
            )
            reading = GrantReading(problem=f"unexpected failure: {error}")
        self._grant = reading.grant
        return reading

    async def begin_turn(self) -> None:
        before = self._grant
        reading = await self.refresh()
        if reading.grant is None:
            logger.warning(
                "Project grant of %s is unreadable, MCP tools are off for this "
                "turn: %s",
                self._project.root,
                reading.problem,
            )
        elif before is None or before.state is not reading.grant.state:
            logger.info(
                "Project grant of %s is now %s",
                self._project.root,
                reading.grant.state.value,
            )

    def permits(self, tool: RegisteredTool) -> bool:
        if tool.requires_approved_project and not self._is_approved():
            return False
        if tool.provider_kind == "builtin":
            return True
        return self._grant is not None and may_use_tool(self._grant, tool.name)

    def _is_approved(self) -> bool:
        return self._grant is not None and self._grant.state is GrantState.APPROVED
