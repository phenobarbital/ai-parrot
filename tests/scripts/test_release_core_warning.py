"""``scripts/release.py`` warns when a satellite ships without an unreleased core."""

from __future__ import annotations

import argparse

import pytest

from scripts import release


def _bump(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, only: list, core_commits: int) -> str:
    """Run a dry-run bump with a fixed core commit count and return its output."""
    monkeypatch.setattr(release, "last_tag", lambda: "1.0.0")
    monkeypatch.setattr(release, "commits_since", lambda tag, path: core_commits)
    release.cmd_bump(argparse.Namespace(only=only, part="patch", dry_run=True))
    return capsys.readouterr().out


def test_satellite_only_release_warns_when_core_moved(monkeypatch, capsys) -> None:
    """Pinning the already released core while core has new commits is called out."""
    out = _bump(monkeypatch, capsys, ["ai-parrot-client-anthropic"], core_commits=3)

    assert "warning: ai-parrot is not being released" in out


@pytest.mark.parametrize(("only", "core_commits"), [(["ai-parrot-client-anthropic"], 0), (["core"], 3)])
def test_no_warning_when_core_is_unchanged_or_released(monkeypatch, capsys, only, core_commits) -> None:
    """No warning when core has nothing new or is part of the release."""
    assert "warning: ai-parrot is not being released" not in _bump(monkeypatch, capsys, only, core_commits)
