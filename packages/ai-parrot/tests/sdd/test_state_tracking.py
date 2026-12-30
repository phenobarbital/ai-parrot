"""Which SDD paths the repository's own .gitignore keeps out of git, and which contracts it must keep in."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from parrot.sdd.e2e_plan import e2e_plan_path

ROOT = Path(__file__).resolve().parents[4]


def _ignored(rel: str) -> bool:
    return subprocess.run(["git", "check-ignore", "-q", "--no-index", rel], cwd=ROOT, check=False).returncode == 0


@pytest.mark.parametrize(
    "rel",
    ["sdd/state/FEAT-1/source.md", "sdd/state/FEAT-1/e2e/latest.json", "sdd/state/.intake/x/intake.json"],
)
def test_research_state_is_ignored(rel: str) -> None:
    """Research and generated evidence never reach a commit."""
    assert _ignored(rel)


@pytest.mark.parametrize(
    "rel",
    ["sdd/state/jira-auto/spec/x.json", "sdd/state/jira-auto-deferred/FEAT-1.json", "sdd/tasks/e2e/x.md"],
)
def test_contracts_are_tracked(rel: str) -> None:
    """Jira intents and E2E plans are read back from git, so a plain ``git add`` must accept them."""
    assert not _ignored(rel)


@pytest.mark.parametrize("spec", ["sdd/specs/my-feature.spec.md", Path("/repo/sdd/specs/my-feature.spec.md")])
def test_e2e_plan_path_uses_the_spec_slug(spec: Path | str) -> None:
    """Relative and absolute specs name the same plan inside the given worktree."""
    assert e2e_plan_path(Path("/wt"), spec) == Path("/wt/sdd/tasks/e2e/my-feature.md")


def test_e2e_plan_path_keeps_dots_in_the_slug() -> None:
    """Only the ``.spec.md`` suffix is dropped."""
    assert e2e_plan_path(Path("/wt"), "sdd/specs/catalog-1.10.spec.md").name == "catalog-1.10.md"


def test_active_tasks_do_not_cite_state() -> None:
    """Active tasks must be readable from a fresh clone."""
    prefix = "sdd/state/" + "FEAT-"
    offenders = [
        path.relative_to(ROOT).as_posix()
        for path in sorted((ROOT / "sdd" / "tasks" / "active").rglob("*.md"))
        if prefix in path.read_text(encoding="utf-8")
    ]
    assert not offenders, offenders
