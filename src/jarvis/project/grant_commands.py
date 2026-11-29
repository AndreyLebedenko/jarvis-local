"""The grant, revoke and status commands of python -m jarvis.project, with
their input, output and store location passed in so they can run without a
terminal."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from jarvis.project.errors import ProjectError
from jarvis.project.grant_report import (
    escape_lines,
    identity_lines,
    previous_approval_lines,
    request_lines,
    status_lines,
)
from jarvis.project.grant_scan import scan_scope
from jarvis.project.grant_store import new_record
from jarvis.project.grant_store_file import load_grant_store, update_grant_store
from jarvis.project.grants import effective_grant
from jarvis.project.loading import load_project

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_DECLINED = 2

APPROVAL_ANSWER = "yes"
PROMPT = f"Type '{APPROVAL_ANSWER}' to approve this request; anything else cancels: "


@dataclass(frozen=True)
class CommandIo:
    stdin: TextIO
    stdout: TextIO
    stderr: TextIO

    def say(self, lines: list[str]) -> None:
        for line in lines:
            print(line, file=self.stdout)

    def refuse(self, lines: list[str]) -> int:
        for line in lines:
            print(line, file=self.stderr)
        return EXIT_ERROR

    def fail(self, message: str) -> int:
        print(f"error: {message}", file=self.stderr)
        return EXIT_ERROR


def utc_now() -> datetime:
    return datetime.now(UTC)


def run_grant(
    directory: Path,
    grants_file: Path,
    io: CommandIo,
    now: Callable[[], datetime] = utc_now,
) -> int:
    try:
        manifest = load_project(directory)
        store = load_grant_store(grants_file)
        scan = scan_scope(manifest.root, manifest.requested_scope)
    except ProjectError as error:
        return io.fail(str(error))
    io.say([*identity_lines(manifest), *request_lines(manifest.requested_scope, scan)])
    previous = store.get(manifest.id)
    if previous is not None:
        io.say(previous_approval_lines(previous, effective_grant(manifest, store)))
    if scan.escapes:
        return io.refuse(escape_lines(scan))
    if not _approved_by_owner(io):
        io.say(["Not approved, nothing stored."])
        return EXIT_DECLINED
    record = new_record(
        manifest.id,
        manifest.root,
        manifest.requested_scope,
        now().replace(microsecond=0).isoformat(),
    )
    try:
        update_grant_store(grants_file, lambda current: current.with_record(record))
    except ProjectError as error:
        return io.fail(str(error))
    io.say([f"Approved, stored in {grants_file}"])
    return EXIT_OK


def run_revoke(directory: Path, grants_file: Path, io: CommandIo) -> int:
    try:
        manifest = load_project(directory)
        if load_grant_store(grants_file).get(manifest.id) is None:
            io.say([f"No approval was stored for {manifest.name} ({manifest.id})."])
            return EXIT_OK
        update_grant_store(grants_file, lambda current: current.without(manifest.id))
    except ProjectError as error:
        return io.fail(str(error))
    io.say([f"Revoked the approval of {manifest.name} ({manifest.id})."])
    return EXIT_OK


def run_status(directory: Path, grants_file: Path, io: CommandIo) -> int:
    try:
        manifest = load_project(directory)
        store = load_grant_store(grants_file)
    except ProjectError as error:
        return io.fail(str(error))
    grant = effective_grant(manifest, store)
    io.say([*identity_lines(manifest), *status_lines(grant, store.get(manifest.id))])
    return EXIT_OK


def _approved_by_owner(io: CommandIo) -> bool:
    io.stdout.write(PROMPT)
    io.stdout.flush()
    return io.stdin.readline().strip() == APPROVAL_ANSWER
