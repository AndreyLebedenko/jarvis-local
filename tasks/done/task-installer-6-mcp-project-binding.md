# Task: Installer 6 - MCP project binding

**Status:** Completed. Implemented and reviewed 2026-11-29 (independent
review: no blockers; follow-up fixes: the roots capability read is inside the
protected region, a failed label write drops the session it opened). Human
handoff `manual/installer-6-mcp-project-binding-handoff.md` passed (owner,
2026-11-29).
**Story:** `story-installer-and-workspaces.md`, task 6 (decisions 2, 3, 11;
open questions 4, 7, 8).
**Predecessors:** `tasks/done/task-installer-3-project-manifest.md`
(`find_project`, `load_project`), `tasks/done/task-installer-5-session-project-label.md`
(session label, `JournalRecorder.label_session`, scoped search).
**Kind:** MCP seam, per-request project context, journal session routing in
MCP mode. Pure logic plus one short human handoff with a real Claude Code
client.

## Summary

When an MCP client calls `speak`, Jarvis finds out which project the caller is
working in and journals the canvas into a session labelled with that project.
The project travels with the request as a value; nothing in the process holds
a "current project".

## Why this exists

Task 5 made the label and the project-first search, but nothing sets the label
in production. Decision 11 makes the MCP voice guide the first consumer and
requires the project to be a per-request context, because one MCP-mode process
serves callers in several projects at once. Task 10 (project voice) will read
the same context to pick a pronunciation dictionary.

## Current state (verified 2026-11-29 on `main`, commit `536a715`)

- **Claude Code exposes MCP roots.** Probe run 2026-11-29: Claude Code 2.1.321
  as an HTTP MCP client declares `capabilities.roots = {listChanged: true}` and
  answers `roots/list` during a tool call with one root, the `file:///` URI of
  its working directory. It works with `json_response=True`, the setting
  `build_speak_mcp` uses (`mcp_mode/server.py`), and without it. The SDK call
  is `await ctx.session.list_roots()` (`mcp` 1.30.0). Other clients (for
  example opencode) were not probed; a client may declare no roots capability.
- `speak` takes `canvas`, `spoken_text`, `guidance` and builds a
  `VoiceGuideRequest` through `request_or_error` (`mcp_mode/speak.py`); the
  caller identity is `ExternalCanvasCaller(name, version, transport_session_id)`
  (`_caller_of` in `mcp_mode/server.py`).
- The voice guide journals each canvas after its speech, in FIFO order, with
  `JournalRecorder.record_external_canvas` (`dialog/voice_guide.py`,
  `journal/recorder.py`). The recorder has one current session per process:
  `_session()` opens it on the first event and keeps it until `end_session()`,
  a fork, or a blank context. So today every canvas of an MCP-mode run lands
  in one session, whichever caller and directory it came from.
- MCP mode has no user turns: no microphone loop, no typed input, and new
  context and fork are refused (`RunModePolicy`, `PROJECT.md` "Architecture
  v2.0"). The only writer of journal events in MCP mode is the voice guide.
- The current session cannot be deleted from the Journal (UI string
  `journal_delete_active`; deletion refuses the active session).
- `find_project(start)` walks up from `start` to the filesystem root and
  returns the first directory holding `.jarvis.local/`, without validating it;
  `load_project(root)` validates and raises `ProjectError`
  (`src/jarvis/project/`). Creation refuses targets inside or equal to the app
  home; lookup has no app-home boundary (story open question 7).

## Design

- **Project context.** A small immutable value, `ProjectContext(id, name,
  root)`, built from a loaded `ProjectManifest`. It is passed with the request,
  never stored on the process. `None` means "no project".
- **Resolving it at the MCP seam.** In the `speak` handler, after the
  argument checks pass: if the client declared the roots capability, ask
  `list_roots()` with a short timeout; take the first `file://` root, convert
  it to a local path, `find_project` from it, `load_project` the result. Disk
  work runs in a thread. Every failure (no capability, timeout, error, no
  `file://` root, no project found, invalid manifest) gives `None`; an invalid
  manifest is logged as a warning naming the file, the rest at debug level.
  The call is never refused because of the project. Roots are asked on every
  call, not cached: the caller may change directory, and one local round trip
  is cheap next to speech.
- **Fallback `project` argument (decision 2).** `speak` gets an optional
  `project`: an absolute path to a directory inside the caller's project. It
  is used only when roots are unavailable (no roots capability, a failed or
  slow `roots/list`, no `file://` root); the same `find_project` /
  `load_project` steps then run from that path. When roots are available the
  argument is ignored, even if the root is outside any project, and the result
  says `project_arg_ignored` (the same pattern as `guidance_ignored`). A
  relative, non-existent, or project-less path gives `None`, not an error.
  Over its character limit (new key `[mcp_mode].max_project_chars`, default
  1024, beside the other `max_*_chars` keys) the call is refused with the code
  `project_too_long`, like the other arguments. The tool description says that
  clients which send roots need not pass it.
- **Carrying it.** `VoiceGuideRequest` gets `project: ProjectContext | None`;
  the voice guide passes it to `record_external_canvas`.
- **Session routing in MCP mode (decision 1).** The
  recorder starts a new session whenever a canvas's project differs from the
  current session's project (unlabelled counts as its own value). A new
  session for project P is labelled before its first event, as forks are.
  Consecutive canvases from one project share a session; interleaved callers
  in two projects produce alternating sessions. The single current session,
  the deletion guard, and the Journal "active session" stay as they are.
- **Result payload.** The `speak` result adds `project`: `{"id", "name"}` or
  `null`, so the caller and the logs show which project was applied. The tool
  description says one sentence about it.

## Boundary

- No standalone `--workspace` (decision 3: its own card, scheduled with the
  standalone tasks).
- No grants, notes, index, voice dictionary, or Status Console surface
  (tasks 4, 7-11). The context carries `root` for task 10 but nothing reads
  project files here.
- No change to the label rules of task 5: set once, forks inherit, blank
  sessions do not.
- No relabelling of existing sessions and no migration.
- Outside MCP mode the recorder behaves exactly as today: the routing rule
  applies only to external canvases.

## Decisions (owner, 2026-11-29)

1. **Session routing in MCP mode:** a new session whenever the canvas's
   project differs from the current session's. Rejected: several live
   sessions at once (touches the deletion guard and the Journal active
   session), one session per transport session (ids change on reconnect and
   restart).
2. **Clients without roots:** an optional `project` argument on `speak`,
   used only when roots are unavailable; roots win when present.
3. **Standalone `--workspace`:** its own card later, with the standalone
   tasks; it builds on the same project context.
4. **Lookup above the app home (story open question 7):** no boundary;
   `find_project` stays as it is.

Resolved by the design and recorded in the story: open question 4 (a caller
outside any project gives an unlabelled session, the call is not refused) and
open question 8 (the binding labels only a brand-new session before its first
event, and the current session cannot be deleted, so no production path labels
a deleted session).

## Acceptance criteria

- [x] A `speak` call from a client whose first root is inside project P is
      journaled in a session labelled P.
- [x] A call with no roots capability, a failed or slow `roots/list`, a
      non-`file` root, a root outside any project, or an invalid manifest is
      accepted and journaled unlabelled; the invalid manifest is logged as a
      warning naming the file.
- [x] Without usable roots, a `project` argument inside project P labels the
      session P; with usable roots the argument is ignored and the result says
      `project_arg_ignored`; a relative or project-less path is accepted
      unlabelled; an over-limit value is refused with `project_too_long`.
- [x] Consecutive canvases from one project share one session; a canvas from
      another project (or none) starts a new session; the label is on disk
      and in the projection before that session's first event.
- [x] The `speak` result reports the applied project or `null`.
- [x] No module-level or process-level "current project" state exists; the
      context reaches the recorder only through the request.
- [x] Standalone and personal-proxy recording are unchanged (existing tests
      green).
- [x] `PROJECT.md` records the binding, the routing rule, and the probe fact
      about Claude Code roots.
- [x] Human handoff: Jarvis in `--mcp-mode`, Claude Code started in a project
      directory and in a plain directory; the journal root holds two new
      session directories, and only one `session.json` carries the project's
      `project` id (the Journal UI does not show labels yet). Self-sufficient
      per CLAUDE.md testing rule 4.
