"""Turn-scoped taint: has this turn fed untrusted text to the model?

The tool loop creates one TurnTaint per turn and hands it to every dispatch
of that turn. Text Jarvis did not write (an MCP tool result, later project
file content) can carry instructions, so once such text has gone back to the
model, the rest of the turn may not run a tool declared
`gated_when_tainted`. The next turn gets a fresh object; nothing here is
module or process state.
"""

from jarvis.tools.registry import RegisteredTool


class TurnTaint:
    def __init__(self) -> None:
        self._source: str | None = None

    @property
    def source(self) -> str | None:
        """The first tool whose call tainted the turn, None while clean."""
        return self._source

    def note_call(self, tool: RegisteredTool) -> None:
        if tool.taints_turn and self._source is None:
            self._source = tool.name

    def blocked_by(self, tool: RegisteredTool) -> str | None:
        """The tainting tool when this turn may not run `tool`, else None."""
        return self._source if tool.gated_when_tainted else None
