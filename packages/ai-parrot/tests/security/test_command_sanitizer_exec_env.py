"""CommandSanitizer rev 0.7 (FEAT-939): programs, variables and git settings that run a command.

- TASK-5910 (issue:11d7e1d85efa): wget ``--use-askpass``, ``--config`` and ``-e use_askpass=``.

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
