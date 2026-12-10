import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/python/set-psr-remote"


@pytest.mark.parametrize("forgejo_actions", ["true", "false", "1", "0", ""])
def test_forgejo_remote(tmp_path: Path, forgejo_actions: str) -> None:
    config = tmp_path / "pyproject.toml"
    config.write_text('[tool.semantic_release.remote]\ntype = "github"\n')
    env = os.environ.copy()
    env.update(
        FORGEJO_ACTIONS=forgejo_actions,
        GITHUB_ACTIONS="true",
        PSR_REMOTE_DOMAIN="git.example.com",
    )

    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(config)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    remote = tomllib.loads(config.read_text())["tool"]["semantic_release"]["remote"]
    assert remote == {"type": "gitea", "domain": "git.example.com"}


def test_github_remote_when_forgejo_is_unset(tmp_path: Path) -> None:
    config = tmp_path / "pyproject.toml"
    config.write_text('[tool.semantic_release.remote]\ntype = "gitea"\n')
    env = os.environ.copy()
    env.pop("FORGEJO_ACTIONS", None)
    env["GITHUB_ACTIONS"] = "true"

    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(config)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    remote = tomllib.loads(config.read_text())["tool"]["semantic_release"]["remote"]
    assert remote == {"type": "github", "domain": "github.com"}


def test_forgejo_requires_domain(tmp_path: Path) -> None:
    config = tmp_path / "pyproject.toml"
    original = '[tool.semantic_release.remote]\ntype = "github"\n'
    config.write_text(original)
    env = os.environ.copy()
    env.update(FORGEJO_ACTIONS="1", GITHUB_ACTIONS="true")
    env.pop("PSR_REMOTE_DOMAIN", None)

    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(config)],
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "PSR_REMOTE_DOMAIN is not set" in result.stderr
    assert config.read_text() == original
