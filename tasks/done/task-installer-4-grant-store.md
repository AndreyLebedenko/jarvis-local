# Task: Installer 4 - grant store and scope resolution

**Status:** Completed. Implemented and reviewed 2026-11-29 (independent
review: no blockers; follow-up fixes: an OS lock around the store's
read-change-write, closing a revoke-then-resurrect race; the threat-model
note on hard links and check-then-open). Pure logic, no human handoff.
**Story:** `story-installer-and-workspaces.md`, task 4 (decisions 3, 4, 5).
**Predecessor:** `tasks/done/task-installer-3-project-manifest.md` (strict
`project.toml`, `load_project`, `python -m jarvis.project`).
**Kind:** manifest schema extension, app-home store, pure path and pattern
resolution, two CLI commands. Pure logic; no runtime consumer yet.

## Summary

A project asks in `project.toml` for the files Jarvis may read and the tools it
may use. The request grants nothing. The owner approves it with a CLI command;
the approval is stored in the app home, bound to the project id, its canonical
path, and a hash of the request. Any change to the request or a move of the
project voids the approval. Reads are checked file by file against the
approved patterns, after links are followed, and never leave the project root.

## Why this exists

Decision 4: a cloned repository must not grant itself access by shipping its
own manifest (the `direnv allow` / workspace-trust model). Decision 5:
wildcards and links must not escape the root. Tasks 7 (gate), 9 (file index)
and 13 (standalone `--workspace`) need one place that answers "may Jarvis read
this file of this project" and "may this project use this tool".

## Current state (verified 2026-11-29 on `main`, commit `82f27f2`)

- `project.toml` has exactly one table, `[project]` with `id` and `name`;
  any other table or key is refused (`project/loading.py`), and the
  manifest section of `PROJECT.md` says later tasks add their tables only
  with the code that reads them.
- `ProjectManifest.root` is canonical (links resolved).
- `python -m jarvis.project init <dir> [--name]` exists
  (`project/__main__.py`); there is no other subcommand.
- The app home is `app_home()` (`core/config.py`); runtime files resolve
  against the config directory through `runtime_paths(settings)`
  (`core/runtime_paths.py`).
- Tool names are one flat namespace shared by builtin and MCP tools
  (`PROJECT.md` "Architecture v1.4.0 (MCP host core)" and the builtin tools
  section); each tool has a global enable switch in the Control Center.
- Nothing reads project files yet.

## Design

- **Request (decision 1).** A new optional table in `project.toml`:

  ```toml
  [scope]
  read = ["src/**/*.py", "docs/*.md", "README.md"]
  tools = ["search_history", "read_history"]
  ```

  Both keys optional; no `[scope]` requests nothing. Strict like the rest of
  the file: unknown keys refused; each pattern a non-empty string, relative,
  `/`-separated, no drive, no leading `/`, no `..` segment, no backslash, no
  control characters, at most 260 characters, at most 200 patterns; each tool
  name a non-empty string of `[A-Za-z0-9_.-]`, at most 128 characters, at
  most 100 names. Duplicates refused. The manifest gains `requested_scope`
  (the normalized pattern and tool lists).
- **Pattern language.** `*` matches within one path segment, `?` one
  character, `**` as a whole segment matches zero or more segments. Matching
  is case-insensitive (Windows file systems). Patterns match the file's path
  relative to the canonical root, `/`-separated. Files only; a pattern that
  names a directory matches nothing inside it unless written with `/**`.
- **Always denied (decision 4).** Whatever a pattern says, these never
  match: anything under `.jarvis.local/` or `.git/`, and any file whose name
  matches `.env*`, `*.pem`, `*.key`, `id_rsa*`, `*.pfx` (case-insensitive).
  The list is a constant in code, not configurable.
- **Request hash.** SHA-256 over a canonical serialization of the sorted,
  de-duplicated pattern and tool lists, plus a format version. Order in the
  file does not change the hash; any added, removed, or edited entry does.
- **Store.** One JSON file in the app home, `project_grants.json`, resolved
  through `runtime_paths` next to the other runtime files (no config key).
  One record per project id: canonical root, request hash, the approved
  patterns and tools, approval time. Written atomically (temp file plus
  `os.replace`). A missing file is an empty store; an unreadable or invalid
  one is an error naming the file (never silently treated as empty).
- **Effective grant (deny by default).** `effective_grant(manifest, store)`
  returns one of: `APPROVED` (with the approved patterns and tools),
  `NOT_APPROVED` (no record), `CHANGED` (request hash differs), `MOVED`
  (stored root differs from the canonical root). Only `APPROVED` allows
  anything; the other states carry what differs so a caller can say why.
- **Read check (decision 3).** `may_read(grant, path)`: resolve the path
  following links; refuse unless it is a regular file inside the canonical
  root, its relative path matches an approved pattern, and it is not always
  denied. Every refusal names the path and the reason (outside root, not
  matched, always denied, not a file). Checked per read, so new files that
  match are covered and a link added later that points outside is refused.
- **Tool check.** `may_use_tool(grant, name)` is true only for an approved
  name. Meaning, for the consumers that come later: inside a project, a tool
  is usable only if it is globally enabled AND granted; a grant never turns
  on a tool the Control Center has off. This task enforces nothing at
  runtime.
- **Approval (decision 2).** `python -m jarvis.project grant <dir>`: strict
  load, then print the project name, id, canonical root, each pattern with
  the number of files it matches now, the files excluded by the always-deny
  list, and the tools; if a previous approval exists, what changed. If any
  file a pattern matches resolves outside the root through a link, the
  approval is refused and each such path is named (decision 5). Otherwise it
  asks the owner to type `yes`; anything else (including end of input)
  stores nothing. There is no flag that skips the question.
  `python -m jarvis.project revoke <dir>` removes the record (reports when
  there was none). `python -m jarvis.project status <dir>` prints the
  effective state and, when not approved, why. Exit codes: 0 success, 1
  error or refusal, 2 approval declined.

## Boundary

- No runtime consumer: nothing in `app.py`, the MCP mode, or the tools calls
  the store or the checks yet (tasks 7, 9, 13 will).
- No UI (task 11).
- No `.gitignore` handling and no content inspection; the always-deny list is
  name-based.
- No change to `init`, the MCP binding, or the pronunciation file (which
  stays grant-free, task 10 decision 3).

## Decisions (owner, 2026-11-29)

1. **Request:** read paths and tools, approved together.
2. **Approval before the UI:** CLI `grant` / `revoke` with an explicit typed
   `yes`.
3. **Wildcards:** the approved patterns are the grant; each read is checked
   against them after link resolution, so new matching files are covered.
4. **Always denied:** `.jarvis.local/**`, `.git/**`, `.env*`, `*.pem`,
   `*.key`, `id_rsa*`, `*.pfx`.

## Acceptance criteria

- [x] `project.toml` accepts `[scope]` with `read` and `tools` and refuses
      every rule above with a message naming the file and the key or entry;
      a file without `[scope]` loads as before.
- [x] A project with no record, a changed request, or a moved root gets
      `NOT_APPROVED`, `CHANGED`, `MOVED`; only `APPROVED` allows a read or a
      tool. Reordering entries keeps the approval.
- [x] `may_read` allows a matching regular file inside the root and refuses,
      naming path and reason: outside the root (direct or via a symlink or
      junction), unmatched, always denied, a directory, a missing file.
- [x] Pattern semantics (`*`, `?`, `**`, case-insensitive, files only) are
      covered by tests.
- [x] `grant` prints the scope and match counts, refuses a link escape naming
      the path, stores only on a typed `yes`, and reports changes against a
      previous approval; `revoke` and `status` behave as above.
- [x] The store is written atomically, survives a reload, and an invalid
      store file is an error naming it.
- [x] `PROJECT.md` records the request format, pattern language, deny list,
      store, states, and commands; README names the commands.
