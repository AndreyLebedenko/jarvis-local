"""A local stdio MCP server with two harmless tools, for the human-run check of
project tool grants (manual/installer-13-standalone-workspace-handoff.md).

It touches no network, no file and no setting: probe_echo returns its argument,
probe_time returns a fixed text. Jarvis starts it as a subprocess when a
[mcp.servers.*] entry names it.
"""

from mcp.server.fastmcp import FastMCP

server = FastMCP("installer-13-probe")


@server.tool()
def probe_echo(text: str) -> str:
    """Returns the given text unchanged."""
    return f"probe_echo says: {text}"


@server.tool()
def probe_time() -> str:
    """Returns a fixed sentence; it never reads the clock."""
    return "probe_time says: it is always probe o'clock"


if __name__ == "__main__":
    server.run()
