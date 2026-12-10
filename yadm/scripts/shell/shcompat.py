#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = ["pytest", "pytest-xdist"]
# ///
"""shcompat: check that a bash or zsh file can be executed and sourced safely.

usage: shcompat [--standalone] [--spec PATH] FILE [pytest args...]

examples:
  shcompat ./lib.sh
  shcompat ./lib.sh -v -k bash
  shcompat ./lib.sh -k Sourcing
  shcompat ./lib.sh -n 4
  shcompat ./lib.sh --standalone
  shcompat ./lib.sh --spec ./other.toml

Default checks apply to any file: syntax, sourcing silence, caller options
and IFS unchanged, return/exit behavior, and strict caller options.

File-specific checks come from a spec. It is read from FILE.shcompat.toml
next to FILE, or from the path given with --spec. Spec checks are skipped
when there is no spec. Example spec:

  [function]
  name = "greet"
  args = ["there"]
  stdout = "hello, there\\n"

  [execute]
  args = ["--help"]
  output_contains = "Usage"
  status = 0

Select tests by shell or group with -k, for example -k zsh or -k "bash and
Sourcing". Pass -n N to run N tests in parallel.

--standalone runs with a minimal environment, no rc files, and a temporary
HOME. Without it, the file runs as a login shell with your real environment.
"""

import dataclasses
import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tomllib

import pytest  # ty: ignore[import-not-found]

SHELLS = ("bash", "zsh")
TIMEOUT = 10
TARGET_ENV = "SHCOMPAT_TARGET"
STANDALONE_ENV = "SHCOMPAT_STANDALONE"
SPEC_ENV = "SHCOMPAT_SPEC"
SENTINEL = "__SHCOMPAT_OK__"  # printed on success, proves the caller kept running

LOGIN_FLAGS = {"bash": ["-l"], "zsh": ["-l"]}
# Commands that print the shell's options, used to check they don't change
SNAPSHOT_CMD = {"bash": "{ set -o; shopt -p; }", "zsh": "setopt"}
STRICT_PRELUDES = {
    "errexit": "set -e",
    "nounset": "set -u",
    "pipefail": "set -o pipefail",
    "all": "set -euo pipefail",
}

HELP = __doc__.strip()


def _probe_copy(shell, tmp_path, extra):
    """Write a copy of the target with `extra` appended, and return its path.

    Used for return and exit tests, so the real file is never modified.
    """
    path = tmp_path / "probe.sh"
    path.write_text(shell.target.read_text() + "\n" + extra + "\n")
    return path


def _spec_value(spec, section, key, default=None):
    """Return a value from the spec, or skip the test if it isn't there.

    Spec-based tests call this, so they are skipped, not failed, when a file
    has no spec or the spec leaves that check out.
    """
    if spec is None or section not in spec:
        pytest.skip(f"spec has no [{section}] section")
    value = spec[section].get(key, default)
    if value is None:
        pytest.skip(f"spec [{section}] has no '{key}'")
    return value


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
    home: pathlib.Path  # $HOME for this shell
    standalone: bool  # True = strict isolated mode, False = login shell

    @property
    def flags(self):
        """Return the startup flags for this shell and mode.

        Standalone skips rc and profile files. Otherwise the shell runs as a
        login shell (-l), so your real profile files load.
        """
        if self.standalone:
            return ["--norc", "--noprofile"] if self.name == "bash" else ["-f"]
        return LOGIN_FLAGS[self.name]

    @property
    def env(self):
        """Return the environment variables the shell process sees.

        Standalone uses a minimal environment with a temporary HOME. Otherwise
        the caller's environment passes through unchanged.
        """
        if self.standalone:
            return {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "TERM": "dumb"}
        return dict(os.environ)

    def run(self, *args, cwd=None, interactive=False):
        """Run this shell with the given arguments and return the result.

        Each argument is a separate string, for example run("-c", "echo hi").
        `cwd` sets the working directory. `interactive=True` adds -i.
        The result has .returncode, .stdout, and .stderr. A nonzero exit is
        not an error here; tests check .returncode themselves.
        """
        flags = self.flags + (["-i"] if interactive else [])
        return subprocess.run(
            [self.exe, *flags, *args],
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            check=False,
            cwd=cwd,
            # No terminal input, and a new session so an interactive shell
            # can't take over the terminal and get suspended by SIGTTIN
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            env=self.env,
        )

    def script(self, text, **kwargs):
        """Run `text` as a shell script passed on the command line with -c."""
        return self.run("-c", text, **kwargs)

    def source(self, body, **kwargs):
        """Source the target file, then run `body` in the same shell session.

        "Sourcing" means loading the file into the current shell, the same as
        typing `source file.sh`.
        """
        return self.script(f"source {shlex.quote(str(self.target))}\n{body}", **kwargs)


@pytest.fixture(scope="session")
def target():
    """Provide the path to the file under test.

    A fixture is a function that prepares something for tests. A test that
    lists `target` as an argument receives its return value automatically.
    """
    return pathlib.Path(os.environ[TARGET_ENV])


@pytest.fixture(scope="session")
def standalone():
    """Provide True when --standalone was given."""
    return os.environ.get(STANDALONE_ENV) == "1"


@pytest.fixture(scope="session")
def spec():
    """Provide the parsed spec as a dict, or None if there is no spec."""
    path = os.environ.get(SPEC_ENV, "")
    if not path:
        return None
    return tomllib.loads(pathlib.Path(path).read_text())


@pytest.fixture
def home(standalone, tmp_path):
    """Provide a $HOME. Standalone gets an empty temp dir; otherwise the real home."""
    return tmp_path if standalone else pathlib.Path.home()


@pytest.fixture(params=SHELLS, ids=SHELLS)
def shell(request, target, standalone, home):
    """Provide a Shell for each shell in SHELLS.

    `params` runs each test once per shell. `ids` gives readable names such as
    test_is_silent[zsh], which is what -k matches against. A missing shell
    skips its tests instead of failing them.
    """
    exe = shutil.which(request.param)
    if exe is None:
        pytest.skip(f"{request.param} not installed")
    return Shell(request.param, exe, target, home, standalone)


# ---------------------------------------------------------------------------
# Default checks: these apply to any file
# ---------------------------------------------------------------------------


class TestSyntax:
    """Checks that the file parses, without running it."""

    def test_parses_without_executing(self, shell):
        """`shell -n file` reads the file and reports syntax errors only."""
        r = shell.run("-n", str(shell.target))
        assert r.returncode == 0, r.stderr


class TestSourcing:
    """Checks what sourcing does to the caller's shell."""

    def test_source_adds_no_output(self, shell):
        """Sourcing prints nothing extra.

        The comparison is against the same shell with no sourcing, so output
        from your login profile doesn't count as the file's output.
        """
        r = shell.source("")
        baseline = shell.script("")
        assert r.stdout == baseline.stdout, r.stderr

    def test_source_does_not_exit_caller(self, shell):
        """A top-level `exit` in the file would close the caller's shell."""
        r = shell.source(f"echo {SENTINEL}")
        assert SENTINEL in r.stdout, r.stderr

    def test_source_leaves_options_unchanged(self, shell):
        """Sourcing doesn't turn caller shell options on or off."""
        snap = SNAPSHOT_CMD[shell.name]
        r = shell.script(
            f"before=$({snap})\n"
            f"source {shlex.quote(str(shell.target))}\n"
            f"after=$({snap})\n"
            f'[ "$before" = "$after" ] && echo {SENTINEL}'
        )
        assert SENTINEL in r.stdout, r.stderr

    def test_source_leaves_ifs_unchanged(self, shell):
        """Sourcing doesn't change IFS, even when the caller sets an unusual one."""
        r = shell.script(
            f"IFS=:\nsource {shlex.quote(str(shell.target))}\n"
            f'[ "$IFS" = ":" ] && echo {SENTINEL}'
        )
        assert SENTINEL in r.stdout, r.stderr

    def test_source_twice_is_silent(self, shell):
        """Sourcing a second time prints nothing extra."""
        q = shlex.quote(str(shell.target))
        r = shell.script(f"source {q}\nsource {q}\necho {SENTINEL}")
        baseline = shell.script("")
        assert r.stdout == baseline.stdout + SENTINEL + "\n", r.stderr

    def test_source_inside_function(self, shell):
        """Sourcing from inside a function works and returns to the caller."""
        q = shlex.quote(str(shell.target))
        r = shell.script(f"wrap() {{\n  source {q}\n}}\nwrap\necho {SENTINEL}")
        assert SENTINEL in r.stdout, r.stderr

    def test_source_from_another_file(self, shell, tmp_path):
        """A loader file that sources the target still works when sourced itself."""
        loader = tmp_path / "loader.sh"
        loader.write_text(f"source {shlex.quote(str(shell.target))}\n")
        r = shell.script(f"source {shlex.quote(str(loader))}\necho {SENTINEL}")
        assert SENTINEL in r.stdout, r.stderr

    def test_source_by_relative_path_from_other_dir(self, shell, tmp_path):
        """A relative path to the file works from a different working directory."""
        rel = os.path.relpath(shell.target, start=tmp_path)
        r = shell.script(f"source {shlex.quote(rel)}\necho {SENTINEL}", cwd=tmp_path)
        assert SENTINEL in r.stdout, r.stderr

    def test_source_interactive_adds_no_output(self, shell):
        """In an interactive shell, sourcing prints nothing extra."""
        r = shell.source(f"echo {SENTINEL}", interactive=True)
        baseline = shell.script("", interactive=True)
        assert r.stdout == baseline.stdout + SENTINEL + "\n", r.stderr


class TestCallerOptions:
    """Checks that sourcing works under strict options in the caller's shell."""

    @pytest.mark.parametrize(
        "prelude", list(STRICT_PRELUDES.values()), ids=list(STRICT_PRELUDES)
    )
    def test_source_under_strict_options(self, shell, prelude):
        """Sourcing under `set -e`, `set -u`, or pipefail doesn't stop the caller."""
        r = shell.script(
            f"{prelude}\nsource {shlex.quote(str(shell.target))}\necho {SENTINEL}"
        )
        assert SENTINEL in r.stdout, r.stderr


class TestReturnAndExit:
    """Checks return and exit using a probe: a temp copy with one line added."""

    def test_return_in_sourced_file_returns_to_caller(self, shell, tmp_path):
        """`return 4` in a sourced file gives the caller status 4 and keeps it running."""
        probe = _probe_copy(shell, tmp_path, "return 4")
        r = shell.script(
            f'source {shlex.quote(str(probe))}\nrc=$?\necho "rc=$rc"\necho {SENTINEL}'
        )
        assert "rc=4\n" in r.stdout and SENTINEL in r.stdout, r.stderr

    def test_exit_in_executed_file_sets_status(self, shell, tmp_path):
        """`exit 9` in an executed file ends the program with status 9."""
        probe = _probe_copy(shell, tmp_path, "exit 9")
        r = shell.run(str(probe))
        assert r.returncode == 9, r.stderr


# ---------------------------------------------------------------------------
# Spec checks: these only run when a spec provides the values
# ---------------------------------------------------------------------------


class TestSpecFunction:
    """Checks a function named in the spec's [function] section.

    Skipped when the spec has no [function] section.
    """

    def test_function_is_defined(self, shell, spec):
        """After sourcing, the named function exists in the shell."""
        name = _spec_value(spec, "function", "name")
        r = shell.source(f"command -v {shlex.quote(name)}")
        assert r.returncode == 0, r.stderr

    def test_function_output(self, shell, spec):
        """Calling the function with the spec's args prints the spec's stdout."""
        name = _spec_value(spec, "function", "name")
        args = _spec_value(spec, "function", "args", default=[])
        expected = _spec_value(spec, "function", "stdout")
        call = " ".join([shlex.quote(name), *map(shlex.quote, args)])
        r = shell.source(call)
        baseline = shell.script("")
        assert r.stdout == baseline.stdout + expected, r.stderr


class TestSpecExecute:
    """Checks running the file directly, from the spec's [execute] section.

    Skipped when the spec has no [execute] section. Output is checked on
    stdout and stderr together, so a message printed to either stream passes.
    """

    def test_direct_output_contains(self, shell, spec):
        """Running the file prints text that includes the spec's output_contains."""
        needle = _spec_value(spec, "execute", "output_contains")
        args = _spec_value(spec, "execute", "args", default=[])
        r = shell.run(str(shell.target), *args)
        assert needle in r.stdout + r.stderr, r.stderr

    def test_direct_status(self, shell, spec):
        """Running the file exits with the spec's status."""
        status = _spec_value(spec, "execute", "status")
        args = _spec_value(spec, "execute", "args", default=[])
        r = shell.run(str(shell.target), *args)
        assert r.returncode == status, r.stderr


def main():
    """Entry point: parse shcompat's own options, then hand the rest to pytest.

    Steps:
    1. Pull out --standalone and --spec. Everything else goes to pytest.
    2. Print help if no file is given or the file argument is empty.
    3. Check that the file exists, and find its spec if it has one.
    4. Store the settings in environment variables and call pytest.

    Environment variables carry the settings because pytest imports this file
    as a module, so ordinary Python variables set here wouldn't reach the
    fixtures. Shell selection is done with -k, not markers, so the same
    selection works under pytest-xdist workers.
    """
    standalone = False
    spec_arg = None
    rest = []
    args = iter(sys.argv[1:])
    for arg in args:
        if arg == "--standalone":
            standalone = True
        elif arg == "--spec":
            spec_arg = next(args, None)
            if spec_arg is None:
                sys.exit("shcompat: --spec needs a path")
        else:
            rest.append(arg)

    if not rest or rest[0].strip() == "":
        print(HELP)
        sys.exit(0)

    target = pathlib.Path(rest[0]).resolve()
    if not target.is_file():
        sys.exit(f"shcompat: not a file: {target}")

    if spec_arg:
        spec_path = pathlib.Path(spec_arg).resolve()
        if not spec_path.is_file():
            sys.exit(f"shcompat: spec not found: {spec_path}")
    else:
        spec_path = target.with_suffix(".shcompat.toml")
        if not spec_path.is_file():
            spec_path = None

    os.environ[TARGET_ENV] = str(target)
    os.environ[STANDALONE_ENV] = "1" if standalone else "0"
    os.environ[SPEC_ENV] = str(spec_path) if spec_path else ""

    # pytest only collects .py files, so point it at this file's real path.
    # --rootdir stops a stray pyproject.toml above the cwd from changing runs.
    here = pathlib.Path(__file__).resolve()
    pytest_args = [
        "-p",
        "no:cacheprovider",
        "--rootdir",
        str(here.parent),
        str(here),
        *rest[1:],
    ]
    runner = shutil.which("pytest-rs")
    print(f"Using runner: {runner}" if runner else "Using in-process pytest")
    if runner:
        os.execv(runner, [runner, *pytest_args])  # replaces this process
    sys.exit(pytest.main(pytest_args))  # fallback: the shim, in-process


if __name__ == "__main__":
    main()
