#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["pytest"]
# ///
"""shcompat: check that a shell file runs directly and sources safely in bash and zsh.

version: 0.1.0

usage: shcompat FILE [pytest args...]

examples:
  shcompat ./some-function.sh
  shcompat ./some-function.sh -v
  shcompat ./some-function.sh -k Sourcing
  shcompat ./some-function.sh -m bash
  shcompat ./some-function.sh -m "zsh and not Sourcing"

FILE is the shell script to check. Any arguments after FILE are passed
to pytest, so -v, -k, -m, and -x all work as they normally do.
"""

import dataclasses
import os
import pathlib
import shlex
import shutil
import subprocess
import sys

import pytest

SHELLS = ("bash", "zsh")
TIMEOUT = 10  # seconds before a shell call is killed
TARGET_ENV = "SCRIPT_TEST_TARGET"  # environment variable that carries FILE into pytest

# Commands that turn an option on, and commands that check whether it is on.
# bash and zsh spell these differently, so each shell gets its own pair.
OPTION_CMDS = {
    "bash": ("shopt -s nullglob", "shopt -q nullglob"),
    "zsh": ("setopt nullglob", "[[ -o nullglob ]]"),
}

HELP = __doc__.strip()

STANDALONE_ENV = "SHCOMPAT_STANDALONE"
LOGIN_FLAGS = {"bash": ["-l"], "zsh": ["-l"]}




class ShellMarkers:
    """A pytest plugin that tags each test with the shell it runs under.

    A plugin is an object whose methods pytest calls at fixed points.
    We pass one into pytest.main(), which lets us add markers without
    needing a conftest.py file.
    """

    def pytest_configure(self, config):
        """Register the 'bash' and 'zsh' markers so pytest knows they exist."""
        for name in SHELLS:
            config.addinivalue_line("markers", f"{name}: checks that run under {name}")

    def pytest_collection_modifyitems(self, items):
        """Add a 'bash' or 'zsh' marker to every test parametrized by shell.

        Each test item records the parameter values it was given. For the
        shell fixture, that value is the shell name, so we copy it into a
        marker that `-m` can select on.
        """
        for item in items:
            callspec = getattr(item, "callspec", None)
            shell_name = callspec.params.get("shell") if callspec else None
            if shell_name in SHELLS:
                item.add_marker(getattr(pytest.mark, shell_name))


def _probe_copy(shell, tmp_path, extra):
    """Write a copy of the target file with `extra` appended, and return its path.

    Some behaviors (return, exit) need code the real file doesn't have.
    A temporary copy lets us test them without touching your script.
    """
    path = tmp_path / "probe.sh"
    path.write_text(shell.target.read_text() + "\n" + extra + "\n")
    return path

@dataclasses.dataclass(frozen=True)
class Shell:
    """One shell (bash or zsh) plus the context it runs in.

    A dataclass is a class that mainly stores data. The `@dataclasses.dataclass`
    line writes the usual boilerplate (__init__, __repr__) for us.
    `frozen=True` means the fields cannot be changed after creation.
    """

    name: str
    exe: str
    target: pathlib.Path
    home: pathlib.Path      # $HOME for this shell
    standalone: bool        # True = strict isolated mode, False = dotfiles mode

    @property
    def flags(self):
        """Return the startup flags for this shell and mode.

        Standalone mode skips rc and profile files (bash --norc --noprofile,
        zsh -f). Dotfiles mode runs a login shell (-l) so the real profile
        files load, the same way they do for you.
        """
        if self.standalone:
            return ["--norc", "--noprofile"] if self.name == "bash" else ["-f"]
        return LOGIN_FLAGS[self.name]

    @property
    def env(self):
        """Return the environment variables the shell process will see.

        Standalone mode uses a minimal environment with a temporary HOME, so
        the test can't pick up variables from your session. Dotfiles mode
        passes through everything the caller has.
        """
        if self.standalone:
            return {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "TERM": "dumb"}
        return dict(os.environ)

    def run(self, *args, cwd=None, interactive=False):
        """Run this shell with the given arguments and return the result.

        Each argument is a separate string, for example run("-c", "echo hi").
        `cwd` sets the working directory for the call. `interactive=True` adds
        the -i flag, so the shell behaves as if a user typed the commands.
        The result has .returncode (0 means success), .stdout, and .stderr.
        """
        flags = self.flags + (["-i"] if interactive else [])
        return subprocess.run(
            [self.exe, *flags, *args],
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            check=False,
            cwd=cwd,
            # No input from the terminal, so an interactive shell can't hang
            stdin=subprocess.DEVNULL,
            env=self.env,
        )

    def script(self, text, **kwargs):
        """Run `text` as a shell script passed on the command line with -c.

        Use this when a test needs full control over the code, such as
        wrapping the sourcing in a function. Keyword arguments (cwd,
        interactive) go to run().
        """
        return self.run("-c", text, **kwargs)

    def source(self, body, **kwargs):
        """Source the target file, then run `body` in the same shell session.

        "Sourcing" means loading the file's contents into the current shell,
        the same as typing `source file.sh`. `body` is a string of shell code
        that runs after the file is loaded.
        """
        # shlex.quote handles paths with spaces or special characters
        return self.script(f"source {shlex.quote(str(self.target))}\n{body}", **kwargs)

@pytest.fixture(scope="session")
def standalone():
    return os.environ.get(STANDALONE_ENV) == "1"

@pytest.fixture
def home(standalone, tmp_path):
    # Standalone gets a fresh empty HOME; dotfiles mode uses the real one
    return tmp_path if standalone else pathlib.Path.home()

@pytest.fixture(scope="session")
def target():
    """Provide the path to the file under test.

    A fixture is a function that prepares something for tests. Tests that
    list `target` as an argument receive its return value automatically.
    scope="session" means it runs once for the whole test run.
    """
    return pathlib.Path(os.environ[TARGET_ENV])


@pytest.fixture(params=SHELLS, ids=SHELLS)
def shell(request, target, standalone, home):
    exe = shutil.which(request.param)
    if exe is None:
        pytest.skip(f"{request.param} not installed")
    return Shell(request.param, exe, target, home, standalone)


class TestSyntax:
    """Checks that the file is valid shell code, without running it."""

    def test_parses_without_executing(self, shell):
        """`shell -n file` only reads the file and reports syntax errors."""
        r = subprocess.run(
            [shell.exe, "-n", str(shell.target)],
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
        )
        assert r.returncode == 0, r.stderr


class TestExecution:
    """Checks what happens when the file is run as a program."""

    def test_runs_directly_with_args(self, shell):
        """Running the file with an argument should print a greeting."""
        r = shell.run(str(shell.target), "there")
        assert r.returncode == 0, r.stderr
        assert r.stdout == "hello, there\n"


class TestSourcing:
    """Checks what happens when the file is loaded into another shell."""

    def test_is_silent(self, shell):
        """Sourcing should not print anything or run the main logic."""
        r = shell.source("")
        assert r.returncode == 0, r.stderr
        assert r.stdout == ""

    def test_defines_function(self, shell):
        """After sourcing, `some_function` should exist in the shell."""
        r = shell.source("command -v some_function")
        assert r.returncode == 0, r.stderr
        assert "some_function" in r.stdout

    def test_defined_function_works(self, shell):
        """The function that sourcing created should behave as documented."""
        r = shell.source('some_function "there"')
        assert r.returncode == 0, r.stderr
        assert r.stdout == "hello, there\n"

    def test_does_not_exit_caller(self, shell):
        """A top-level `exit` in the file would close the caller's shell."""
        r = shell.source("echo still-alive")
        assert "still-alive" in r.stdout, r.stderr

    def test_does_not_leak_options(self, shell):
        """Sourcing should leave the caller's shell options unchanged."""
        body = (
            "before=$(set -o)\n"
            f"source {shlex.quote(str(shell.target))}\n"
            "after=$(set -o)\n"
            '[ "$before" = "$after" ] && echo SAME || echo DIFF'
        )
        r = shell.run("-c", body)
        assert r.stdout.strip() == "SAME", r.stdout + r.stderr


class TestInvocationModes:
    """Checks sourcing in interactive and non-interactive shells.

    Non-interactive is the default for `shell -c`. Interactive (`-i`) is what
    you get at a prompt, and some shells change behavior there.
    """

    def test_source_non_interactive_defines_function(self, shell):
        """In a non-interactive shell, sourcing should define a working function."""
        r = shell.source('some_function "there"')
        assert r.stdout == "hello, there\n", r.stderr

    def test_source_interactive_is_silent(self, shell):
        """In an interactive shell, sourcing should still print nothing."""
        r = shell.source("", interactive=True)
        assert r.stdout == "", r.stderr

    def test_source_interactive_defines_function(self, shell):
        """In an interactive shell, the sourced function should work."""
        r = shell.source('some_function "there"', interactive=True)
        assert r.stdout == "hello, there\n", r.stderr


class TestSourcingContext:
    """Checks sourcing from inside other code: a function, another file, or twice."""

    def test_sourced_inside_function(self, shell):
        """Sourcing from within a function should define the function for later use."""
        body = (
            f"wrap() {{\n"
            f"  source {shlex.quote(str(shell.target))}\n"
            f'  some_function "there"\n'
            f"}}\n"
            f"wrap"
        )
        r = shell.script(body)
        assert r.returncode == 0, r.stderr
        assert r.stdout == "hello, there\n"

    def test_sourced_from_another_file(self, shell, tmp_path):
        """A loader file that sources the target should still work when itself sourced."""
        loader = tmp_path / "loader.sh"
        loader.write_text(f"source {shlex.quote(str(shell.target))}\n")
        r = shell.script(f"source {shlex.quote(str(loader))}\nsome_function there")
        assert r.returncode == 0, r.stderr
        assert r.stdout == "hello, there\n"

    def test_source_twice_is_idempotent(self, shell):
        """Sourcing the file twice should be silent both times and not change behavior."""
        r = shell.source(f"source {shlex.quote(str(shell.target))}\nsome_function there")
        assert r.returncode == 0, r.stderr
        assert r.stdout == "hello, there\n"


class TestWorkingDirectory:
    """Checks that relative paths work when the caller is in another directory."""

    def test_execute_with_relative_path(self, shell, tmp_path):
        """Running the file by a relative path from another directory should work."""
        rel = os.path.relpath(shell.target, start=tmp_path)
        r = shell.run(rel, "there", cwd=tmp_path)
        assert r.returncode == 0, r.stderr
        assert r.stdout == "hello, there\n"

    def test_source_with_relative_path(self, shell, tmp_path):
        """Sourcing the file by a relative path from another directory should work."""
        rel = os.path.relpath(shell.target, start=tmp_path)
        r = shell.script(f"source {shlex.quote(rel)}\nsome_function there", cwd=tmp_path)
        assert r.returncode == 0, r.stderr
        assert r.stdout == "hello, there\n"


class TestCallerOptions:
    """Checks that the file behaves under strict options in the caller's shell."""

    def test_errexit_caller_sources_cleanly(self, shell):
        """With `set -e`, sourcing should not stop the caller's script."""
        r = shell.script(
            f"set -e\nsource {shlex.quote(str(shell.target))}\n"
            "some_function there\necho after"
        )
        assert r.returncode == 0, r.stderr
        assert r.stdout == "hello, there\nafter\n"

    def test_nounset_caller_sources_cleanly(self, shell):
        """With `set -u`, referencing unset variables should not break the file."""
        r = shell.script(
            f"set -u\nsource {shlex.quote(str(shell.target))}\nsome_function there"
        )
        assert r.returncode == 0, r.stderr
        assert r.stdout == "hello, there\n"

    def test_pipefail_caller_sources_cleanly(self, shell):
        """With `set -o pipefail`, sourcing and calling should still work."""
        r = shell.script(
            f"set -o pipefail\nsource {shlex.quote(str(shell.target))}\nsome_function there"
        )
        assert r.returncode == 0, r.stderr
        assert r.stdout == "hello, there\n"

    def test_all_strict_options_together(self, shell):
        """With `set -euo pipefail`, the file should source and run cleanly."""
        r = shell.script(
            f"set -euo pipefail\nsource {shlex.quote(str(shell.target))}\n"
            "some_function there\necho after"
        )
        assert r.returncode == 0, r.stderr
        assert r.stdout == "hello, there\nafter\n"


class TestCallerSettings:
    """Checks that sourcing keeps the caller's IFS and shell options as they were."""

    def test_unusual_ifs_still_works(self, shell):
        """With IFS set to ':', the function should still print correctly."""
        r = shell.script(
            f"IFS=:\nsource {shlex.quote(str(shell.target))}\nsome_function there"
        )
        assert r.returncode == 0, r.stderr
        assert r.stdout == "hello, there\n"

    def test_sourcing_preserves_ifs(self, shell):
        """Sourcing should not change the caller's IFS."""
        r = shell.script(
            f"IFS=:\nsource {shlex.quote(str(shell.target))}\nprintf '%s' \"$IFS\""
        )
        assert r.stdout == ":", r.stderr

    def test_sourcing_preserves_shell_option(self, shell):
        """Sourcing should not turn off an option the caller has turned on."""
        set_cmd, check_cmd = OPTION_CMDS[shell.name]
        r = shell.script(
            f"{set_cmd}\nsource {shlex.quote(str(shell.target))}\n"
            f"{check_cmd} && echo on || echo off"
        )
        assert r.stdout.strip() == "on", r.stderr


class TestReturnAndExit:
    """Checks that return and exit behave correctly in sourced and executed contexts.

    The real file uses neither, so these tests run a temporary copy with
    one extra line added at the end.
    """

    def test_return_in_sourced_file_returns_to_caller(self, shell, tmp_path):
        """`return` in a sourced file should end the sourcing, not the caller's shell."""
        probe = _probe_copy(shell, tmp_path, "return 4")
        r = shell.script(f'source {shlex.quote(str(probe))}\necho "status=$?"\necho after')
        assert r.stdout == "status=4\nafter\n", r.stderr

    def test_exit_in_executed_file_sets_status(self, shell, tmp_path):
        """`exit 9` in an executed file should end the program with status 9."""
        probe = _probe_copy(shell, tmp_path, "exit 9")
        r = shell.run(str(probe))
        assert r.returncode == 9, r.stderr
        assert r.stdout == "hello, world\n"


def main():
    """Entry point: check the arguments, then hand the work to pytest.

    This runs when you execute the script directly. It does three things:
    1. Print help if no file was given (or the file argument is empty).
    2. Check that the file exists.
    3. Store the file's path in an environment variable and call pytest.
    The environment variable is needed because pytest imports this file as
    a module, so ordinary Python variables set here wouldn't reach the fixtures.
    """
    # sys.argv[0] is the script name, sys.argv[1] is the first argument
    if len(sys.argv) < 2 or sys.argv[1].strip() == "":
        print(HELP)
        sys.exit(0)

    target = pathlib.Path(sys.argv[1]).resolve()
    if not target.is_file():
        sys.exit(f"shcompat: not a file: {target}")

    os.environ[TARGET_ENV] = str(target)

    # pytest only collects files ending in .py, so point it at this file's real
    # path (symlinks resolved). --rootdir stops a stray pyproject.toml in a
    # parent directory from changing how pytest runs.
    here = pathlib.Path(__file__).resolve()
    sys.exit(pytest.main(
        [
            "-p", "no:cacheprovider",
            "--rootdir", str(here.parent),
            str(here),
            *sys.argv[2:],
        ],
        plugins=[ShellMarkers()],
    ))


if __name__ == "__main__":
    main()