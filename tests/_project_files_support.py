"""Shared builders for the project file index tests: a project directory, a
grant over it, and a morphology that needs no dictionary."""

from pathlib import Path

from _project_support import VALID_ID, write_project

from jarvis.core.config import ProjectFilesSettings
from jarvis.project import EffectiveGrant, GrantState, RequestedScope
from jarvis.project_files.search import ProjectFileSearch


class PlainForms:
    """Every word is its own only form."""

    def forms(self, token: str) -> tuple[str, ...]:
        return (token.casefold(),)


def make_project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    write_project(root)
    return root.resolve()


def approved_grant(root: Path, *patterns: str) -> EffectiveGrant:
    scope = RequestedScope(read=tuple(sorted(patterns or ("**",))))
    return EffectiveGrant(GrantState.APPROVED, VALID_ID, root, approved=scope)


def write_text(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")
    return path


def make_search(settings: ProjectFilesSettings | None = None) -> ProjectFileSearch:
    return ProjectFileSearch(settings or ProjectFilesSettings(), PlainForms())


def search_paths(search: ProjectFileSearch, grant: EffectiveGrant, query: str):
    return [hit.path for hit in search.search(grant, query).hits]
