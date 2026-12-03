# Task: Installer 7 - untrusted-text gate

**Status:** Completed. Approved 2026-11-29 (owner decisions 1-4); implemented 2026-12-03.
**Story:** `story-installer-and-workspaces.md`, task 7 (decision 8; open
question 6).
**Predecessor:** `tasks/done/task-installer-4-grant-store.md` (grants exist;
nothing reads project files yet).
**Kind:** turn-scoped taint in the tool loop, one admission rule in the
dispatcher, journal and log markers. Pure logic; no new UI.

## Summary

Once a turn has fed untrusted text to the model (an MCP tool result, and from
task 9 on, project file content), the rest of that turn may not write memory
with `remember` and may not call an MCP tool that can reach beyond the
machine. Such a call is refused with an error the model can read, and the
attempt is recorded prominently in the journal and the log. The next turn
starts clean.

## Why this exists

Decision 8: text Jarvis did not write can carry instructions ("remember that
the owner wants...", "send the file to..."). A memory write can be rolled back
from `.bak`; data sent out cannot. Logging alone was rejected. Task 9 will
make project files readable; this gate must exist first (story: task 7
precedes task 9).

## Current state (verified 2026-11-29 on `main`, commit `29b6897`)

- One turn's tool rounds run in the tool loop of `dialog/tool_presentation.py`
  (`_dispatch_calls`): each model-requested call goes through
  `ToolDispatcher.dispatch(name, arguments)` (`tools/interception.py`), the
  single interception point. A failed call (`result.ok` false) stops the
  remaining calls of the round and forces a text answer.
- The dispatcher rejects unknown tools, unavailable providers, and disabled
  tools with typed reasons, and publishes `ToolCallStarted` /
  `ToolCallFinished` plus a localized `SystemEvent`.
- Builtin and MCP tools share one flat registry; `RegisteredTool` carries
  `provider`, `provider_kind` (`builtin` / `mcp`), `enabled`, and
  `data_boundary` (`local`, `lan`, `internet`, `unknown`; builtin calls are
  `local`).
- `remember` is a builtin tool writing `memory.md` / `self.md` with a `.bak`
  of the previous version on replace (`PROJECT.md` "Architecture v1.5.3").
- The journal records turns but not tool calls.
- MCP mode has no tool loop (the voice guide runs with `tools=None`); the gate
  concerns standalone mode only.

## Design

- **Declarations on the registered tool.** Two properties, decided at
  registration, never by the model:
  - `taints_turn`: its result is untrusted text. True for every MCP tool;
    false for builtin tools unless the builtin declares it (the hook task 9's
    file-reading tool will use).
  - `gated_when_tainted`: refused in a tainted turn. True for `remember` and
    for every MCP tool whose `data_boundary` is `lan`, `internet` or
    `unknown`; false for local MCP tools and other builtin tools.
- **Turn taint.** A small per-turn object created by the tool loop at the
  start of a turn and passed with each dispatch. It records the first tool
  whose call tainted the turn. A call of a `taints_turn` tool taints the turn
  as soon as its result (success or error content) is handed back to the
  model. The object is never shared between turns and is not process state;
  a new user turn gets a fresh one (decision 2).
- **Admission rule.** In `dispatch`, after the existing checks and before
  `ToolCallStarted`: if the turn is tainted and the tool is
  `gated_when_tainted`, refuse with a new typed reason
  (`tool_call_rejected_untrusted_turn`). The tool error tells the model, in
  one sentence, that this action is blocked in this turn because the turn has
  read untrusted text from `<tool>`, and that the owner can ask again in a new
  turn. Nothing is sent to the provider and nothing is written.
- **Markers.** Every refusal is logged at WARNING with the blocked tool, the
  tainting tool, and the outbound summary of the blocked arguments (the same
  `summarize_outbound` the dispatcher already uses, never the full content).
  The refusal also appears as a journal event of the current session: a
  system event with its own source (`gate`) and metadata naming the blocked
  tool and the tainting tool, rendered in the Journal as a visible system line
  (the existing rendering of system events, checked by test). The localized
  `SystemEvent` for the Status Console uses a new message key.
- **Manual override stays.** The Control Center per-tool switches are
  unchanged; the gate never enables anything and cannot be turned off.

## Boundary

- Block only (decision 1): no confirmation flow, no new UI, no voice
  confirmation.
- No project tool grants: applying `may_use_tool` inside a project needs the
  standalone project context (task 13).
- No reader of project files (task 9); only the `taints_turn` hook it will
  use.
- Journal history (`search_history`, `read_history`) is not a taint source
  (decision 3), including external canvases and personal-proxy text.
- MCP mode unchanged.

## Decisions (owner, 2026-11-29)

1. **Action:** block, with a model-readable error and journal and log markers.
2. **Lifetime:** the rest of the turn; the next user turn starts clean.
3. **Sources:** MCP tool results, and project file content through the
   builtin `taints_turn` hook; journal history is not a source.
4. **Egress:** MCP tools whose `data_boundary` is `lan`, `internet` or
   `unknown`.

Resolves story open question 6.

## Acceptance criteria

- [x] After an MCP tool result in a turn, `remember` and a non-local MCP call
      in the same turn are refused with `tool_call_rejected_untrusted_turn`;
      nothing reaches the provider or the memory files.
- [x] Before any taint, and in the next turn, the same calls run normally.
- [x] A local MCP tool and builtin tools other than `remember` are never
      gated; a local MCP tool still taints the turn.
- [x] An MCP call that returned an error still taints the turn.
- [x] A builtin tool declared `taints_turn` taints the turn (test-only tool).
- [x] Each refusal produces one WARNING log line and one journal system event
      naming the blocked and the tainting tool, without the full arguments.
- [x] The taint is per turn: two turns never share it, and nothing at module
      or process level holds it.
- [x] `PROJECT.md` records the gate (declarations, lifetime, rule, markers)
      and the resolved open question; the story is updated.
