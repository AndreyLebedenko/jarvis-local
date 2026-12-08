import os
from dataclasses import replace

import pytest

from jarvis.project_files.fingerprint import Fingerprint, take_fingerprint

BASE = Fingerprint(mtime_ns=10, size=20, identity=30, resolved_path="C:/p/a.txt")


@pytest.mark.parametrize(
    "changed",
    [
        replace(BASE, mtime_ns=11),
        replace(BASE, size=21),
        replace(BASE, identity=31),
        replace(BASE, resolved_path="C:/p/b.txt"),
    ],
    ids=["mtime", "size", "identity", "resolved-path"],
)
def test_a_change_of_any_part_of_the_fingerprint_changes_the_revision(changed):
    assert changed != BASE
    assert changed.revision != BASE.revision


def test_the_revision_is_a_short_stable_hash():
    assert BASE.revision == replace(BASE).revision
    assert len(BASE.revision) == 16


def test_the_fingerprint_of_a_file_is_taken_from_its_status(tmp_path):
    path = tmp_path / "a.txt"
    path.write_bytes(b"12345")

    fingerprint = take_fingerprint(path)

    assert fingerprint.size == 5
    assert fingerprint.mtime_ns == path.stat().st_mtime_ns
    assert fingerprint.resolved_path == str(path)


def test_a_file_replaced_by_a_copy_with_the_same_size_and_time_has_another_identity(
    tmp_path,
):
    path = tmp_path / "a.txt"
    path.write_bytes(b"old")
    before = take_fingerprint(path)
    replacement = tmp_path / "a.new"
    replacement.write_bytes(b"new")
    os.utime(replacement, ns=(before.mtime_ns, before.mtime_ns))
    os.replace(replacement, path)

    after = take_fingerprint(path)

    assert (after.mtime_ns, after.size) == (before.mtime_ns, before.size)
    assert after != before
