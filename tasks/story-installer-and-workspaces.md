# Story: Installer and project workspaces

**Status:** Approved (owner, 2026-09-26). Revised 2026-11-29 (owner planning
dialog): a workspace is now a project directory carrying `.jarvis.local/`,
conversation history is no longer split per workspace, and tasks 2 onward are
resequenced. Task 1 (`tasks/done/task-installer-1-bootstrap-installer.md`)
completed 2026-09-27; task 2 (`tasks/done/task-installer-2-path-resolution.md`)
completed 2026-11-29; task 3 (`tasks/done/task-installer-3-project-manifest.md`)
task 5 (`tasks/done/task-installer-5-session-project-label.md`) and task 6
(`tasks/done/task-installer-6-mcp-project-binding.md`) and task 10
(`tasks/done/task-installer-10-project-pronunciation.md`) completed 2026-11-29;
task 7, task 13 and task 9
(`tasks/done/task-installer-9-project-file-index.md`, 2026-12-08) completed since. First consumer: the MCP voice guide (decision 11).
**Created:** 2026-09-26.
**Origin:** owner planning dialog, 2026-09-26 ("is there an installer, so
Jarvis can be deployed into any directory?"), which grew into per-project
workspaces; revised in the owner planning dialog of 2026-11-29 ("how to
connect Jarvis to projects", a `.jarvis.local` directory in the project root).
**Target:** not assigned a version.

## User-facing goal

1. Deploy Jarvis into any directory with one bootstrap command instead of the
   manual README steps. Delivered by task 1.
2. Connect Jarvis to a project: a directory whose root holds `.jarvis.local/`.
   The project declares what Jarvis may read there, keeps its own curated notes
   and a searchable index, and conversations about it are labelled with it so
   search can look at that project first.
3. Keep every grant visible and owner-approved, and keep side effects after
   reading untrusted project text gated rather than only logged.

## Current state

Recorded 2026-09-26 at commit `df0ba1d`; task 2 re-verifies it, because the
Deployment Wizard (2026-11-24) and branding work changed path handling since.

Resolved by task 2 (2026-11-29, `PROJECT.md` "Architecture: path resolution"):
every relative path setting resolves against the config directory (the app home
in production), the default config is found from the package location, and
Silero loads from any cwd through a scoped working-directory change around the
library call. The bullets below are the state before task 2, kept for context.
Open owner decision from the inventory: `[mcp.servers.*].args` and `.command`
still inherit the process cwd (see the card's "Inventory").

- The clone location is free: `src/` contains no absolute paths.
- The launch directory was not free: path-valued settings resolved against the
  process cwd (`DEFAULT_CONFIG_PATH = Path("config.toml")` in
  `core/config.py`; `[sounds]`, `[journal].root`, `[logs].directory`,
  `[memory].root` defaults; Piper paths when relative). `config.ui.toml` is
  read next to the base config (`load_settings`, `PROJECT.md` v1.2.4 control
  plane notes), so it inherits the base config's cwd dependency.
- Silero reads `latest_silero_models.yml` from the process cwd inside the
  library; `_ensure_model_cached` in `audio/tts_silero.py` fails loudly when it
  is missing.
- The tray launcher and Deployment Wizard shortcuts start Jarvis with the app
  home as cwd (`PROJECT.md`, "Architecture: Windows tray launcher" and
  "Architecture: deployment"), which hides the cwd dependency rather than
  removing it.
- The deployment tool already holds a path inventory and rebases path scalars
  in both TOML layers (`tools/deployment_*.py`). Task 2 reuses it.
- Full isolation of history and memory already exists: a separate app home made
  by the Deployment Wizard. Projects do not need to provide it.

## Concepts

- **App home:** the installation. Code, `sounds/`, Silero manifest and models,
  base config, the single journal, global memory (`memory.md`, `self.md`),
  logs, and the project grant store. One per installation; found from the
  installed package location, never from cwd.
- **Project:** a directory whose root contains `.jarvis.local/`. It holds
  project-scoped data only. Many per installation.
- **Session project label:** a journal session may name one project. The label
  is an additive session attribute, not a storage boundary.

### `.jarvis.local/` layout (proposed; tasks fix the names)

| Item | Role | Source of truth? |
| --- | --- | --- |
| `project.toml` | stable project id, display name, requested read scope (paths with wildcards, tools), voice defaults | yes, but grants nothing by itself |
| `notes/` | curated project knowledge: facts, decisions, agreements; `notes/archive/` for retired notes | yes |
| `index/` | derived search index over granted project files | no, deletable cache |
| `pronunciation.toml` | project terms and their spoken form or stress for TTS | yes |

`.jarvis.local/` is local state and is not meant to be committed; the suffix
says so. Nothing in it is trusted to widen Jarvis's access.

## Key decisions

Kept from 2026-09-26:

- **Explicit selection.** Standalone Jarvis selects a project explicitly
  (`--workspace <dir>`), never by launch cwd. A missing directory or a missing
  `.jarvis.local/` fails start-up with a clear error; creating a project is an
  explicit action. No "last used" state, no start-up picker, no runtime
  switching in standalone mode.
- **App home is derived**, not passed.
- **Resolved paths are always visible**: start-up log and Status Console show
  the link-followed paths of the app home, the active project, journal,
  memory, logs, and the effective grants.
- **One Jarvis at a time** in every mode (`PROJECT.md`, v2.0 single-instance
  guard). No locking for concurrent projects across processes.

Revised 2026-11-29 (owner):

1. **History is not split.** One journal per app home. Supersedes the
   2026-09-26 decision that a workspace owns its journal and logs, and the
   boundary that a workspace journal is a hard retrieval boundary.
2. **Sessions carry a project label; retrieval prefilters by it.** Default
   scope is the current project plus sessions with no project; the coarse
   project filter runs in SQLite before lexical/semantic fusion, then the
   existing fine retrieval runs on the remainder. Searching the whole journal
   is an explicit mode. Resolves former open question 6 (grouping, not a
   boundary). The label is orthogonal to provenance eligibility
   (`MODEL_SEARCH`, `JOURNAL_UI`, `AUTO_RETRIEVAL`), which stays as is.
3. **Stable project id.** `project.toml` holds a generated id; the path is a
   hint updated on use, so moving or renaming a project keeps its history. A
   copied directory keeps the same id; that is accepted.
4. **Grants live in the app home, not in the project.** `project.toml` only
   requests a scope. The owner approves it; the approval is stored in the app
   home, bound to the project id, the canonical project path, and a hash of the
   requested scope. A changed request needs approval again. Deny by default.
   Reason: a cloned repository must not be able to grant itself access by
   shipping its own manifest (the `direnv allow` / workspace-trust model).
5. **Wildcards resolve after links.** A requested path is canonicalized with
   junctions and symlinks followed, and must stay inside the project root;
   otherwise the grant is refused and the offending path is named. The
   deployment link checks are the precedent.
6. **Index and notes are different layers.** The index is a rebuildable cache
   with no edit or archive operations. Notes are the source of truth; retiring
   a note archives it with provenance instead of deleting it.
7. **Freshness anchors.** A note records the hashes (or commit) of the project
   files it relies on when written. When an anchored file changes, the note is
   marked possibly stale instead of being served as current.
8. **Untrusted text gates side effects.** Once a turn has read untrusted text
   (project file content, MCP results), `remember` and MCP egress in that turn
   are blocked (open question 6, resolved: block), and the
   attempt is shown prominently in the journal and the log. Logging alone was
   rejected: a memory write can be rolled back from `.bak`, egress cannot. The
   existing per-tool switches in the Control Center (`PROJECT.md`, v1.6.1) stay
   as the manual override.
9. **Project voice.** A pronunciation dictionary and voice defaults (language,
   verbosity, `speak` guidance) per project.
10. **Memory stays global.** `memory.md` and `self.md` live in the app home
    and are shared by every project; project notes are the per-project layer.
    Resolves the former open question on the default memory location.
11. **MCP voice guide first; the project is a per-request context.** The
    project binding is designed as a context passed with each request, never
    as process-global state: in MCP mode one process serves several projects
    at once, and standalone mode is the special case of one context for the
    whole process. Starting from standalone would invite a "current project"
    singleton that MCP mode would later have to remove. Tasks 5, 6 and 10
    serve the MCP voice guide first; tasks 4, 7, 8 and 9 follow for standalone
    mode on top of the same context, since in MCP mode project files are read
    by the caller, not by the local model. Resolves the former open question
    on the first consumer.

## Boundaries

- Project access is read-only. Writes go only to `.jarvis.local/` through
  dedicated repositories, never to arbitrary project files; general file
  operations stay parked (`roadmap-v1.9-v2.0.md`, "Parked").
- No change to the append-only journal format beyond the additive session
  project label.
- No cross-app-home retrieval; a separate app home stays the way to fully
  isolate history and memory.
- No multi-instance support.
- Runtime locality is unchanged: indexing uses the configured local Ollama
  endpoint only. The installer's network steps stay one-time setup.
- Anything touching Ollama, microphone, TTS playback, or the Status Console
  window is a human-run handoff; manifest parsing, grant resolution, scoped
  retrieval, the gate, notes, and freshness are pure-logic tests.

## Acceptance criteria (draft)

- [x] One documented bootstrap command produces a runnable installation;
      re-running it is safe (task 1).
- [ ] Jarvis starts correctly with any process cwd; every relative path
      resolves against its owning root; absolute paths are unchanged.
- [ ] A project is created explicitly, has a stable id, and is selected
      explicitly; a missing project fails with a clear error.
- [ ] A project's requested scope grants nothing until approved; a changed
      request is not honored until approved again; a path that escapes the
      root through a link or wildcard is refused and named.
- [ ] Sessions started in a project carry its label; default search returns the
      current project plus unlabelled sessions, explicit search returns all.
- [ ] After a turn reads untrusted text, `remember` and MCP egress in that turn
      do not run without the gate's outcome, and the attempt is visible in the
      journal and log.
- [ ] Notes can be added, edited, and archived; an archived note leaves
      default search; a note whose anchored file changed is marked possibly
      stale.
- [ ] The project index is deletable and rebuildable without data loss.
- [ ] Project pronunciation entries reach TTS; project voice defaults apply.
- [ ] Start-up log and Status Console show resolved paths and effective grants.
- [ ] Existing setups keep working without migration: with no project
      selected, Jarvis behaves as today and sessions stay unlabelled.
- [ ] `PROJECT.md` records the path contract, the project model, and the gate;
      README describes projects.

## Task card sequence

Resequenced 2026-11-29 (owner). Tasks 7 onward may split into a follow-up
story once tasks 2-6 land; task 7 must precede task 9 (reading project files
needs the gate).

1. **Bootstrap installer.** Completed:
   `tasks/done/task-installer-1-bootstrap-installer.md`.
2. **Path inventory and cwd independence.** Re-verify the current state above;
   assign every path setting to its root reusing the deployment inventory;
   resolve the Silero manifest without relying on cwd (former open question
   4). Pure logic plus a handoff for launching from a foreign cwd.
   Card: `tasks/done/task-installer-2-path-resolution.md` (completed 2026-11-29).
3. **Project manifest and identity.** `.jarvis.local/` creation command,
   `project.toml` parsing, stable id, fail-on-missing. Pure logic.
   Card: `tasks/done/task-installer-3-project-manifest.md` (completed 2026-11-29).
4. **Grant store and scope resolution.** App-home approval store bound to id,
   path, and scope hash; wildcard and link resolution inside the root; deny
   by default. Pure logic; the approval UI is part of task 11 or its own card.
   Owner decisions 2026-11-29: the request covers read paths and tools;
   approval through `python -m jarvis.project grant` until the task 11 UI;
   patterns are the grant, checked per read; a fixed always-deny list
   (`.jarvis.local`, `.git`, secret-like names).
   Card: `tasks/done/task-installer-4-grant-store.md` (completed 2026-11-29).
5. **Session project label and scoped retrieval.** Additive session attribute,
   the SQLite prefilter, default and explicit scopes.
   Card: `tasks/done/task-installer-5-session-project-label.md` (completed 2026-11-29).
6. **Project binding entry points.** The per-request project context; the
   MCP-mode binding first, then standalone `--workspace <dir>` as one context
   per process. First step, before the design is fixed: verify whether Claude
   Code exposes MCP roots to the server. The `speak` tool today takes
   `canvas`, `spoken_text` and `guidance` and carries no caller directory; if
   roots are not available, add an optional `project` argument to `speak`.
   Verified 2026-11-29: Claude Code sends its working directory as a root.
   Owner decisions 2026-11-29: a new journal session whenever the canvas's
   project changes; the `project` argument is kept as a fallback for clients
   without roots; standalone `--workspace` moved to task 13.
   Card: `tasks/done/task-installer-6-mcp-project-binding.md` (completed 2026-11-29).
7. **Untrusted-text gate.** Turn-level taint, gated `remember` and MCP egress,
   prominent journal and log markers.
   Owner decisions 2026-11-29: block (no confirmation), for the rest of the
   turn; sources are MCP results and project file content; egress is MCP
   tools with a `lan`, `internet` or `unknown` boundary.
   Completed 2026-12-03: turn-scoped `TurnTaint`, one
   admission rule in the dispatcher, `gate` journal events; recorded in
   `PROJECT.md` ("Architecture: untrusted-text gate"); the mode-3 derivative
   pass carries no tools.
   Card: `tasks/done/task-installer-7-untrusted-text-gate.md`.
8. **Project notes.** Store, edit, archive with provenance, freshness anchors.
9. **Project file index.** Read-only indexing and search over granted paths.
   Owner decisions 2026-12-03: runs after task 13 (standalone needs the
   project context); lexical FTS5 with pymorphy3 morphology, as the journal,
   no embeddings (semantic may be added later without changing the index
   shape); two model tools, search (paths and snippets) and read one granted
   file (size-limited), both `taints_turn`; the index is refreshed at search
   time by comparing mtime and size of granted files (changed files
   re-indexed, removed ones dropped), no background process.
   Owner decisions 2026-12-07: structural pieces (Python symbols by `ast`,
   Markdown sections, line runs otherwise) with the symbol name searched
   separately; hit labels `<name>:<first line>`; graphify not used; the
   index in `.jarvis.local/index/files.db`; the tools governed by
   `[scope].read` and offered only under an approved grant.
   Completed 2026-12-08 (implemented 2026-12-07, verified by the automated
   suite and the owner's live run): `search_project_files` and
   `read_project_file`, the structural index in `.jarvis.local/index/`;
   recorded in `PROJECT.md` ("Architecture: project file index").
   Card: `tasks/done/task-installer-9-project-file-index.md`.
10. **Project voice.** Pronunciation dictionary into TTS, voice defaults.
    Owner decisions 2026-11-29: this task is the pronunciation dictionary only
    (live voice-guide speech, `+` stress marks, no grant needed, not applied on
    Journal replay); voice defaults moved to task 14.
    Card: `tasks/done/task-installer-10-project-pronunciation.md` (completed
    2026-11-29).
11. **Visibility.** Status Console surface for the active project, resolved
    paths, and grants, including approval.
12. **Docs and release verification.** README, `PROJECT.md`, human-run
    handoff.
13. **Standalone project selection.** `--workspace <dir>` as one project
    context for the whole process, fail on a missing project (key decision
    "Explicit selection"). Moved out of task 6 on 2026-11-29; scheduled with
    the standalone tasks 4, 7-9.
    Owner decisions 2026-12-03: runs before task 9; project tool grants
    filter MCP tools only; an unapproved project starts without project
    access and a start-up warning; the pronunciation dictionary applies to
    standalone spoken replies; CLI flag only.
    Completed 2026-12-07 (implemented 2026-12-03, verified by the agent run
    and the owner's live run): the flag,
    one `ProjectContext` handed to the recorder, tool access and speech,
    session labels for every session the process starts, MCP tool grants
    enforced per turn (the grant matches the registry name), start-up lines,
    and the dictionary applied to spoken replies; recorded in `PROJECT.md`
    ("Architecture: standalone workspace").
    Card: `tasks/done/task-installer-13-standalone-workspace.md`.
    Open follow-up: the voice guide voices dictionary forms on the wrong
    route (`tasks/bug_reports/2026-12-07-voice-guide-pronunciation-routing.md`).
14. **Project voice defaults.** Per-project language, verbosity, and default
    `speak` guidance (decision 9); decide open question 2 (config layering)
    with it. Moved out of task 10 on 2026-11-29.

## Open questions

1. ~~First consumer.~~ Resolved 2026-11-29: MCP voice guide; see decision 11.
2. **Config layering.** Does `project.toml` override any app-home settings
   beyond voice defaults? `config.ui.toml` (device and model choices) stays in
   the app home unless decided otherwise.
3. ~~Global memory.~~ Resolved 2026-11-29: global; see decision 10.
4. ~~MCP calls outside a project.~~ Resolved 2026-11-29 (task 6): the call is
   accepted and journaled in an unlabelled session.
5. **Access log location.** What Jarvis read in a project and under which
   grant: app-home log keyed by project id (recommended, next to the grants)
   or inside `.jarvis.local/`.
6. ~~Gate shape.~~ Resolved 2026-11-29 (task 7, owner): block for the rest of
   the turn, no confirmation; journal and log markers.
7. ~~Lookup above the app home.~~ Resolved 2026-11-29 (task 6, owner): no
   boundary. Creation keeps projects out of the installation; a project that
   encloses it was created there on purpose, so `find_project` stays as is.
8. ~~Labelling a session that no longer exists.~~ Resolved 2026-11-29 (task
   6): the binding labels only a brand-new session before its first event, and
   the current session cannot be deleted, so no production path labels a
   deleted session. `JournalStore.label_session_project` keeps creating a
   missing directory, which a new session needs.
9. **Functional self-model (v3.0).** With one journal, the reflection
   substrate stays global; decide whether reflection reads project labels
   before v3.0 phase 1 fixes its storage.
