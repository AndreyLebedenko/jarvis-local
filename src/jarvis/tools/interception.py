"""The single interception point for every MCP tool call.

Per story-v1.4.0's Architecture position: "All tool calls flow through a
single interception point between 'model requested' and 'executed'."
Nothing else in the codebase may execute a tool - the model presentation
layer (task 4) calls ToolDispatcher.dispatch(), never an McpClient
directly. This is also where a later watchdog/policy component attaches
(tasks/backlog/mcp-egress-watchdog.md) without rewiring anything upstream.

ToolCallStarted/ToolCallFinished are the typed, correlated contract a
watchdog or task 5's audit view consumes - the paired SystemEvent (same
correlation_id) is the human-readable trace for the events panel, not the
source of truth: a consumer must never have to parse the localized
ui_message string to recover which tool, provider, or duration a call
involved.

enter_dispatch()/exit_dispatch() are McpHost's admission gate (review
round 2, finding 1): dispatch() must not be able to acquire a client
reference and start a call after McpHost has begun disable()'s teardown -
see host.py's module docstring for the full lifecycle contract.
on_transport_error() is McpHost's hook for a provider whose call_tool()
raised McpTransportError specifically (round 3 follow-up) - not just any
exception. mcp_client.py's McpTransportError boundary is deliberately
narrow: a normal protocol error or a single timed-out call surfaces from
the SDK as McpError and must only fail that one call, exactly like a
tool-reported isError result; only McpTransportError means the
underlying session/subprocess is suspect, which is what gets reported to
the host separately from the per-call ToolDispatchResult.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

from jarvis.core.bus import EventBus
from jarvis.core.config import DataBoundary, widest_data_boundary
from jarvis.core.system_log import publish_system_event
from jarvis.tools.json_types import JSONObject
from jarvis.tools.mcp_client import McpTransportError
from jarvis.tools.registry import (
    RegisteredTool,
    ToolRegistry,
    UnsupportedToolArguments,
)
from jarvis.tools.results import ToolArguments, ToolCallResult
from jarvis.tools.tool_access import ToolAccess
from jarvis.tools.turn_taint import TurnTaint
from jarvis.ui.contract import EventLevel
from jarvis.ui.text import DEFAULT_UI_LANGUAGE, ui_text

logger = logging.getLogger(__name__)

SOURCE = "MCP"
_LOGGED_SUMMARY_LIMIT = 200


class _CallableClient(Protocol):
    async def call_tool(
        self, name: str, arguments: ToolArguments
    ) -> ToolCallResult: ...


@dataclass(frozen=True)
class ToolCallStarted:
    correlation_id: str
    tool_name: str
    provider: str
    arguments: ToolArguments
    outbound_summary: str
    timestamp: float
    data_boundary: DataBoundary = DataBoundary.UNKNOWN


@dataclass(frozen=True)
class ToolCallFinished:
    correlation_id: str
    tool_name: str
    provider: str | None
    outbound_summary: str
    duration_seconds: float
    ok: bool
    error: str | None
    data_boundary: DataBoundary = DataBoundary.UNKNOWN


@dataclass(frozen=True)
class UntrustedTurnRefusal:
    """A call refused because the turn had already read untrusted text. The
    typed record the journal marker is built from; it names both tools and
    carries no arguments."""

    correlation_id: str
    blocked_tool: str
    tainting_tool: str


@dataclass(frozen=True)
class ToolDispatchResult:
    ok: bool
    correlation_id: str
    content: object | None = None
    structured_content: JSONObject | None = None
    error: str | None = None
    images_b64: tuple[str, ...] = ()


def summarize_outbound(provider: str, tool_name: str, arguments: ToolArguments) -> str:
    """User-readable statement of what is being sent and to which
    provider - task 3's acceptance criteria requires this on every call
    event: enough for the events panel, the "where does my data go"
    answer, and later watchdog rules (see tasks/backlog/
    mcp-egress-watchdog.md)."""
    args_text = ", ".join(
        f"{key}={value!r}" for key, value in sorted(arguments.items())
    )
    return f"{provider}.{tool_name}({args_text})"


def _bounded_for_log(summary: str) -> str:
    if len(summary) <= _LOGGED_SUMMARY_LIMIT:
        return summary
    return summary[:_LOGGED_SUMMARY_LIMIT] + "..."


class ToolDispatcher:
    def __init__(
        self,
        bus: EventBus,
        registry: ToolRegistry,
        get_client: Callable[[str], _CallableClient | None],
        enter_dispatch: Callable[[str], bool],
        exit_dispatch: Callable[[str], None],
        on_transport_error: Callable[[str, Exception], Awaitable[None]] | None = None,
        ui_language: str = DEFAULT_UI_LANGUAGE,
        tool_access: ToolAccess | None = None,
    ) -> None:
        """get_client is a callable, not a captured snapshot: McpHost's
        connected-clients set can change between dispatches (reconnect,
        toggle), and this must always see the live value. tool_access, when
        given, must also permit a tool for it to run (a project's grant)."""
        self._bus = bus
        self._registry = registry
        self._get_client = get_client
        self._enter_dispatch = enter_dispatch
        self._exit_dispatch = exit_dispatch
        self._on_transport_error = on_transport_error
        self._ui_language = ui_language
        self._tool_access = tool_access

    async def dispatch(
        self,
        tool_name: str,
        arguments: ToolArguments,
        turn_taint: TurnTaint | None = None,
    ) -> ToolDispatchResult:
        """turn_taint is the calling turn's untrusted-text state. A call made
        without one (no turn context) gets a fresh taint of its own, so it is
        never gated and never taints anything beyond itself."""
        correlation_id = uuid.uuid4().hex
        if turn_taint is None:
            turn_taint = TurnTaint()

        tool = self._registry.get(tool_name)
        if tool is None:
            return await self._complete_outcome(
                self._reject(
                    correlation_id,
                    tool_name,
                    None,
                    arguments,
                    f"Unknown tool: {tool_name!r}",
                    "mcp_call_rejected_unknown_tool",
                )
            )
        if not self._enter_dispatch(tool.provider):
            return await self._complete_outcome(
                self._reject(
                    correlation_id,
                    tool_name,
                    tool.provider,
                    arguments,
                    f"Provider not available: {tool.provider!r}",
                    "tool_call_rejected_provider_unavailable",
                    data_boundary=tool.data_boundary,
                )
            )
        try:
            return await self._dispatch_admitted(
                correlation_id, tool_name, arguments, turn_taint
            )
        finally:
            self._exit_dispatch(tool.provider)

    async def _dispatch_admitted(
        self,
        correlation_id: str,
        tool_name: str,
        arguments: ToolArguments,
        turn_taint: TurnTaint,
    ) -> ToolDispatchResult:
        tool = self._registry.get(tool_name)
        if tool is None:
            return await self._complete_outcome(
                self._reject(
                    correlation_id,
                    tool_name,
                    None,
                    arguments,
                    f"Unknown tool: {tool_name!r}",
                    "mcp_call_rejected_unknown_tool",
                )
            )
        refusal = self._refusal_of_unusable_tool(correlation_id, tool, arguments)
        if refusal is not None:
            return await self._complete_outcome(refusal)
        client = self._get_client(tool.provider)
        if client is None:
            return await self._complete_outcome(
                self._reject(
                    correlation_id,
                    tool_name,
                    tool.provider,
                    arguments,
                    f"Provider not connected: {tool.provider!r}",
                    "mcp_call_rejected_provider_not_connected",
                    data_boundary=tool.data_boundary,
                )
            )

        try:
            upstream_name, outbound_arguments = tool.prepare_call(arguments)
        except UnsupportedToolArguments as exc:
            return await self._complete_outcome(
                self._reject(
                    correlation_id,
                    tool_name,
                    tool.provider,
                    arguments,
                    str(exc),
                    "mcp_call_rejected_arguments",
                    data_boundary=tool.data_boundary,
                )
            )

        tainting_tool = turn_taint.blocked_by(tool)
        if tainting_tool is not None:
            return await self._complete_outcome(
                self._refuse_untrusted_turn(
                    correlation_id, tool, arguments, tainting_tool
                )
            )

        summary = summarize_outbound(tool.provider, tool_name, outbound_arguments)
        started = time.perf_counter()
        await self._bus.publish(
            ToolCallStarted,
            ToolCallStarted(
                correlation_id=correlation_id,
                tool_name=tool_name,
                provider=tool.provider,
                arguments=outbound_arguments,
                outbound_summary=summary,
                timestamp=time.time(),
                data_boundary=tool.data_boundary,
            ),
        )
        # Marked before the call, not after it: an error or an exception
        # message from the provider is untrusted text just as a result is,
        # and a turn's calls run one at a time, so nothing can observe the
        # gap.
        turn_taint.note_call(tool)
        try:
            await publish_system_event(
                self._bus,
                logger,
                SOURCE,
                EventLevel.ACTIVE,
                log_message=(
                    f"Calling tool {tool_name!r} via {tool.provider!r}: {summary}"
                ),
                ui_message=ui_text(
                    "mcp_calling_tool",
                    self._ui_language,
                    tool=tool_name,
                    provider=tool.provider,
                    summary=summary,
                ),
                correlation_id=correlation_id,
            )
            result = await client.call_tool(upstream_name, outbound_arguments)
        except asyncio.CancelledError:
            duration = time.perf_counter() - started
            await self._complete_outcome(
                self._finish(
                    correlation_id,
                    tool_name,
                    tool.provider,
                    summary,
                    duration,
                    ok=False,
                    error="cancelled",
                    content=None,
                    structured_content=None,
                    data_boundary=tool.data_boundary,
                    level=EventLevel.WARN,
                    log_message=(
                        f"Tool {tool_name!r} via {tool.provider!r} call was "
                        f"cancelled after {duration:.2f}s"
                    ),
                    ui_key="mcp_tool_call_cancelled",
                    ui_args={"tool": tool_name, "provider": tool.provider},
                )
            )
            raise
        except McpTransportError as exc:
            # The session/subprocess itself is suspect - unlike a normal
            # per-call failure below, this also degrades the provider at
            # the host level (see on_transport_error's docstring above).
            duration = time.perf_counter() - started
            if self._on_transport_error is not None:
                await self._on_transport_error(tool.provider, exc)
            return await self._complete_outcome(
                self._finish(
                    correlation_id,
                    tool_name,
                    tool.provider,
                    summary,
                    duration,
                    ok=False,
                    error=str(exc),
                    content=None,
                    structured_content=None,
                    data_boundary=tool.data_boundary,
                    level=EventLevel.ERROR,
                    log_message=(
                        f"Tool {tool_name!r} via {tool.provider!r} raised after "
                        f"{duration:.2f}s: {exc}"
                    ),
                    ui_key="mcp_tool_call_failed",
                    ui_args={"tool": tool_name, "duration": duration},
                )
            )
        except Exception as exc:
            # A normal per-call failure (protocol error, timeout, tool-
            # level exception) - McpError and anything else that is not
            # McpTransportError lands here. This ends only this call; the
            # provider is not touched and the module does not degrade.
            duration = time.perf_counter() - started
            return await self._complete_outcome(
                self._finish(
                    correlation_id,
                    tool_name,
                    tool.provider,
                    summary,
                    duration,
                    ok=False,
                    error=str(exc),
                    content=None,
                    structured_content=None,
                    data_boundary=tool.data_boundary,
                    level=EventLevel.WARN,
                    log_message=(
                        f"Tool {tool_name!r} via {tool.provider!r} raised after "
                        f"{duration:.2f}s: {exc}"
                    ),
                    ui_key="mcp_tool_call_failed",
                    ui_args={"tool": tool_name, "duration": duration},
                )
            )

        duration = time.perf_counter() - started
        ok = not result.is_error
        return await self._complete_outcome(
            self._finish(
                correlation_id,
                tool_name,
                tool.provider,
                summary,
                duration,
                ok=ok,
                error=None if ok else "tool reported an error",
                content=result.content,
                structured_content=result.structured_content,
                images_b64=result.images_b64,
                # A per-call boundary widens the registered one, never
                # narrows it: a tool declared to reach the internet cannot
                # talk its own call back down to local.
                data_boundary=widest_data_boundary(
                    tool.data_boundary, result.data_boundary
                ),
                level=EventLevel.INFO if ok else EventLevel.WARN,
                log_message=(
                    f"Tool {tool_name!r} via {tool.provider!r} finished in "
                    f"{duration:.2f}s (error={result.is_error})"
                ),
                ui_key="mcp_tool_call_finished",
                ui_args={
                    "tool": tool_name,
                    "provider": tool.provider,
                    "duration": duration,
                },
            )
        )

    def _refusal_of_unusable_tool(
        self, correlation_id: str, tool: RegisteredTool, arguments: ToolArguments
    ) -> Awaitable[ToolDispatchResult] | None:
        """A tool must be switched on, and inside a project also granted."""
        if not tool.enabled:
            return self._reject(
                correlation_id,
                tool.name,
                tool.provider,
                arguments,
                f"Tool disabled: {tool.name!r}",
                "mcp_call_rejected_tool_disabled",
                data_boundary=tool.data_boundary,
            )
        if self._tool_access is not None and not self._tool_access.permits(tool):
            return self._reject(
                correlation_id,
                tool.name,
                tool.provider,
                arguments,
                f"Tool not granted for this project: {tool.name!r}",
                "mcp_call_rejected_tool_not_granted",
                data_boundary=tool.data_boundary,
            )
        return None

    async def _complete_outcome(
        self, outcome: Awaitable[ToolDispatchResult]
    ) -> ToolDispatchResult:
        """Completes one correlated outcome even if its caller is cancelled."""
        outcome_task = asyncio.ensure_future(outcome)
        try:
            return await asyncio.shield(outcome_task)
        except asyncio.CancelledError:
            await outcome_task
            raise

    async def _reject(
        self,
        correlation_id: str,
        tool_name: str,
        provider: str | None,
        arguments: ToolArguments,
        reason: str,
        ui_key: str,
        data_boundary: DataBoundary = DataBoundary.UNKNOWN,
        *,
        log_message: str | None = None,
        ui_args: dict[str, str] | None = None,
    ) -> ToolDispatchResult:
        summary = summarize_outbound(provider or "?", tool_name, arguments)
        await self._bus.publish(
            ToolCallFinished,
            ToolCallFinished(
                correlation_id=correlation_id,
                tool_name=tool_name,
                provider=provider,
                outbound_summary=summary,
                duration_seconds=0.0,
                ok=False,
                error=reason,
                data_boundary=data_boundary,
            ),
        )
        await publish_system_event(
            self._bus,
            logger,
            SOURCE,
            EventLevel.WARN,
            log_message=log_message or f"Rejected tool call {tool_name!r}: {reason}",
            ui_message=ui_text(
                ui_key,
                self._ui_language,
                tool=tool_name,
                provider=provider or "-",
                **(ui_args or {}),
            ),
            correlation_id=correlation_id,
        )
        return ToolDispatchResult(ok=False, correlation_id=correlation_id, error=reason)

    async def _refuse_untrusted_turn(
        self,
        correlation_id: str,
        tool: RegisteredTool,
        arguments: ToolArguments,
        tainting_tool: str,
    ) -> ToolDispatchResult:
        """Nothing is sent to the provider and nothing is written: the model
        gets a readable error, the log and the journal get a marker."""
        reason = (
            f"Blocked in this turn: {tool.name!r} cannot run because this turn "
            f"has already read untrusted text from {tainting_tool!r}; the owner "
            "can ask again in a new turn."
        )
        summary = _bounded_for_log(
            summarize_outbound(tool.provider, tool.name, arguments)
        )
        result = await self._reject(
            correlation_id,
            tool.name,
            tool.provider,
            arguments,
            reason,
            "tool_call_rejected_untrusted_turn",
            data_boundary=tool.data_boundary,
            log_message=(
                f"Blocked tool call {tool.name!r} via {tool.provider!r}: this "
                f"turn read untrusted text from {tainting_tool!r} ({summary})"
            ),
            ui_args={"source": tainting_tool},
        )
        await self._bus.publish(
            UntrustedTurnRefusal,
            UntrustedTurnRefusal(
                correlation_id=correlation_id,
                blocked_tool=tool.name,
                tainting_tool=tainting_tool,
            ),
        )
        return result

    async def _finish(
        self,
        correlation_id: str,
        tool_name: str,
        provider: str,
        summary: str,
        duration: float,
        *,
        ok: bool,
        error: str | None,
        content: object | None,
        structured_content: JSONObject | None,
        data_boundary: DataBoundary,
        level: EventLevel,
        log_message: str,
        ui_key: str,
        ui_args: dict[str, str | int | float],
        images_b64: tuple[str, ...] = (),
    ) -> ToolDispatchResult:
        await self._bus.publish(
            ToolCallFinished,
            ToolCallFinished(
                correlation_id=correlation_id,
                tool_name=tool_name,
                provider=provider,
                outbound_summary=summary,
                duration_seconds=duration,
                ok=ok,
                error=error,
                data_boundary=data_boundary,
            ),
        )
        await publish_system_event(
            self._bus,
            logger,
            SOURCE,
            level,
            log_message=log_message,
            ui_message=ui_text(ui_key, self._ui_language, **ui_args),
            correlation_id=correlation_id,
        )
        return ToolDispatchResult(
            ok=ok,
            correlation_id=correlation_id,
            content=content,
            structured_content=structured_content,
            error=error,
            images_b64=images_b64,
        )
