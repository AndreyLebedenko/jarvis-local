"""The journal marker of a tool call the untrusted-text gate refused.

One system event per refusal, naming the blocked tool and the tool whose
result tainted the turn. It never carries the call's arguments.
"""

GATE_SOURCE = "gate"
BLOCKED_TOOL_METADATA_KEY = "blocked_tool"
TAINTING_TOOL_METADATA_KEY = "tainting_tool"


def gate_refusal_text(blocked_tool: str, tainting_tool: str) -> str:
    return (
        f"Tool call {blocked_tool!r} was blocked: this turn already read "
        f"untrusted text from {tainting_tool!r}."
    )
