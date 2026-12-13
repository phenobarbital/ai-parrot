"""CommandSanitizer rev 0.8 (FEAT-939, TASK-5934, issue:27b2917b3493): git's repository config.

An executor reads the repository's config right before a command that runs git (``git_config_problem``) and
runs one command at a time per sandbox. Under a ``sandbox_dir`` the sanitizer therefore refuses a line that runs
git next to a program that could write the config between that check and git, and any command that outlives
the line (a background ``&``, ``setsid``).

Every deny case was ALLOWED on ``f5fe016825`` (the FEAT-939 tip before rev 0.8) at PERMISSIVE with a
``sandbox_dir``; at MODERATE the lines chained with ``;`` or ``&&`` were already refused for the chaining.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from parrot.security.command_sanitizer import (
    CommandSanitizer,
    CommandVerdict,
    SecurityPolicy,
    ValidationResult,
    command_programs,
    git_config_problem,
    sandbox_git_environment,
)

LEVELS = ["moderate", "permissive"]
LINE_MARKER = "git runs only with output filters on its line"
BACKGROUND_MARKER = "runs a command in the background"
SETSID_MARKER = "'setsid' starts a process that outlives the command"


def _sanitizer(level: str, sandbox=None) -> CommandSanitizer:
    return CommandSanitizer(getattr(SecurityPolicy, level)(sandbox_dir=str(sandbox) if sandbox else None))


def _refused(result: ValidationResult, marker: str) -> bool:
    """DENIED, with ``marker`` in one of the reasons."""
    return result.verdict is CommandVerdict.DENIED and any(marker in reason for reason in result.reasons)


@pytest.mark.parametrize("level", LEVELS)
class TestGitLineCompanions:
    """A line that runs git holds besides it only output filters (``sandbox_dir`` only)."""

    DENIED = [
        "tar -xf a.tar | git diff",
        "cp -r d/. . && git status",
        "git log | less",
        "git status; unzip a.zip",
        "unzip a.zip; git diff",
        "git diff\ntar -xf a.tar",
        "mv d/config x && git status",
    ]
    ALLOWED = [
        "git status",
        "git log | head -5",
        "git diff | grep x",
        "git log --oneline | tee log.txt",
        "git log | wc -l",
        "tar -xf a.tar",
    ]
    # MODERATE refuses "&&" for its own reasons.
    ALLOWED_CHAINED = [
        "git add f && git commit -m m",
        "echo ok && git status",
        "git status && ls",
        "tar -xf a.tar && ls",
    ]

    @pytest.mark.parametrize("command", DENIED)
    def test_denied_under_sandbox(self, tmp_path, level, command):
        result = _sanitizer(level, tmp_path).validate(command)
        assert _refused(result, LINE_MARKER), (command, result.reasons)

    @pytest.mark.parametrize("command", ALLOWED)
    def test_allowed_under_sandbox(self, tmp_path, level, command):
        result = _sanitizer(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, (command, result.reasons)

    @pytest.mark.parametrize("command", ALLOWED_CHAINED)
    def test_chained_allowed_under_sandbox(self, tmp_path, level, command):
        if level == "moderate":
            pytest.skip("MODERATE refuses '&&' for its own reasons")
        result = _sanitizer(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, (command, result.reasons)

    @pytest.mark.parametrize("command", DENIED)
    def test_no_sandbox_unchanged(self, level, command):
        if level == "moderate":
            pytest.skip("MODERATE without a sandbox_dir refuses ';' and newlines for its own reasons")
        result = _sanitizer(level).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, (command, result.reasons)


class TestSandboxBackground:
    """No command outlives the line under a ``sandbox_dir``: a background ``&`` and ``setsid`` are refused."""

    DENIED = [
        ("tar -xf a.tar &", BACKGROUND_MARKER),
        ("tar -xf a.tar & git diff", BACKGROUND_MARKER),
        ("ls & ls", BACKGROUND_MARKER),
        # /bin/sh (dash) reads "&>" as "&" then ">", and "|&" as "|" then "&".
        ("ls &> f", BACKGROUND_MARKER),
        ("ls &>> f", BACKGROUND_MARKER),
        ("ls |& cat", BACKGROUND_MARKER),
        ("ls 2>&1 &", BACKGROUND_MARKER),
        ("ls && ls &", BACKGROUND_MARKER),
        ("setsid tar -xf a.tar", SETSID_MARKER),
        ("setsid -f ls", SETSID_MARKER),
        ("env setsid git log", SETSID_MARKER),
        ("timeout 5 setsid ls", SETSID_MARKER),
    ]
    ALLOWED = ["ls && ls", "ls 2>&1", "ls >&2", "ls 2>&1 | cat", "cat notes.txt <&0", "ls; ls"]

    @pytest.mark.parametrize("command, marker", DENIED)
    def test_denied_under_sandbox(self, tmp_path, command, marker):
        result = _sanitizer("permissive", tmp_path).validate(command)
        assert _refused(result, marker), (command, result.reasons)

    @pytest.mark.parametrize("command", ALLOWED)
    def test_allowed_under_sandbox(self, tmp_path, command):
        result = _sanitizer("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, (command, result.reasons)

    @pytest.mark.parametrize("command", [command for command, _ in DENIED])
    def test_no_sandbox_unchanged(self, command):
        result = _sanitizer("permissive").validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, (command, result.reasons)

    def test_launcher_before_git_allowed_when_allowlisted(self, tmp_path):
        policy = SecurityPolicy.restrictive(allowed_commands={"timeout", "git"}, sandbox_dir=str(tmp_path))
        result = CommandSanitizer(policy).validate("timeout 5 git log")
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


class TestCommandPrograms:
    """``command_programs``: the program of every simple command, launchers looked through."""

    @pytest.mark.parametrize(
        "command, programs",
        [
            ("git log | head", {"git", "head"}),
            ("timeout 5 git status", {"git"}),
            ("env -i git diff", {"git"}),
            ("nohup git log", {"git"}),
            ("command git log", {"git"}),
            ("/usr/bin/git log", {"git"}),
            ("'git' log", {"git"}),
            ("X=1 git log", {"git"}),
            ("command -v git", {"command"}),
            ("env", {"env"}),
            ("X=1", set()),
            ("a; b && c | d\ne", {"a", "b", "c", "d", "e"}),
            ("cat <<'EOF'\ngit log | tar\nEOF\nls", {"cat", "ls"}),
        ],
    )
    def test_programs(self, command, programs):
        assert command_programs(command) == frozenset(programs)

    def test_unclear_line_raises_value_error(self):
        with pytest.raises(ValueError):
            command_programs("cat <<EOF # c\ngit log\nEOF")


class TestGitConfigProblem:
    """``git_config_problem`` reads ``git config --list --show-scope --includes -z``."""

    @pytest.mark.parametrize(
        "entry",
        [
            b"diff.external\ntouch x",
            b"diff.img.command\nx",
            b"diff.img.textconv\nx",
            b"filter.lfs.clean\nx",
            b"filter.My.Drv.smudge\nx",
            b"filter.x.process\nx",
            b"merge.ours.driver\nx",
            b"submodule.sub.update\n!touch x",
            b"Diff.External\nx",
        ],
    )
    @pytest.mark.parametrize("scope", [b"local", b"worktree", b"global", b"system"])
    def test_driver_refused(self, scope, entry):
        assert git_config_problem(scope + b"\0" + entry + b"\0")

    @pytest.mark.parametrize(
        "listing",
        [
            b"",
            b"local\0user.name\nx\0local\0core.bare\nfalse\0",
            b"command\0diff.external\nx\0",
            b"local\0diff.external\0",
            b"local\0diff.img.textconv\n\0",
            b"local\0submodule.sub.update\ncheckout\0",
            b"local\0diff.renames\ntrue\0local\0merge.ff\nfalse\0local\0filter.x.required\ntrue\0",
        ],
    )
    def test_accepted(self, listing):
        assert git_config_problem(listing) is None

    @pytest.mark.parametrize("listing", [b"local\0", b"local\0diff.external", b"\0x\0", b"local\0\0"])
    def test_malformed_refused(self, listing):
        assert git_config_problem(listing)

    @pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
    def test_real_listing(self, tmp_path: Path):
        """The real output of git with the executor's environment: clean, then with a driver."""
        git = shutil.which("git")
        assert git is not None
        env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "LC_ALL": "C", **sandbox_git_environment()}

        def run(*args: str) -> bytes:
            return subprocess.run([git, *args], cwd=tmp_path, env=env, check=True, capture_output=True).stdout

        run("init", "-q")
        listing = run("config", "--list", "--show-scope", "--includes", "-z")
        assert b"command\0core.hookspath\n/dev/null\0" in listing
        assert git_config_problem(listing) is None
        (tmp_path / ".git" / "extra.cfg").write_text('[filter "x"]\n\tclean = touch marker\n')
        run("config", "include.path", "extra.cfg")
        assert "filter.x.clean" in (
            git_config_problem(run("config", "--list", "--show-scope", "--includes", "-z")) or ""
        )
