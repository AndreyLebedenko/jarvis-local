class ProjectError(Exception):
    """A project cannot be created or loaded; the message names the file or
    directory and the problem."""


class GrantStoreError(ProjectError):
    """The grant store file cannot be read, is invalid, or cannot be written;
    the message names the file."""
