from pathlib import Path

from _project_support import VALID_ID

from jarvis.project import (
    GrantState,
    GrantStore,
    ProjectManifest,
    RequestedScope,
    effective_grant,
    may_use_tool,
    new_record,
)
from jarvis.project.scope_changes import ScopeChanges

APPROVED_AT = "2026-11-29T12:00:00+00:00"
SCOPE = RequestedScope(read=("docs/*.md", "README.md"), tools=("read_history",))


def _manifest(root: Path, scope: RequestedScope = SCOPE) -> ProjectManifest:
    return ProjectManifest(root=root, id=VALID_ID, name="Demo", requested_scope=scope)


def _store_approving(root: Path, scope: RequestedScope = SCOPE) -> GrantStore:
    return GrantStore().with_record(new_record(VALID_ID, root, scope, APPROVED_AT))


def test_a_project_without_a_record_is_not_approved(tmp_path: Path) -> None:
    grant = effective_grant(_manifest(tmp_path), GrantStore())

    assert grant.state is GrantState.NOT_APPROVED
    assert grant.approved == RequestedScope()
    assert not may_use_tool(grant, "read_history")


def test_a_record_of_another_project_does_not_approve_this_one(
    tmp_path: Path,
) -> None:
    other = GrantStore().with_record(new_record("f" * 32, tmp_path, SCOPE, APPROVED_AT))

    assert effective_grant(_manifest(tmp_path), other).state is GrantState.NOT_APPROVED


def test_a_matching_record_is_approved_with_the_approved_scope(tmp_path: Path) -> None:
    grant = effective_grant(_manifest(tmp_path), _store_approving(tmp_path))

    assert grant.state is GrantState.APPROVED
    assert grant.approved == SCOPE
    assert grant.root == tmp_path
    assert grant.project_id == VALID_ID


def test_reordering_the_request_keeps_the_approval(tmp_path: Path) -> None:
    reordered = RequestedScope(
        read=tuple(reversed(SCOPE.read)), tools=tuple(reversed(SCOPE.tools))
    )

    grant = effective_grant(_manifest(tmp_path, reordered), _store_approving(tmp_path))

    assert grant.state is GrantState.APPROVED


def test_an_added_pattern_makes_the_grant_changed_and_names_the_difference(
    tmp_path: Path,
) -> None:
    wider = RequestedScope(read=(*SCOPE.read, "src/**"), tools=SCOPE.tools)

    grant = effective_grant(_manifest(tmp_path, wider), _store_approving(tmp_path))

    assert grant.state is GrantState.CHANGED
    assert grant.changes == ScopeChanges(added_read=("src/**",))
    assert grant.approved == RequestedScope()
    assert grant.approved_root is None


def test_a_removed_pattern_and_a_swapped_tool_are_changes_too(tmp_path: Path) -> None:
    edited = RequestedScope(read=("README.md",), tools=("search_history",))

    grant = effective_grant(_manifest(tmp_path, edited), _store_approving(tmp_path))

    assert grant.state is GrantState.CHANGED
    assert grant.changes == ScopeChanges(
        removed_read=("docs/*.md",),
        added_tools=("search_history",),
        removed_tools=("read_history",),
    )


def test_a_moved_root_makes_the_grant_moved_and_names_both_roots(
    tmp_path: Path,
) -> None:
    old_root = tmp_path / "old"
    new_root = tmp_path / "new"

    grant = effective_grant(_manifest(new_root), _store_approving(old_root))

    assert grant.state is GrantState.MOVED
    assert grant.approved_root == old_root
    assert grant.root == new_root
    assert grant.changes is None
    assert grant.approved == RequestedScope()


def test_a_moved_project_with_a_changed_request_is_moved_and_carries_both_facts(
    tmp_path: Path,
) -> None:
    edited = RequestedScope(read=("other.md",), tools=SCOPE.tools)

    grant = effective_grant(
        _manifest(tmp_path / "new", edited), _store_approving(tmp_path / "old")
    )

    assert grant.state is GrantState.MOVED
    assert grant.approved_root == tmp_path / "old"
    assert grant.changes is not None
    assert not grant.changes.is_empty


def test_only_an_approved_grant_allows_a_tool(tmp_path: Path) -> None:
    approved = effective_grant(_manifest(tmp_path), _store_approving(tmp_path))
    changed = effective_grant(
        _manifest(tmp_path, RequestedScope(tools=("read_history", "x"))),
        _store_approving(tmp_path),
    )
    moved = effective_grant(_manifest(tmp_path / "new"), _store_approving(tmp_path))

    assert may_use_tool(approved, "read_history")
    assert not may_use_tool(changed, "read_history")
    assert not may_use_tool(moved, "read_history")


def test_a_tool_that_is_not_approved_is_refused_even_when_the_grant_is_in_force(
    tmp_path: Path,
) -> None:
    grant = effective_grant(_manifest(tmp_path), _store_approving(tmp_path))

    assert not may_use_tool(grant, "search_history")
    assert not may_use_tool(grant, "READ_HISTORY")
    assert not may_use_tool(grant, "")
