# Task: Installer 13 - standalone project selection (`--workspace`)

**Status:** Completed. Approved (owner decisions 1-4, 2026-12-03);
implemented 2026-12-03; verified 2026-12-07 by the agent run
(`manual/installer_13_agent_run.py`) and the owner's live run
(`manual/installer-13-standalone-workspace-handoff.md`). The live run found
dictionary forms voiced on the wrong route under a single-language
`[tts].language_mode`; fixed before closing. The same gap in the voice guide
is open: `tasks/bug_reports/2026-12-07-voice-guide-pronunciation-routing.md`.
**Story:** `story-installer-and-workspaces.md`, task 13 (key decision
"Explicit selection"; decisions 2, 4, 11).
**Predecessors:** `tasks/done/task-installer-4-grant-store.md` (grants,
`may_use_tool`), `tasks/done/task-installer-5-session-project-label.md`
(labels, project-scoped retrieval), `tasks/done/task-installer-7-untrusted-text-gate.md`
(gate), `tasks/done/task-installer-10-project-pronunciation.md` (dictionary).
**Kind:** CLI flag, one project context for the process, session labelling,
MCP tool grant enforcement, pronunciation in standalone speech. Pure logic
plus one human-run handoff (start-up and speech by ear).

## Summary

`python -m jarvis --workspace <dir>` runs standalone Jarvis inside one
project for the whole process. Every session it starts is labelled with the
project, so retrieval prefers that project's history; MCP tools are offered
inside the project only when globally enabled and granted; the project's
pronunciation dictionary shapes Jarvis's spoken replies. A missing project
fails start-up; a project without an approved grant starts with no project
access and says so.

## Current state (verified 2026-12-03 on `main`, commit `a7a96de`)

- `parse_args` / `main` in `src/jarvis/app.py` know `--status-console`,
  `--no-touchstrip`, `--debug`, `--mcp-mode`, `--personal-proxy`; standalone
  has no project. `app.py` does not import `jarvis.project` outside MCP mode.
- `load_project(root)` (strict, no upward search) and `ProjectContext(id,
  name, root)` exist (`PROJECT.md` "Architecture: project manifest", "MCP
  project binding").
- Labels: `JournalRecorder.label_session(project_id)` labels the current
  session (starting one when none is current); forks inherit; blank sessions
  do not; `SessionProjectScope` limits automatic retrieval and
  `search_history` from the current session's own label ("Architecture:
  session project label"). In production only forks and MCP mode label.
- Grants: `effective_grant(manifest, store)` gives `APPROVED` /
  `NOT_APPROVED` / `CHANGED` / `MOVED`; `may_use_tool(grant, name)`; the rule
  "inside a project a tool is usable only if globally enabled AND granted"
  has no consumer yet ("Architecture: project grants").
- Tools offered to the model: `ToolAwareDialog.chat()` takes every enabled
  registry tool on each call; `ToolDispatcher.dispatch` refuses disabled
  tools.
- Pronunciation: applied only by the MCP voice guide
  (`_with_project_pronunciation`, read per request in a thread, plain speech
  on any failure); standalone speech never sees it.

## Design

- **Flag.** `--workspace <dir>`: the project root, loaded with the strict
  `load_project` (no upward search). A missing directory, a missing
  `.jarvis.local/`, or an invalid manifest fails start-up right after
  argument parsing, before the single-instance guard (as the personal-proxy
  settings check does), with one error line naming the path and the problem
  and a dedicated exit code (like the MCP-mode start-up failures). Combined with `--mcp-mode` it is an
  argument error (MCP mode binds a project per request). Combined with
  `--personal-proxy` it is an argument error in this task (the proxy runtime
  does not route by project).
- **One context, passed, not global.** The loaded `ProjectContext` is
  created once in start-up and handed to the components that need it
  (recorder labelling, tool offering/dispatch, speech), per decision 11: no
  module-level "current project". Without the flag every path behaves
  exactly as today.
- **Session labels.** Every session the standalone process starts is
  labelled with the project before its first event: the first session, new
  sessions after `end_session`, blank sessions (decision 2 for standalone:
  the whole process is the project), and forks (already inherit). Retrieval
  scoping then follows from the existing `SessionProjectScope`; nothing in
  retrieval changes.
- **Grant state.** The effective grant is read from the app-home store at
  start-up and logged; it is re-read at the start of each turn, so a `grant`
  or `revoke` run in another terminal takes effect on the next turn without a
  restart. A store that cannot be read counts as not approved for that turn
  (deny by default) and is logged.
- **MCP tools inside the project (decision 1).** Only MCP tools are filtered:
  inside the project an MCP tool is offered to the model and admitted by the
  dispatcher only if it is globally enabled AND `may_use_tool(grant, name)`.
  Builtin tools stay as globally configured. Both the offered tool list and
  the dispatcher check apply (the model never sees an ungranted tool; a call
  naming one is refused with a typed reason, like a disabled tool). Which
  name the grant matches (registry name or upstream name) is fixed by the
  implementation and recorded in `PROJECT.md`, with a test.
- **Not approved (decision 2).** `NOT_APPROVED`, `CHANGED`, or `MOVED`:
  Jarvis starts, labels sessions, offers no MCP tools inside the project
  (approved scope is empty), and logs one WARNING at start-up naming the
  state, the project root, and the exact command to approve
  (`python -m jarvis.project grant <dir>`).
- **Visible paths.** One start-up INFO line with the project name, id,
  link-followed root, and grant state (key decision "Resolved paths are
  always visible"; the Status Console surface is task 11).
- **Pronunciation (decision 3).** Jarvis's spoken replies pass through the
  project dictionary exactly as the voice guide does: the file is read for
  each reply in a thread, applied to the spoken text only (screen text and
  journal unchanged), plain speech on any failure, the same Silero `+`
  handling. Where it hooks into the standalone speech path (after sentence
  buffering, so a term split across tokens still matches) is fixed by the
  implementation and recorded in `PROJECT.md`. Journal replay stays
  unaffected (task 10 decision).
- **Launch (decision 4).** CLI flag only; the tray launcher and Deployment
  Wizard shortcuts are unchanged.

## Boundary

- No project file reading or index (task 9), no notes (task 8), no voice
  defaults (task 14), no Status Console surface or approval UI (task 11).
- No runtime project switching, no "last used" project, no picker.
- MCP mode and its per-request binding unchanged.
- Untrusted-text gate unchanged.

## Decisions (owner, 2026-12-03)

1. **Tool grants:** filter MCP tools only; builtin tools stay as globally
   configured; project files are limited by the read patterns (task 9).
2. **No approved grant:** start without project access, with a start-up
   warning naming the state and the approve command.
3. **Pronunciation:** applied to standalone spoken replies in this task.
4. **Launch:** CLI flag only.

## Acceptance criteria

- [ ] `--workspace <dir>` with a valid project runs standalone; a missing
      directory, missing `.jarvis.local/`, or invalid manifest fails start-up
      with one line naming the path and the problem and a dedicated exit
      code; with `--mcp-mode` or `--personal-proxy` it is an argument error.
- [ ] Without the flag, behaviour is unchanged (existing tests untouched in
      meaning).
- [ ] Every session the process starts (first, after `end_session`, blank)
      carries the project label before its first event; forks keep
      inheriting.
- [ ] Inside an `APPROVED` project, an enabled MCP tool absent from
      `[scope].tools` is neither offered nor admitted; a granted and enabled
      one works; a granted but disabled one stays off; builtin tools are
      unaffected.
- [ ] `NOT_APPROVED` / `CHANGED` / `MOVED` / unreadable store: no MCP tool is
      offered inside the project; start-up logs one WARNING with the state and
      the approve command; a grant change takes effect on the next turn.
- [ ] Start-up logs the project name, id, resolved root, and grant state.
- [ ] Standalone spoken replies apply the project dictionary (spoken text
      only, per reply, plain on failure); screen text and journal unchanged.
- [ ] No module- or process-level "current project" state.
- [ ] Human-run handoff (self-sufficient per CLAUDE.md testing protocol 4):
      start with `--workspace` on a scratch project, check the start-up lines
      for an unapproved and an approved project, and hear a dictionary term
      spoken in a reply.
- [ ] `PROJECT.md` records the flag, labelling, grant enforcement, and the
      pronunciation hook; the story is updated.
