"""The standalone run's project (`--workspace`): validating the argument and
saying what the run knows about the project at start-up. Pure wiring helpers
for jarvis.app; the project itself travels as one ProjectContext handed to
each component, never as process-level state."""

from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING

from jarvis.app_logger import logger
from jarvis.core.config import ProjectFilesSettings
from jarvis.project import ProjectContext, ProjectError
from jarvis.project.startup_report import startup_report
from jarvis.project.workspace import load_workspace
from jarvis.project_files.match_query import WordForms
from jarvis.project_files.reading import ProjectFileReader
from jarvis.project_files.search import ProjectFileSearch
from jarvis.tools.project_access import ProjectToolAccess
from jarvis.tools.project_files import ProjectFileToolProvider

if TYPE_CHECKING:
    from jarvis.app import App

WORKSPACE_STARTUP_FAILED_EXIT_CODE = 6


def workspace_launch_options(args: argparse.Namespace) -> dict[str, ProjectContext]:
    """Empty without --workspace, so every call that existed before the flag
    is made exactly as before. A project that cannot be loaded ends the
    process with one line on stderr naming the path and the problem."""
    if args.workspace is None:
        return {}
    try:
        return {"project": load_workspace(args.workspace)}
    except ProjectError as error:
        print(f"Cannot start with --workspace: {error}", file=sys.stderr)
        raise SystemExit(WORKSPACE_STARTUP_FAILED_EXIT_CODE) from error


def project_options(project: ProjectContext | None) -> dict[str, ProjectContext]:
    return {} if project is None else {"project": project}


def project_file_tool_provider(
    settings: ProjectFilesSettings,
    project_access: ProjectToolAccess,
    morphology: WordForms,
) -> ProjectFileToolProvider:
    """The file tools of a standalone `--workspace` run. They read the grant
    the access holds for the turn, so what a call may reach is what the turn
    was offered."""
    return ProjectFileToolProvider(
        search=ProjectFileSearch(settings, morphology),
        reader=ProjectFileReader(settings),
        grant_source=lambda: project_access.grant,
    )


async def report_project_startup(app: App) -> None:
    """Reads the project's grant once and logs the resolved project and its
    state; a project without an approved grant also gets one warning that
    names the command to approve it."""
    if app.project is None or app.project_access is None:
        return
    reading = await app.project_access.refresh()
    report = startup_report(app.project, reading)
    logger.info(report.summary)
    if report.warning is not None:
        logger.warning(report.warning)
