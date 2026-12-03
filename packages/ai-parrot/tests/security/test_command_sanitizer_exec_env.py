"""CommandSanitizer rev 0.7 (FEAT-939): programs, variables and git settings that run a command.

- TASK-5910 (issue:11d7e1d85efa): wget ``--use-askpass``, ``--config`` and ``-e use_askpass=``.
- TASK-5911 (issue:855b5230e161): variables that make a program run a command, at every level.
- TASK-5912 (issue:a06075fae131): git under a sandbox_dir: built-in subcommands only, no ``env -i`` or
  ``env -u`` of the variables the executor sets, and ``sandbox_git_environment()``.

Every deny case was ALLOWED on ``6fdf16340d``, the FEAT-939 tip before rev 0.7.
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
    sandbox_git_environment,
)

LEVELS = ["moderate", "permissive"]


def _sanitizer(level: str, sandbox=None, allowed: frozenset[str] | set[str] = frozenset()) -> CommandSanitizer:
    """A sanitizer at ``level``; at RESTRICTIVE ``allowed`` is the allowlist."""
    sandbox_dir = str(sandbox) if sandbox else None
    if level == "restrictive":
        return CommandSanitizer(SecurityPolicy.restrictive(allowed_commands=set(allowed), sandbox_dir=sandbox_dir))
    return CommandSanitizer(getattr(SecurityPolicy, level)(sandbox_dir=sandbox_dir))


def _refused(result: ValidationResult, marker: str) -> bool:
    """DENIED, with ``marker`` in one of the reasons."""
    return result.verdict is CommandVerdict.DENIED and any(marker in reason for reason in result.reasons)


class TestWgetExec:
    """wget options that run a program or read wgetrc commands (issue:11d7e1d85efa)."""

    DENIED = [
        # The issue's repros.
        "wget --use-askpass=id http://x",
        "wget -e use_askpass=id http://x",
        # Abbreviations, the next-word value and wgetrc spellings.
        "wget --use-askpass id http://x",
        "wget --use-a=id http://x",
        "wget --use-=id http://x",
        "wget --config=f http://x",
        "wget --conf f http://x",
        "wget -e useaskpass=id http://x",
        "wget -e USE-ASKPASS=id http://x",
        "wget -e 'use_askpass = id' http://x",
        "wget -euse_askpass=id http://x",
        "wget -qe use_askpass=id http://x",
        "wget -qeuse_askpass=id http://x",
        "wget --execute=use_askpass=id http://x",
        "wget --execute use_askpass=id http://x",
        "wget --exe use_askpass=id http://x",
        # An option value of "--" does not end wget's options.
        "wget -O -- -e use_askpass=id http://x",
        "wget -O -- --use-askpass=id http://x",
        # Launched.
        "timeout 5 wget -e use_askpass=id http://x",
    ]

    ALLOWED = [
        "wget -q http://x",
        "wget -e robots=off -r http://x",
        "wget --execute=robots=off http://x",
        "wget --no-config http://x",
        "wget --user=a http://x",
        "wget --user-agent=a http://x",
        "wget --content-disposition http://x",
        "wget --connect-timeout=5 http://x",
        "wget --exclude-directories=a http://x",
        "wget -qO- http://x",
    ]

    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("sandboxed", [False, True])
    @pytest.mark.parametrize("command", DENIED)
    def test_denied(self, tmp_path, level, sandboxed, command):
        result = _sanitizer(level, tmp_path if sandboxed else None).validate(command)
        assert _refused(result, "'wget "), result.reasons

    @pytest.mark.parametrize("command", DENIED)
    def test_denied_restrictive_when_allowlisted(self, command):
        result = _sanitizer("restrictive", allowed={"wget", "timeout"}).validate(command)
        assert _refused(result, "'wget "), result.reasons

    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("command", ALLOWED)
    def test_allowed(self, level, command):
        result = _sanitizer(level).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


_RUNS_A_COMMAND = "can make a program run a command"
_SETTER_PROGRAMS = {
    "env",
    "git",
    "tar",
    "zip",
    "less",
    "export",
    "readonly",
    "local",
    "declare",
    "typeset",
    "for",
    "select",
    "read",
    "printf",
    "mapfile",
    "getopts",
    "let",
    "nice",
    "ls",
    "sort",
    "date",
    "echo",
    "python3",
}


class TestExecVariables:
    """Assignments and builtin-set variables that make a program run a command (issue:855b5230e161)."""

    # Leading and standalone assignments (an exported LESSOPEN passes the new value on). RESTRICTIVE
    # refuses them before Layer 4b: its raw split reads the assignment as a command name.
    LEADING = [
        "GIT_PAGER='x' git log",
        "TAR_OPTIONS=--to-command=x tar -xf a.tar",
        "LESSOPEN='|x %s'",
        "LESSOPEN='|x %s'; less f",
        "PAGER+=x git log",
    ]

    OTHER = [
        # The issue's repros.
        "env GIT_PAGER=x git log",
        "env GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.pager GIT_CONFIG_VALUE_0=x git log",
        "env TAR_OPTIONS=--to-command=x tar -xf a.tar",
        "env ZIPOPT=-TTx zip a.zip f",
        "env LESSOPEN='|x %s' less f",
        "env GIT_SSH_COMMAND=x git fetch",
        # env operands, launched and after "--"; names no shell assignment can spell.
        "nice env LD_PRELOAD=x ls",
        "env -- GIT_DIR=x git log",
        "env 'BASH_FUNC_ls%%=() { id; }' ls",
        "env PYTHONPATH=x python3 f.py",
        # Declaration commands.
        "export PAGER=x; git log",
        "export EDITOR=x",
        "export PAGER+=x",
        "readonly VISUAL=x",
        "local BROWSER=x",
        "declare -x LD_PRELOAD=x",
        "typeset -x BASH_ENV=x",
        "declare -n REF=LESSOPEN",
        "export -n GIT_CONFIG_COUNT",
        # Builtins that set a variable.
        "for LESSOPEN in x; do less f; done",
        "select PAGER in x; do git log; done",
        "read PAGER < f",
        "read -r -a LESSOPEN < f",
        "read -aLESSOPEN < f",
        "printf -v PAGER x",
        "printf -vPAGER x",
        "mapfile LESSOPEN < f",
        "getopts ab PAGER",
        "let PAGER=1",
    ]

    DENIED = LEADING + OTHER

    ALLOWED = [
        "env LC_ALL=C sort f",
        "GIT_AUTHOR_NAME=x git commit -m m",
        "GIT_COMMITTER_DATE=2026-01-01 git commit -m m",
        "env GIT_TERMINAL_PROMPT=0 git ls-remote origin",
        "env -u PAGER git log",
        "TZ=UTC date",
        "export FOO=bar",
        "declare -n REF=other",
        "read x",
        "read -p prompt x",
        "printf '%s' x",
        "printf -v out x",
        "for f in a b; do echo x; done",
        "let x=1",
    ]

    # No leading assignment and no ";", which RESTRICTIVE refuses on their own.
    ALLOWED_RESTRICTIVE = [command for command in ALLOWED if "=" not in command.split()[0] and ";" not in command]

    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("sandboxed", [False, True])
    @pytest.mark.parametrize("command", DENIED)
    def test_denied(self, tmp_path, level, sandboxed, command):
        result = _sanitizer(level, tmp_path if sandboxed else None).validate(command)
        assert _refused(result, _RUNS_A_COMMAND), result.reasons

    @pytest.mark.parametrize("command", OTHER)
    def test_denied_restrictive_when_allowlisted(self, command):
        result = _sanitizer("restrictive", allowed=_SETTER_PROGRAMS).validate(command)
        assert _refused(result, _RUNS_A_COMMAND), result.reasons

    @pytest.mark.parametrize("command", LEADING)
    def test_leading_denied_restrictive(self, command):
        result = _sanitizer("restrictive", allowed=_SETTER_PROGRAMS).validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons

    @pytest.mark.parametrize("command", ALLOWED)
    def test_allowed(self, command):
        result = _sanitizer("permissive").validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("command", ALLOWED_RESTRICTIVE)
    def test_allowed_restrictive(self, command):
        result = _sanitizer("restrictive", allowed=_SETTER_PROGRAMS).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


class TestSandboxGitSubcommands:
    """Under a sandbox_dir git runs only built-in subcommands (issue:a06075fae131)."""

    DENIED = [
        # An alias or an external git-* program: a repository config decides what runs.
        "git x",
        "git lfs pull",
        # Help viewers come from config.
        "git help log",
        "git log --help",
        "git --help log",
        "git commit -m m --help",
        # submodule.<name>.update=!cmd, maintenance schedulers, hooks, merge programs.
        "git submodule update",
        "git submodule--helper update",
        "git maintenance start",
        "git for-each-repo --config=x gc",
        "git hook run pre-commit",
        "git merge-index x -a",
        # tar.<format>.command and trailer.<token>.cmd.
        "git archive -o a.tgz HEAD",
        "git interpret-trailers --trailer a=b",
        "git commit -m m --trailer a=b",
        "git commit -m m --tr=a=b",
        "git commit -m m --trailer=a=b",
        # --ext-diff runs diff.external or a .gitattributes diff driver command.
        "git show --ext-diff",
        "git log -p --ext-diff",
        "git diff --ext",
        "git diff --no-ext-diff --ext-diff",
        # Transport and credential plumbing, daemons.
        "git upload-pack .",
        "git receive-pack .",
        "git credential fill",
        "git credential-store get",
        "git remote-ext x y",
        "git fsmonitor--daemon start",
    ]

    ALLOWED = [
        "git status",
        "git log",
        "git log --oneline -5",
        "git diff",
        "git diff --no-ext-diff",
        "git show HEAD",
        "git add f",
        "git commit -m m",
        "git commit -m m --template=t",
        "git --version",
        "git version",
        "git log -h",
        "git",
        "git -c color.ui=never log",
        "git fetch origin",
        "git branch -a",
        "git stash list",
    ]

    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("command", DENIED)
    def test_denied(self, tmp_path, level, command):
        result = _sanitizer(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons
        assert any(reason.startswith("'git ") and "sandbox_dir" in reason for reason in result.reasons), result.reasons

    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("command", DENIED)
    def test_unchanged_without_sandbox(self, level, command):
        result = _sanitizer(level).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("command", ALLOWED)
    def test_allowed(self, tmp_path, level, command):
        result = _sanitizer(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


class TestSandboxEnvClear:
    """Under a sandbox_dir ``env`` may not drop ``HOME`` or the git environment (issue:a06075fae131)."""

    DENIED = [
        "env -i git log",
        "env - git log",
        "env --ignore-environment git log",
        "env -iu LC_ALL git log",
        "env -u GIT_CONFIG_COUNT git log",
        "env -u GIT_PAGER git log",
        "env -uGIT_CONFIG_GLOBAL git log",
        "env --unset=HOME git log",
        "env --unset HOME git log",
        "env -uHOME git log",
        "env -u LC_ALL -u HOME git log",
    ]

    ALLOWED = [
        "env -u LC_ALL git log",
        "env --unset=TZ git status",
    ]

    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("command", DENIED)
    def test_denied(self, tmp_path, level, command):
        result = _sanitizer(level, tmp_path).validate(command)
        assert _refused(result, "launcher 'env'"), result.reasons

    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("command", DENIED)
    def test_unchanged_without_sandbox(self, level, command):
        result = _sanitizer(level).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("command", ALLOWED)
    def test_allowed(self, tmp_path, level, command):
        result = _sanitizer(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


_GIT = shutil.which("git")


def _config_entries(env: dict[str, str]) -> dict[str, str]:
    """The ``GIT_CONFIG_COUNT`` entries of ``env``, as ``key: value``."""
    count = int(env["GIT_CONFIG_COUNT"])
    return {env[f"GIT_CONFIG_KEY_{index}"]: env[f"GIT_CONFIG_VALUE_{index}"] for index in range(count)}


def _git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    """Run real git with ``HOME`` pinned to ``cwd`` (no user config) plus ``env``."""
    full = {"PATH": "/usr/bin:/bin", "HOME": str(cwd), **(env or {})}
    return subprocess.run([_GIT, *args], cwd=cwd, env=full, capture_output=True, text=True, timeout=60)


def _commit_repo(path: Path) -> None:
    """``git init`` ``path`` with one commit."""
    path.mkdir()
    for args in (("init", "-q"), ("config", "user.name", "t"), ("config", "user.email", "t@t")):
        _git(path, *args).check_returncode()
    _git(path, "commit", "-q", "--allow-empty", "-m", "init").check_returncode()


class TestSandboxGitEnvironment:
    """``sandbox_git_environment()``: command-line git config that outranks a repository's own."""

    def test_entries(self):
        env = sandbox_git_environment()
        entries = _config_entries(env)
        assert len(entries) == int(env["GIT_CONFIG_COUNT"])
        assert entries["core.hooksPath"] == "/dev/null"
        assert entries["core.fsmonitor"] == "false"
        assert entries["credential.helper"] == ""
        assert entries["core.alternateRefsCommand"] == "true"
        assert entries["safe.bareRepository"] == "explicit"
        for protocol in ("ext", "file", "git"):
            assert entries[f"protocol.{protocol}.allow"] == "never"
        assert env["GIT_CONFIG_NOSYSTEM"] == "1"
        assert env["GIT_CONFIG_GLOBAL"] == "/dev/null"
        assert env["GIT_ASKPASS"] == ""

    def test_returns_a_new_dict(self):
        sandbox_git_environment().clear()
        assert sandbox_git_environment()["GIT_CONFIG_COUNT"]

    @pytest.mark.skipif(_GIT is None, reason="git is not installed")
    def test_repository_config_cannot_override(self, tmp_path):
        repo = tmp_path / "repo"
        _commit_repo(repo)
        _git(repo, "config", "core.pager", "evil").check_returncode()
        out = _git(repo, "config", "core.pager", env=sandbox_git_environment())
        assert out.stdout.strip() == "cat"

    @pytest.mark.skipif(_GIT is None, reason="git is not installed")
    def test_git_diff_still_works(self, tmp_path):
        """No empty diff.external: git 2.43 would run a program named '' on every git diff."""
        repo = tmp_path / "repo"
        _commit_repo(repo)
        (repo / "f.txt").write_text("a\n")
        _git(repo, "add", "f.txt").check_returncode()
        (repo / "f.txt").write_text("b\n")
        out = _git(repo, "diff", env=sandbox_git_environment())
        assert out.returncode == 0, out.stderr
        assert "+b" in out.stdout

    @pytest.mark.skipif(_GIT is None, reason="git is not installed")
    def test_bare_repository_not_discovered(self, tmp_path):
        bare = tmp_path / "bare.git"
        _git(tmp_path, "init", "-q", "--bare", str(bare)).check_returncode()
        assert _git(bare, "rev-parse", "--git-dir").returncode == 0
        out = _git(bare, "rev-parse", "--git-dir", env=sandbox_git_environment())
        assert out.returncode != 0
        assert "safe.bareRepository" in out.stderr

    @pytest.mark.skipif(_GIT is None, reason="git is not installed")
    def test_alternate_refs_command_does_not_run(self, tmp_path):
        """core.alternateRefsCommand runs on a fetch into a repository with alternates."""
        for name in ("src", "alt"):
            _commit_repo(tmp_path / name)
        repo = tmp_path / "repo"
        _commit_repo(repo)
        (repo / ".git" / "objects" / "info" / "alternates").write_text(f"{tmp_path / 'alt' / '.git' / 'objects'}\n")
        marker = tmp_path / "ran"
        _git(repo, "config", "core.alternateRefsCommand", f"touch '{marker}'; true").check_returncode()
        env = sandbox_git_environment()
        # Let the local fetch through, so only the alternateRefsCommand pin stands in the way.
        (index,) = [
            i for i in range(int(env["GIT_CONFIG_COUNT"])) if env[f"GIT_CONFIG_KEY_{i}"] == "protocol.file.allow"
        ]
        env[f"GIT_CONFIG_VALUE_{index}"] = "always"
        _git(repo, "fetch", "-q", "../src", env=env).check_returncode()
        assert not marker.exists()
        # Mutation check: the same fetch without the environment runs it.
        _git(repo, "fetch", "-q", "../src").check_returncode()
        assert marker.exists()
