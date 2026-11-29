# Task: Installer 5 - session project label and project-first search

**Status:** Completed. Implemented and reviewed 2026-11-29 (independent
review: no blockers; follow-up fixes: a locator test above the JSON-array
threshold, a typed error for a session id outside the journal). Pure logic,
no human handoff.
**Story:** `story-installer-and-workspaces.md`, task 5 (decisions 1, 2 and 11).
**Predecessor:** `tasks/done/task-installer-3-project-manifest.md` (stable
32-hex project id).
**Depends on:** task 3. Task 6 (binding) is the first caller that sets a label
in production; this task provides the label and the scoped search it drives.
**Kind:** journal session metadata, one rebuildable projection, retrieval
scope. No project binding and no UI change.

## Summary

A journal session may carry one project id. Search issued from a labelled
session looks at that project's sessions plus unlabelled sessions first; a
session without a label searches exactly as today. Searching the whole journal
stays possible as an explicit choice.

## Why this exists

Story decision 1 keeps one journal; decision 2 makes the project a session
attribute with a coarse prefilter before the existing fine retrieval. Without
the label, task 6 has nowhere to record which project a conversation belongs
to, and search cannot prefer it.

## Current state (verified 2026-11-29 on `main`, commit `26421a2`)

- Session metadata lives in `<journal>/<session>/session.json`
  (`journal/session_metadata.py`). `SessionMetadata.extra` keeps every key the
  current version does not know, and `write_session_metadata` writes them
  back, so an additive key needs no format version bump. Writes are atomic
  (temp file plus `os.replace`).
- Every retrieval leg already honors `HistoryRetrievalQuery.session_ids`
  (`journal/retrieval.py`): lexical through an SQL `IN` filter
  (`journal/corpus.py`), semantic through `_matches_filters` over a full scan
  (`journal/semantic.py`), and the annotation legs.
- Two callers build retrieval queries: automatic retrieval
  (`history/automatic_retrieval.py`, `to_history_retrieval_query`) and the
  model's `search_history` tool (`tools/history.py`), which already narrows to
  the current session in Solo mode. The Journal search box goes through
  `journal/search.py`.
- Sessions start in `JournalRecorder` (`journal/recorder.py`): implicitly on
  the first event, or explicitly as a fork (`continued_from` metadata on the
  first event) or a blank context.
- `JournalStore.list_sessions` reads every event of every session, so it is
  too expensive to call per query.

## Design

- **Label storage.** Key `project` in `session.json`, value the 32-hex id from
  `project.toml`. Absent means unlabelled. Written atomically through the
  existing metadata writer; title and unknown keys are preserved.
- **Who sets it.** The recorder gets an explicit way to start or mark the
  current session with a project id (validated with the task 3 id rule).
  Nothing in production calls it yet; task 6 will.
- **Label index.** A small rebuildable projection maps session id to project
  id, kept in the journal's SQLite projection family and maintained by
  `HistoryProjectionLifecycle` (full rebuild at startup, update when a label
  is written, removal when a session is deleted). Like every projection it is
  disposable and rebuilds from `session.json` files (PROJECT.md, four-layer
  rule). No per-query scan of session directories.
- **Scope rule.** The scope of a search is derived from the current session's
  label, never from process-global state (story decision 11: the project is a
  per-request context):
  - current session labelled P: allowed sessions are those labelled P plus
    unlabelled ones;
  - current session unlabelled, or no current session: no project filter,
    exactly today's behavior;
  - an explicit whole-journal request: no project filter.
  The allowed set is applied through the existing `session_ids` filter, so no
  retrieval leg changes its matching logic. Solo mode stays narrower and wins.
- **Callers.** Automatic retrieval and `search_history` use the scope rule.
  The Journal search box stays whole-journal (decision 1).

## Boundary

In scope: the label key and its validation, the recorder entry point, the
label projection and its lifecycle, the scope rule in both model-facing
search callers, tests, `PROJECT.md` section.

Out of scope:

- Deciding the project of a session from a caller directory or a CLI flag
  (task 6), and the lookup boundary at the app home (story open question 7,
  task 6).
- Any Journal UI change: showing, filtering by, or editing the label.
- Relabelling an existing session (decision 4).
- Grants, notes, index, pronunciation (tasks 4, 8-10).

## Decisions (owner, 2026-11-29)

1. The Journal search box is unchanged: a human search covers the whole
   journal. A project filter in the UI is later work.
2. A fork inherits the source session's label.
3. `search_history` gets an optional argument (for example
   `all_projects: true`) that requests the whole journal; the result says when
   the search was widened.
4. A label is set once, when the session starts (or on its first labelled
   event), and is not changed later in this task.

## Acceptance criteria

- A session can be labelled with a valid project id; `session.json` gains
  `"project": "<id>"` and keeps its title and unknown keys; an invalid id is
  refused.
- The label projection rebuilds from `session.json` files, follows label
  writes and session deletion, and is never consulted by scanning session
  directories per query.
- From a session labelled P, automatic retrieval and `search_history` return
  candidates only from sessions labelled P or unlabelled; from an unlabelled
  session, results are identical to today's. Covered by tests on all legs
  (lexical, semantic, annotation).
- The explicit whole-journal request (decision 3) returns all sessions;
  Solo mode still restricts to the current session.
- A fork of a labelled session carries the same label; the Journal search box
  still searches the whole journal.
- Existing journals without labels behave exactly as before; no migration.
- `python -m pytest`, `ruff check`, `ruff format --check` pass; `PROJECT.md`
  records the label key, the projection, and the scope rule.
