"""FEAT-939 (TASK-5878): a leading ``~`` must not escape ``sandbox_dir``.

``/bin/sh`` expands ``~`` before the command runs, so ``CommandSanitizer`` must check the
expanded path, deny ``~`` forms it cannot resolve, and still allow ``~/...`` paths that land
inside the sandbox. Regression for ``issue:6f200c0c9ee8``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List

import pytest

from parrot.security.command_sanitizer import (
    CommandSanitizer,
    CommandVerdict,
    SecurityPolicy,
    ValidationResult,
)

PolicyFactory = Callable[..., SecurityPolicy]


@pytest.fixture(params=[SecurityPolicy.moderate, SecurityPolicy.permissive], ids=["moderate", "permissive"])
def policy_factory(request: pytest.FixtureRequest) -> PolicyFactory:
    """Return each policy level that allows ``cat`` / ``ls`` / ``cp``."""
    return request.param


@pytest.fixture
def fake_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point ``HOME`` at a temporary directory that holds the sandbox as ``work/``."""
    home = tmp_path / "home"
    (home / "work").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    return home


@pytest.fixture
def sanitizer(policy_factory: PolicyFactory, fake_home: Path) -> CommandSanitizer:
    """Build a sanitizer whose sandbox lives under the (fake) home directory."""
    return CommandSanitizer(policy_factory(sandbox_dir=str(fake_home / "work")))


def _sandbox_reasons(result: ValidationResult) -> List[str]:
    """Return the reasons produced by the path-sandbox layer."""
    return [r for r in result.reasons if "sandbox" in r or "home-relative" in r]


@pytest.mark.parametrize(
    "command",
    ["cat ~/.bashrc", "cat ~/.ssh/known_hosts", "cat ~", "ls ~", "cp ~/x ./"],
)
def test_tilde_paths_outside_sandbox_denied(sanitizer: CommandSanitizer, command: str) -> None:
    """Home-relative paths that expand outside the sandbox are denied."""
    result = sanitizer.validate(command)
    assert result.verdict is CommandVerdict.DENIED
    assert any("resolves outside sandbox" in r for r in result.reasons)


def test_tilde_other_user_home_denied(sanitizer: CommandSanitizer) -> None:
    """``~root/x`` expands to another user's home, outside the sandbox."""
    result = sanitizer.validate("cat ~root/x")
    assert result.verdict is CommandVerdict.DENIED


@pytest.mark.parametrize("command", ["cat ~nosuchuser-feat939/x", "cat ~+/x", "cat ~-/x"])
def test_unresolvable_tilde_forms_denied(sanitizer: CommandSanitizer, command: str) -> None:
    """A ``~`` form the sanitizer cannot expand is denied, never skipped."""
    result = sanitizer.validate(command)
    assert result.verdict is CommandVerdict.DENIED
    assert any("cannot expand home-relative path" in r for r in result.reasons)


@pytest.mark.parametrize("command", ["cat ~/private://token", "cat ~nosuchuser-feat939://x"])
def test_tilde_with_url_marker_still_checked(sanitizer: CommandSanitizer, command: str) -> None:
    """A ``~`` token containing ``://`` is a path for the shell, not a URL to skip."""
    assert sanitizer.validate(command).verdict is CommandVerdict.DENIED


def test_quoted_tilde_literal_symlink_escape_denied(
    sanitizer: CommandSanitizer, fake_home: Path, tmp_path: Path
) -> None:
    """A quoted ``'~/...'`` stays literal in the shell, so its literal reading is checked too.

    ``<sandbox>/~/work`` is a symlink that leaves the sandbox: the expanded reading
    (``$HOME/work/notes.txt``) is inside, the literal one the shell would open is not.
    """
    outside = tmp_path / "outside"
    outside.mkdir()
    literal_tilde_dir = fake_home / "work" / "~"
    literal_tilde_dir.mkdir()
    (literal_tilde_dir / "work").symlink_to(outside, target_is_directory=True)
    result = sanitizer.validate("cat '~/work/notes.txt'")
    assert result.verdict is CommandVerdict.DENIED
    assert any("resolves outside sandbox" in r for r in result.reasons)


def test_tilde_path_inside_sandbox_allowed(sanitizer: CommandSanitizer) -> None:
    """``~/work/...`` expands inside the sandbox and stays allowed."""
    result = sanitizer.validate("cat ~/work/notes.txt")
    assert result.verdict is CommandVerdict.ALLOWED
    assert not _sandbox_reasons(result)


def test_validate_path_expands_tilde(sanitizer: CommandSanitizer) -> None:
    """``validate_path`` applies the same expansion."""
    assert sanitizer.validate_path("~/.ssh/id_rsa").is_denied
    assert sanitizer.validate_path("~/work/a.txt").is_allowed


def test_non_tilde_tokens_unchanged(sanitizer: CommandSanitizer) -> None:
    """Tokens without a leading ``~`` keep their previous verdicts."""
    assert sanitizer.validate("cat ./ok.txt").verdict is CommandVerdict.ALLOWED
    assert sanitizer.validate("cat notes.txt").verdict is CommandVerdict.ALLOWED
    assert sanitizer.validate("cat /opt/x").is_denied
