"""CommandSanitizer rev 0.7 (FEAT-939): programs, variables and git settings that run a command.

- TASK-5910 (issue:11d7e1d85efa): wget ``--use-askpass``, ``--config`` and ``-e use_askpass=``.
- TASK-5911 (issue:855b5230e161): variables that make a program run a command, at every level.

Every deny case was ALLOWED on ``6fdf16340d``, the FEAT-939 tip before rev 0.7.
"""

from __future__ import annotations

import pytest

from parrot.security.command_sanitizer import (
    CommandSanitizer,
    CommandVerdict,
    SecurityPolicy,
    ValidationResult,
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
