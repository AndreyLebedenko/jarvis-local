# Task: Installer 3 - project manifest and identity

**Status:** Completed. Implemented and reviewed 2026-11-29 (independent
review: no blockers; follow-up fixes: crash-safe creation through a staging
directory, cleanup in the real-app-home test). Pure logic, no human handoff.
**Story:** `story-installer-and-workspaces.md`, task 3.
**Predecessor:** `tasks/done/task-installer-2-path-resolution.md` (the path
contract: relative values resolve against an owning root, never the cwd).
**Depends on:** task 2. Tasks 4 (grants), 5 (session label) and 6 (binding)
build on the project model fixed here.
**Kind:** new pure-logic package plus one explicit creation command. No change
to the runtime: nothing in `app.py` reads a project yet.

## Summary

Define what a project is in code: a directory whose root holds
`.jarvis.local/project.toml`. Provide an explicit command that creates it with
a stable generated id, a loader that validates it and fails clearly when it is
missing or broken, and a lookup that finds the project a directory belongs to.

## Why this exists

Every later project task needs one answer to "which project is this, and is it
valid": session labels need a stable id (story decision 3), grants bind to the
id (decision 4), and the MCP binding needs to map a caller directory to a
project (decision 11). Creating a project must stay an explicit action (story
"Kept" decisions): a typo must never yield a silently created empty project.

## Design

- **Package:** `src/jarvis/project/` with a small manifest module. Stdlib only
  (`tomllib`, `uuid`); no runtime wiring.
- **Model:** `ProjectManifest(root: Path, id: str, name: str)`, frozen.
  `root` is the canonical project directory (links resolved).
- **`project.toml` in this task:** one table, nothing else:

  ```toml
  [project]
  id = "3f2a...e1"   # 32 lowercase hex chars, uuid4().hex, generated once
  name = "Jarvis"    # display name; defaults to the directory name
  ```

  Any other table or key is a validation error naming it, as the main config
  does. Tasks 4 and 10 add their tables (`[scope]`, voice defaults) when they
  land, so the schema grows only with code that reads it.
- **Create:** refuses when `.jarvis.local/` already exists (never regenerates
  an id), when the target is not an existing directory, or when it lies inside
  the app home. Writes `project.toml` and a `.jarvis.local/.gitignore`
  containing `*`, so the directory ignores itself without editing the
  project's own `.gitignore` (the same trick Python venvs use).
- **Load (strict):** `load_project(root)` reads exactly `root/.jarvis.local/`;
  a missing directory, missing file, malformed TOML, wrong id format, empty or
  control-character name, or unknown key each raise one typed error naming the
  file and key. This is what standalone `--workspace <dir>` (task 6) will use.
- **Find (lookup):** `find_project(start)` walks from `start` up to the
  filesystem root and returns the first directory holding `.jarvis.local/`, or
  None. This is what the MCP binding (task 6) needs when the caller's
  directory is a subfolder of the project.
- **Command:** `python -m jarvis.project init <dir> [--name <name>]`, a
  separate entry point. It does not take the single-instance guard and does
  not touch the journal, memory, or config.

## Boundary

In scope: the package, the creation command, typed errors, tests, a short
`PROJECT.md` section, README mention of the command.

Out of scope:

- Any runtime use of a project: `--workspace`, MCP per-call binding (task 6),
  session labels (task 5).
- Grants, scope requests, approval store (task 4); notes, index,
  pronunciation, voice defaults (tasks 8-10).
- A project registry or path-hint store in the app home (needed by task 4 or
  5; not here).
- Editing or renaming a project after creation.

## Decisions (owner, 2026-11-29)

1. `find_project` walks up from the start directory to the first
   `.jarvis.local/` (like git); strict `load_project` stays exact.
2. Creation is a separate entry point, `python -m jarvis.project init <dir>`,
   not a runtime flag.
3. `init` writes `.jarvis.local/.gitignore` containing `*`.
4. The schema is strict: only `[project]` with `id` and `name`; any other key
   is an error until a later task defines it.

## Acceptance criteria

- `python -m jarvis.project init <dir>` creates `.jarvis.local/project.toml`
  with a fresh 32-hex id and the directory name as default name (or
  `--name`), and `.jarvis.local/.gitignore` containing `*`.
- Running it again on the same directory fails with a clear message and leaves
  the existing id unchanged; a missing target directory or a target inside the
  app home fails without creating anything.
- `load_project(root)` returns the manifest for a valid project and raises a
  typed error naming the file and key for each invalid case listed above.
- `find_project(start)` returns the nearest project root at or above `start`,
  or None.
- Tests are pure (tmp directories, no cwd dependence); `python -m pytest`,
  `ruff check` and `ruff format --check` pass.
- `PROJECT.md` records the project model and file format; README names the
  command.
