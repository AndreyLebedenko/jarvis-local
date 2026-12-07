"""Whether a run may offer and call a registered tool, beyond the global
enable switch."""

from typing import Protocol

from jarvis.tools.registry import RegisteredTool


class ToolAccess(Protocol):
    async def begin_turn(self) -> None:
        """Called at the start of every tool-bearing turn, before the tools
        are listed, so what the turn offers and admits is read once."""

    def permits(self, tool: RegisteredTool) -> bool: ...
