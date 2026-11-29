import pytest

from jarvis.project.deny_list import is_always_denied


@pytest.mark.parametrize(
    "path",
    [
        ".jarvis.local/project.toml",
        ".jarvis.local/notes/a.md",
        ".git/config",
        ".git/hooks/pre-commit",
        ".git",
        ".GIT/config",
        ".Jarvis.Local/project.toml",
        "vendor/lib/.git/config",
        "sub/.jarvis.local/project.toml",
        ".env",
        ".env.local",
        ".ENV",
        "config/.env.production",
        "server.pem",
        "SERVER.PEM",
        "keys/private.key",
        "id_rsa",
        "id_rsa.pub",
        "ssh/ID_RSA_work",
        "cert.pfx",
    ],
)
def test_secret_like_paths_are_always_denied(path: str) -> None:
    assert is_always_denied(path)


@pytest.mark.parametrize(
    "path",
    [
        "README.md",
        "src/main.py",
        ".github/workflows/ci.yml",
        ".gitignore",
        ".gitattributes",
        ".jarvis.local.tmp-1/a.md",
        "environment.md",
        "docs/env.md",
        "key.txt",
        "keyboard.py",
        "pem.md",
        "my.pem.txt",
        "id_ed25519",
        ".env/lib/module.py",
    ],
)
def test_ordinary_paths_are_not_denied(path: str) -> None:
    assert not is_always_denied(path)
