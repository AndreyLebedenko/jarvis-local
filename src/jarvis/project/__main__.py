import argparse
import sys
from pathlib import Path

from jarvis.project.creation import create_project
from jarvis.project.errors import ProjectError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m jarvis.project")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="create a project in a directory")
    init.add_argument("directory", type=Path)
    init.add_argument("--name", help="display name (default: the directory name)")
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        manifest = create_project(arguments.directory, arguments.name)
    except ProjectError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"Created project {manifest.root} (name: {manifest.name}, id: {manifest.id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
