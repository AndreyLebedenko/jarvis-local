# Task: Installer 9 - project file index

**Status:** Completed. Approved (owner decisions 2026-12-03 and 2026-12-07,
critic review of 2026-12-07 folded in); implemented 2026-12-07 after four
rounds of independent review; verified 2026-12-08 by the full automated suite
and the owner's live run (`manual/installer-9-project-file-index-handoff.md`).
**Story:** `story-installer-and-workspaces.md`, task 9 (decisions 4, 5, 6, 8,
11).
**Predecessors:** `tasks/done/task-installer-4-grant-store.md` (grants,
`may_read`), `tasks/done/task-installer-7-untrusted-text-gate.md` (gate,
`taints_turn`), `tasks/done/task-installer-13-standalone-workspace.md`
(`--workspace`, `ProjectToolAccess`, grant re-read per turn).
**Kind:** index store, structural chunking, two builtin model tools. Pure
logic plus one human-run handoff (a live model using the tools).

## Summary

Inside a standalone `--workspace` project the local model can search the
project's granted files and read one of them. Search returns a few short hits,
each a structural piece of a file (a Python function or class, a Markdown
section, a run of lines) with its path, line range and a label such as
`StorageTest.veryLongTest:16001`. The index is a deletable cache in
`.jarvis.local/index/`, brought up to date at search time. Everything either
tool returns is untrusted text and taints the turn.

## Current state (verified 2026-12-07 on `main`, commit `cbe744f`)

- Grants: `may_read(grant, path)` (`src/jarvis/project/read_check.py`)
  decides one read and returns the link-followed `resolved` path; the
  always-deny list (`project/deny_list.py`) and the pattern language
  (`project/patterns.py`) are fixed. `grant_scan.py` walks a project for the
  `grant` command.
- Standalone project: `--workspace` gives one `ProjectContext`;
  `ProjectToolAccess` (`src/jarvis/tools/project_access.py`) re-reads the
  effective grant at the start of every tool-bearing turn and today filters
  MCP tools only (`permits` returns true for every builtin).
- Gate: `RegisteredTool.taints_turn` exists; no builtin declares it yet
  (`PROJECT.md`, "Architecture: untrusted-text gate", names this task as the
  first user).
- Journal search: SQLite FTS5 `unicode61` with prefixes
  (`journal/corpus.py`), query expanded with `Pymorphy3Normalizer.forms`
  (`journal/retrieval.py`). No project file reading exists anywhere.
- MCP mode: project files are read by the caller, not by Jarvis (decision
  11); this task does not touch MCP mode.

## Design

- **Where the tools exist.** Only in a standalone run with `--workspace`.
  Without the flag, and in MCP and personal-proxy modes, they are not
  registered. They are builtin tools, so `[scope].tools` does not name them
  (task 13 decision 1); their access is `[scope].read`. They are offered to
  the model, and admitted by the dispatcher, only while the turn's grant is
  `APPROVED`; under `NOT_APPROVED`, `CHANGED`, `MOVED` or an unreadable store
  they are neither offered nor admitted. The global Control Center per-tool
  switch applies as for every builtin. How the existing `ToolAccess` check
  learns this rule is fixed by the implementation and recorded in
  `PROJECT.md`.
- **Two tools, both `taints_turn = true`.** `gated_when_tainted` stays false
  (they read only local files).
  - `search_project_files(query, limit?)`: hits in the order below, at most
    10 by default and a fixed maximum. A hit carries `path` (relative,
    `/`-separated), `start_line`, `end_line`, `label`, `revision` and a short
    snippet.
  - `read_project_file(path, start_line?, line_count?, expected_revision?)`:
    lines of one granted file, from `start_line` (1-based, default 1). The
    answer carries the file's current `revision` and is capped at
    `[project_files].max_read_chars` (default 16000). A cut answer ends with
    an explicit note naming the next line to read. A single line longer than
    the cap is cut, and the note says that the rest of that line is not
    readable through this tool. When `expected_revision` is given and differs
    from the current revision, nothing is read and the model is told the file
    changed since the search and to search again. The tool takes `path` and
    `start_line`; it never parses a label.
- **Every returned path passes `may_read` now.** The read tool checks its
  argument with `may_read` and reads the decision's `resolved` path. Search
  checks candidate hits with `may_read` and drops a refused one before the
  limit is applied (it keeps taking candidates until `limit` permitted hits
  or no candidates are left), so a stale index entry can neither expose a
  file the current grant does not cover nor hide a permitted hit.
- **Index store.** `.jarvis.local/index/files.db` (SQLite), created on first
  search. It is a cache: deleting it loses nothing, and the next search
  rebuilds it; deleting it is also the documented way to force a full
  re-index. Three parts:
  - `index_metadata`: `index_format_version` (a code constant, bumped
    whenever piece cutting, identifier splitting or the stored shape
    changes), `max_piece_lines` and `max_file_bytes` the index was built
    with. Any mismatch with the running code or config drops everything and
    rebuilds; nothing else invalidates the whole index.
  - `files`: relative path, resolved path, fingerprint (below), state
    (`indexed`, `skipped_binary`, `skipped_encoding`, `skipped_size`) and
    `revision`. A skipped file is recorded too, so an unchanged skipped file
    is not opened again.
  - `pieces` and their FTS5 table: path, line range, qualified name, and the
    searchable columns below.
  A file that cannot be opened as SQLite or has an unknown schema is deleted
  and rebuilt, not repaired. Writes go only there (story boundary: writes
  only inside `.jarvis.local/`).
- **Refresh at search time (decision 2026-12-03).** Each search first lists
  the files the current grant covers (the same walk and checks as `grant`'s
  scan: approved patterns, always-deny list, links resolved inside the root)
  and compares each one's fingerprint with the index: `mtime_ns`, size, file
  identity (`st_ino`, which changes when an editor saves by replacing the
  file) and the resolved path (which changes when a link is retargeted).
  - New or changed file: read, classified, cut, and all its old pieces
    replaced in one transaction together with its `files` row. A file that
    became binary, non-UTF-8 or too large loses its pieces in the same way.
  - A path no longer listed (deleted, renamed, no longer granted): its row
    and pieces are removed. A rename is a removal plus an addition.
  - A file whose fingerprint differs before and after the read, or that
    cannot be read now, is not recorded in this refresh and the next search
    tries again. Its old pieces may stay in the database, but they are not
    returned (see "Only current pieces are returned").
  - Each file is its own transaction, so an interrupted refresh leaves every
    file either at its old or at its new state, and the next search carries
    on.
  Freshness limit (documented, accepted): a file replaced by one with the
  same `mtime_ns`, size, identity and target (for example some restores from
  a backup) is not noticed until it changes again or the index is deleted.
  Hashing every file on every search was rejected: it reads every file each
  time. No background process, no watcher.
- **Only current pieces are returned.** A search returns pieces only of files
  whose stored fingerprint equals the fingerprint this refresh observed. A
  file that changed during its read, could not be read, or was otherwise
  left behind by the refresh is excluded from that search's hits.
  Guarantee: a hit matches the file as of that file's last check in this
  refresh (within the freshness limit above). The file may change after its
  check while the refresh walks the other files or before the model reads
  it; that is not checked again or locked against. The hit's `revision`
  carries the checked state, and `expected_revision` on the following read
  detects any later change.
- **Revision.** A file's `revision` is a short hash of its fingerprint,
  stored with the row. Search returns it with each hit.
- **Consistent read.** Indexing and the read tool share one protocol: take
  the fingerprint, read, take the fingerprint again. When the two differ the
  result is thrown away: the refresh does not record the file, and the read
  tool returns no content and tells the model the file is changing and to try
  again. Otherwise the revision is computed from that fingerprint, so the
  content and the revision the read tool returns always belong together, and
  `expected_revision` is compared with it.
- **Which files are indexed and readable.** Text in UTF-8 only, at most
  `[project_files].max_file_bytes` (default 1 MiB). A file with a NUL byte or
  invalid UTF-8 is skipped; skipped files are counted in the log line of the
  refresh, never shown to the model as content. The read tool refuses such a
  file with a one-sentence reason.
- **Structural pieces (decision 2026-12-07).** Pieces of one file never
  overlap and together cover every non-blank line (a piece whose lines are
  all blank, after cutting, is not stored):
  - Python (`.py`): each function and method is a piece named by its
    qualified name (`StorageTest.veryLongTest`, nested functions included),
    parsed with the standard library `ast`; decorators belong to the
    definition. The lines of a class outside its methods (header, docstring,
    attributes) are pieces named by the class. Lines outside any definition
    are unnamed pieces. A file that does not parse falls back to line runs.
  - Markdown (`.md`): a heading line starts a piece that runs to the next
    heading of any level, named by its heading path
    (`Architecture: project grants > Store`); text before the first heading
    is an unnamed piece. Headings inside fenced code blocks are not headings.
  - Any other file: runs of lines with no symbol name.
  A piece longer than `[project_files].max_piece_lines` (default 60) is cut
  into consecutive runs that keep the same name. Line numbers are 1-based.
- **Labels (decision 2026-12-07).** A hit's label is `<name>:<first line of
  the piece>`: `Application.main:1`, `StorageTest.veryLongTest:16001`, the
  next run `StorageTest.veryLongTest:16061`. A piece with no name is
  `<module>:<line>`. The label is built when a hit is returned and is not
  stored in a searchable column, so line numbers never become search terms.
  The line number is what follows the last `:`, so a heading containing `:`
  stays unambiguous.
- **Identifier splitting.** One function, used for both indexing and queries:
  split on every non-word character (`_`, `.`, `/`, `-`, spaces, brackets)
  and on case changes (`veryLongTest` -> `very long test`, `HTTPServer` ->
  `http server`), lower-cased, digits kept as their own parts.
- **Searchable columns.** FTS5 `unicode61` over three columns: the piece
  text; the qualified name, stored as the original plus its split parts;
  the file path, stored as the original plus its split parts (so
  `read_check.py`, `PROJECT.md` and `src/jarvis/project` are found).
- **Query.** The query string is never passed to FTS5 as syntax. It is cut
  into words where `unicode61` cuts text (every character that is not a
  letter or digit, `_` included), so a word means the same in the query as
  in the piece text. Each word becomes one group; groups are joined by `AND`,
  as journal search does (`journal/corpus.py`):
  - a word with no case change inside is its `Pymorphy3Normalizer.forms`
    joined by `OR`, each form quoted and used as a prefix;
  - a word with a case change inside (`veryLongTest`) is the whole word or
    its split parts: `("verylongtest"* OR ("very"* AND "long"* AND
    "test"*))`. The whole word matches a call such as
    `storage.veryLongTest()` in a code body, which `unicode61` keeps as one
    token; the parts match the split name and path columns.
  Mixed Russian and English simply yields groups of both scripts. A query
  with no words is refused with a one-sentence reason, and nothing is
  searched.
- **Order.** Hits are ordered by tier, then by score, then by path and
  `start_line` (so equal scores have a fixed order):
  1. the whole query, lower-cased and with surrounding spaces removed,
     equals the piece's path or qualified name;
  2. it equals the file name (last path segment) or the last part of the
     qualified name (`veryLongTest`);
  3. everything else, by FTS5 bm25 with the name and path columns weighted
     above the text column.
  Tiers 1 and 2 are guaranteed; inside tier 3 a name or path match is only
  preferred, not guaranteed, to rank above a text match.
- **Log lines (story open question 5, interim).** One INFO line in the
  system log per search (query length, hit count; refresh: files checked,
  indexed, removed, skipped, walk time and re-index time in ms) and per read
  (relative path, line range, project id). The file content and the query
  text are not logged. A dedicated access log is left to task 11.
- **Config.** New `[project_files]` table: `max_read_chars`,
  `max_file_bytes`, `max_piece_lines`, each a positive integer with the
  defaults above; validated the way the other tables of
  `core/config.py` are.

## Boundary

- No call graph and no symbol relations ("who calls X"); a later card if
  needed. graphify is not used and is not added as a dependency (CLAUDE.md
  tooling note 6).
- No embeddings or semantic search.
- No writes to project files; no notes (task 8); no Status Console surface or
  access log (task 11).
- No `.gitignore` handling beyond what the grant patterns and the deny list
  already do.
- MCP mode, the personal proxy, journal retrieval and the gate's rule are
  unchanged.

## Decisions

Owner, 2026-12-03 (story task 9): runs after task 13; lexical FTS5 with
pymorphy3 morphology, as the journal, no embeddings; two model tools, search
and read one granted file (size-limited), both `taints_turn`; refresh at
search time by mtime and size, no background process.

Owner, 2026-12-07:

1. **Structural pieces** instead of whole files or fixed windows, with the
   symbol name searched separately; graphify neither used directly nor as
   a dependency.
2. **Labels** `<name>:<first line of the piece>`, 1-based, built at output,
   not searchable; the read tool takes `path` and `start_line`.
3. **Read limits:** line range arguments, a character cap with a
   continuation note, limits in `[project_files]`.
4. **Indexed files:** UTF-8 text up to 1 MiB; others skipped and counted.
5. **Index location:** `.jarvis.local/index/files.db`; files outside the
   grant dropped on refresh; every hit re-checked with `may_read`.
6. **Access:** builtin tools governed by `[scope].read`, not
   `[scope].tools`; registered only with `--workspace`; offered only under an
   `APPROVED` grant.
7. **Logging:** one INFO line per search and per read; the dedicated access
   log is task 11.
8. **Tokenizer:** `unicode61` plus the identifier split of symbol names; no
   custom tokenizer for code bodies.

Review of 2026-12-07 (critic), folded into the design above: fingerprint
with file identity and resolved path, `index_metadata` invalidation, skipped
files recorded, per-file transactions, non-overlapping pieces, a path
column, the query construction, ordering tiers, `may_read` before the limit,
refresh timings in the log, and the `revision` / `expected_revision` pair.
Second review of 2026-12-07 (critic), also folded in: only pieces of files
current in this refresh are returned; one fingerprint-read-fingerprint
protocol for indexing and reading; a camel-case query word also matches the
whole identifier in code bodies.
Implementation review of 2026-12-07 (opencode): pieces made only of blank
lines are dropped after cutting, so blank runs between definitions do not
become empty named hits (600 blank lines before `def f()` must not hide
`f:601` behind ten empty `f:` pieces); coverage is every non-blank line.
The last one extends owner decision 2 (the read tool gains an optional
argument); confirmed by the owner on 2026-12-07.

## Acceptance criteria

- [ ] Without `--workspace`, and in MCP and personal-proxy modes, neither
      tool is registered.
- [ ] With `--workspace` and an `APPROVED` grant both tools are offered; under
      `NOT_APPROVED`, `CHANGED`, `MOVED` or an unreadable store neither is
      offered and a call naming one is refused; a grant change takes effect
      on the next turn.
- [ ] Both tools declare `taints_turn`; after either runs, `remember` and
      non-local MCP tools are refused for the rest of the turn.
- [ ] Search never returns a path `may_read` refuses now (narrowed grant,
      deny-list file, link out of the root, deleted file), even when the
      index still holds it; refused candidates do not use up `limit`.
- [ ] The read tool reads the `resolved` path, honours `start_line` and
      `line_count`, caps at `max_read_chars` with a note naming the next
      line, cuts an over-long single line with its own note, and refuses
      binary, non-UTF-8, oversized and ungranted files with a one-sentence
      reason; a stale `expected_revision` reads nothing and asks for a new
      search.
- [ ] Pieces of a file never overlap and cover every non-blank line; no
      stored piece is all blank: Python functions
      and methods by qualified name, the rest of a class by the class name,
      module-level lines unnamed, a non-parsing file by line runs; Markdown
      sections up to the next heading of any level, preamble unnamed,
      headings in fenced code ignored; other files by line runs; long pieces
      cut at `max_piece_lines` keeping the name.
- [ ] Labels follow `<name>:<line>` with 1-based lines and `<module>` for
      unnamed pieces; a number in a label is not matched by a search for
      that number.
- [ ] Queries: `grant` finds `read_project_grant`; `read_project_grant` and
      `StorageTest.veryLongTest` find their symbols; `veryLongTest` also
      finds a piece that only calls `storage.veryLongTest()`; `read_check.py`,
      `PROJECT.md` and `src/jarvis/project` find files by path; a Russian
      word matches its other forms; a mixed Russian-English query works;
      quotes, brackets, `-`, `*`, `NEAR`, `AND`, `OR` in a query never reach
      FTS5 as syntax; a query with no word parts is refused.
- [ ] Order: an exact path or qualified-name match comes first, then an
      exact file or last-name match, then the rest by score; equal scores
      are ordered by path and `start_line`.
- [ ] Refresh: an edited file (including a save by replacement and a
      retargeted link) is re-indexed, a new one added, a deleted, renamed or
      no longer granted one dropped, a file that became binary, non-UTF-8 or
      too large loses its pieces; unchanged files, skipped ones included,
      are not opened. A file changing during its read is not recorded. A
      change of `index_format_version`, `max_piece_lines` or
      `max_file_bytes` rebuilds the index. An interruption between files
      leaves every file at its old or new state. Deleting `files.db` loses
      nothing; a corrupt file is rebuilt.
- [ ] A file that changed during its read or could not be read in this
      refresh contributes no hits to this search, even when old pieces of it
      remain in the database.
- [ ] The read tool returns no content when the fingerprint taken before and
      after the read differ; the returned revision always matches the
      returned content.
- [ ] Nothing is written outside `.jarvis.local/index/`.
- [ ] One INFO line per search (with refresh counts and timings) and per
      read, with no content or query text.
- [ ] `[project_files]` keys parsed with defaults; invalid values refused.
- [ ] `PROJECT.md` records the index, its freshness limit, the pieces, the
      labels, the query and order rules, the tools and the access rule; this
      story's task 9 entry points at this card.
- [ ] Human-run handoff (self-sufficient per CLAUDE.md testing protocol 4):
      on a scratch project with an approved grant, ask Jarvis something
      answered only in a granted file and check the tool calls and the
      answer; ask about an ungranted file and check that it is not reached.
