import argparse
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TextIO

from jarvis.core.config import ConfigError, load_settings
from jarvis.core.runtime_paths import runtime_paths
from jarvis.project.creation import create_project
from jarvis.project.errors import ProjectError
from jarvis.project.grant_commands import (
    EXIT_OK,
    CommandIo,
    run_grant,
    run_revoke,
    run_status,
    utc_now,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m jarvis.project")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create a project in a directory")
    init.add_argument("directory", type=Path)
    init.add_argument("--name", help="display name (default: the directory name)")
    for name, help_text in (
        ("grant", "approve what the project requests, after showing it"),
        ("revoke", "remove the approval of the project"),
        ("status", "show whether the project's request is approved"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("directory", type=Path)
    return parser


def main(
    argv: list[str] | None = None,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    grants_file: Path | None = None,
    now: Callable[[], datetime] = utc_now,
) -> int:
    """grants_file defaults to the project grant store of the app home's
    default config (python -m jarvis.project init needs neither)."""
    arguments = build_parser().parse_args(argv)
    io = CommandIo(stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr)
    if arguments.command == "init":
        return _init(arguments, io)
    try:
        store_path = grants_file or runtime_paths(load_settings()).project_grants_file
    except ConfigError as error:
        return io.fail(f"cannot locate the grant store: {error}")
    if arguments.command == "grant":
        return run_grant(arguments.directory, store_path, io, now)
    if arguments.command == "revoke":
        return run_revoke(arguments.directory, store_path, io)
    return run_status(arguments.directory, store_path, io)


def _init(arguments: argparse.Namespace, io: CommandIo) -> int:
    try:
        manifest = create_project(arguments.directory, arguments.name)
    except ProjectError as error:
        return io.fail(str(error))
    io.say(
        [f"Created project {manifest.root} (name: {manifest.name}, id: {manifest.id})"]
    )
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
