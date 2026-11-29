import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from _project_support import VALID_ID

from jarvis.project import (
    GrantStore,
    GrantStoreError,
    ProjectError,
    RequestedScope,
    load_grant_store,
    new_record,
    save_grant_store,
    update_grant_store,
)
from jarvis.project.grant_store_lock import exclusive_lock, lock_file_for

OTHER_ID = "fedcba9876543210fedcba9876543210"
APPROVED_AT = "2026-11-29T12:00:00+00:00"


def _record(root: Path, project_id: str = VALID_ID, **scope):
    approved = RequestedScope(**scope) if scope else RequestedScope(("a.md",), ("t",))
    return new_record(project_id, root, approved, APPROVED_AT)


def _stored_document(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_a_missing_file_is_an_empty_store(tmp_path: Path) -> None:
    assert load_grant_store(tmp_path / "project_grants.json") == GrantStore()


def test_a_saved_store_survives_a_reload(tmp_path: Path) -> None:
    path = tmp_path / "project_grants.json"
    first = _record(tmp_path / "one")
    second = _record(tmp_path / "two", OTHER_ID, read=("x/**",), tools=())
    store = GrantStore().with_record(first).with_record(second)

    save_grant_store(path, store)

    assert load_grant_store(path) == store


def test_the_file_holds_the_record_fields_per_project_id(tmp_path: Path) -> None:
    path = tmp_path / "project_grants.json"
    record = _record(tmp_path / "one")

    save_grant_store(path, GrantStore().with_record(record))

    assert _stored_document(path) == {
        "version": 1,
        "projects": {
            VALID_ID: {
                "root": str(tmp_path / "one"),
                "request_hash": record.request_hash,
                "read": ["a.md"],
                "tools": ["t"],
                "approved_at": APPROVED_AT,
            }
        },
    }


def test_non_ascii_patterns_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "project_grants.json"
    store = GrantStore().with_record(_record(tmp_path / "p", read=("docs/замок.md",)))

    save_grant_store(path, store)

    assert load_grant_store(path) == store


def test_saving_creates_a_missing_directory(tmp_path: Path) -> None:
    path = tmp_path / "home" / "project_grants.json"

    save_grant_store(path, GrantStore())

    assert load_grant_store(path) == GrantStore()


def test_save_replaces_the_file_in_one_step_and_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "project_grants.json"
    replaced: list[tuple[Path, Path]] = []
    real_replace = os.replace

    def spy(source, destination):
        replaced.append((Path(source), Path(destination)))
        real_replace(source, destination)

    monkeypatch.setattr(os, "replace", spy)

    save_grant_store(path, GrantStore().with_record(_record(tmp_path)))

    assert len(replaced) == 1
    temporary, destination = replaced[0]
    assert destination == path
    assert temporary.parent == path.parent
    assert temporary != path
    assert [item.name for item in tmp_path.iterdir()] == [path.name]


def test_a_failed_replace_keeps_the_old_file_and_removes_the_temporary_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "project_grants.json"
    old_store = GrantStore().with_record(_record(tmp_path / "old"))
    save_grant_store(path, old_store)
    before = path.read_bytes()

    def failing_replace(source, destination):
        raise PermissionError("locked")

    monkeypatch.setattr(os, "replace", failing_replace)

    with pytest.raises(GrantStoreError, match="project_grants.json.*cannot be written"):
        save_grant_store(path, GrantStore())

    assert path.read_bytes() == before
    assert [item.name for item in tmp_path.iterdir()] == [path.name]


def test_update_applies_the_change_to_what_is_in_the_file_now(
    tmp_path: Path,
) -> None:
    path = tmp_path / "project_grants.json"
    save_grant_store(path, GrantStore().with_record(_record(tmp_path / "one")))
    other = _record(tmp_path / "two", OTHER_ID)

    result = update_grant_store(path, lambda store: store.with_record(other))

    assert load_grant_store(path) == result
    assert set(result.records) == {VALID_ID, OTHER_ID}


def test_without_removes_only_that_project() -> None:
    store = (
        GrantStore()
        .with_record(_record(Path("/one")))
        .with_record(_record(Path("/two"), OTHER_ID))
    )

    assert set(store.without(VALID_ID).records) == {OTHER_ID}
    assert store.without("0" * 32) == store


@pytest.mark.parametrize(
    "content",
    [
        "",
        "not json",
        "[]",
        '{"version": 1}',
        '{"version": 1, "projects": [], "extra": 1}',
        '{"version": 2, "projects": {}}',
        '{"version": 1, "projects": []}',
    ],
)
def test_an_invalid_document_is_an_error_naming_the_file(
    tmp_path: Path, content: str
) -> None:
    path = tmp_path / "project_grants.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(GrantStoreError, match="project_grants.json: invalid"):
        load_grant_store(path)


def _document_with(**changes) -> str:
    record = {
        "root": str(Path.cwd()),
        "request_hash": new_record(
            VALID_ID, Path.cwd(), RequestedScope(("a.md",), ("t",)), APPROVED_AT
        ).request_hash,
        "read": ["a.md"],
        "tools": ["t"],
        "approved_at": APPROVED_AT,
    }
    record.update(changes)
    return json.dumps({"version": 1, "projects": {VALID_ID: record}})


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"root": "relative/path"}, "'root' must be an absolute path"),
        ({"root": 5}, "'root' must be an absolute path"),
        ({"request_hash": "abc"}, "'request_hash' must be 64 lowercase hex"),
        ({"request_hash": "0" * 64}, "does not match the approved"),
        ({"read": ["b.md"]}, "does not match the approved"),
        ({"read": ["../x"]}, "must not have a '..' segment"),
        ({"read": "a.md"}, "'read' must be a list"),
        ({"read": [5]}, "must be a string"),
        ({"tools": ["bad name"]}, "must contain only the characters"),
        ({"approved_at": "yesterday"}, "'approved_at' must be an ISO 8601 time"),
        ({"approved_at": 5}, "'approved_at' must be an ISO 8601 time"),
    ],
)
def test_an_invalid_record_is_an_error_naming_the_file_and_the_problem(
    tmp_path: Path, changes: dict, problem: str
) -> None:
    path = tmp_path / "project_grants.json"
    path.write_text(_document_with(**changes), encoding="utf-8")

    with pytest.raises(GrantStoreError, match=problem) as raised:
        load_grant_store(path)

    assert "project_grants.json" in str(raised.value)
    assert VALID_ID in str(raised.value)


def test_a_record_with_a_bad_project_id_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "project_grants.json"
    path.write_text(_document_with().replace(VALID_ID, "not-an-id"), encoding="utf-8")

    with pytest.raises(GrantStoreError, match="'not-an-id'.*32 lowercase hex"):
        load_grant_store(path)


def test_a_record_with_extra_or_missing_keys_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "project_grants.json"
    text = _document_with().replace('"tools": ["t"],', '"tools": ["t"], "extra": 1,')
    path.write_text(text, encoding="utf-8")

    with pytest.raises(GrantStoreError, match="expected exactly the keys"):
        load_grant_store(path)


def test_an_unsorted_approved_list_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "project_grants.json"
    path.write_text(_document_with(read=["b.md", "a.md"]), encoding="utf-8")

    with pytest.raises(GrantStoreError, match="must be sorted and without repeats"):
        load_grant_store(path)


def test_a_file_that_is_not_utf8_is_an_error_naming_the_file(tmp_path: Path) -> None:
    path = tmp_path / "project_grants.json"
    path.write_bytes(b"\xff\xfe\x00")

    with pytest.raises(GrantStoreError, match="project_grants.json: cannot be read"):
        load_grant_store(path)


def test_a_directory_in_place_of_the_file_is_an_error_naming_it(
    tmp_path: Path,
) -> None:
    path = tmp_path / "project_grants.json"
    path.mkdir()

    with pytest.raises(GrantStoreError, match="project_grants.json: cannot be read"):
        load_grant_store(path)


def test_an_invalid_store_is_never_replaced_by_an_update(tmp_path: Path) -> None:
    path = tmp_path / "project_grants.json"
    path.write_text("not json", encoding="utf-8")

    with pytest.raises(ProjectError):
        update_grant_store(path, lambda store: store.with_record(_record(tmp_path)))

    assert path.read_text(encoding="utf-8") == "not json"


def _run_in_thread(target) -> threading.Thread:
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread


def test_a_revoke_during_a_grant_cannot_be_overwritten_by_the_grants_stale_copy(
    tmp_path: Path,
) -> None:
    path = tmp_path / "project_grants.json"
    save_grant_store(
        path, GrantStore().with_record(_record(tmp_path / "two", OTHER_ID))
    )
    grant_has_read = threading.Event()
    let_grant_write = threading.Event()
    revoke_done = threading.Event()

    def slow_grant(store: GrantStore) -> GrantStore:
        grant_has_read.set()
        assert let_grant_write.wait(10)
        return store.with_record(_record(tmp_path / "one"))

    def revoke() -> None:
        update_grant_store(path, lambda store: store.without(OTHER_ID))
        revoke_done.set()

    grant = _run_in_thread(lambda: update_grant_store(path, slow_grant))
    assert grant_has_read.wait(10)
    revoker = _run_in_thread(revoke)

    assert not revoke_done.wait(0.5)
    let_grant_write.set()
    grant.join(10)
    revoker.join(10)

    assert revoke_done.is_set()
    assert set(load_grant_store(path).records) == {VALID_ID}


def test_a_writer_that_cannot_get_the_lock_in_time_fails_naming_the_lock_file(
    tmp_path: Path,
) -> None:
    path = tmp_path / "project_grants.json"
    with (
        exclusive_lock(lock_file_for(path)),
        pytest.raises(GrantStoreError, match=r"project_grants\.json\.lock"),
    ):
        update_grant_store(path, lambda store: store, lock_timeout_seconds=0.2)

    assert not path.exists()


def test_the_lock_is_released_after_a_failed_change(tmp_path: Path) -> None:
    path = tmp_path / "project_grants.json"

    def failing(store: GrantStore) -> GrantStore:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        update_grant_store(path, failing)

    update_grant_store(path, lambda store: store, lock_timeout_seconds=0.5)
    assert load_grant_store(path) == GrantStore()


def test_a_leftover_lock_file_does_not_block_a_later_writer(tmp_path: Path) -> None:
    path = tmp_path / "project_grants.json"
    lock_file_for(path).write_bytes(b"")

    update_grant_store(path, lambda store: store, lock_timeout_seconds=0.5)

    assert load_grant_store(path) == GrantStore()


def test_a_process_that_dies_holding_the_lock_does_not_block_later_writers(
    tmp_path: Path,
) -> None:
    path = tmp_path / "project_grants.json"
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys, time\n"
            "from pathlib import Path\n"
            "from jarvis.project.grant_store_lock import exclusive_lock\n"
            "with exclusive_lock(Path(sys.argv[1])):\n"
            "    print('held', flush=True)\n"
            "    time.sleep(60)\n",
            str(lock_file_for(path)),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "held"
        with pytest.raises(GrantStoreError, match="lock"):
            update_grant_store(path, lambda store: store, lock_timeout_seconds=0.2)
        holder.kill()
        holder.wait(10)

        update_grant_store(path, lambda store: store, lock_timeout_seconds=5)
    finally:
        holder.kill()
        holder.stdout.close()
