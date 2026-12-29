"""Location of a feature's E2E plan: a tracked contract next to the per-spec task index."""

from __future__ import annotations

from pathlib import Path

E2E_PLAN_DIR = Path("sdd") / "tasks" / "e2e"


def e2e_plan_path(worktree: Path, spec_path: Path | str) -> Path:
    """Return where the E2E plan of ``spec_path`` lives.

    Args:
        worktree: Root of the checkout holding the plan.
        spec_path: The feature's spec (``sdd/specs/<feature-slug>.spec.md``), absolute or relative.

    Returns:
        ``<worktree>/sdd/tasks/e2e/<feature-slug>.md``; the file may not exist.
    """
    slug = Path(spec_path).name.removesuffix(".md").removesuffix(".spec")
    return Path(worktree) / E2E_PLAN_DIR / f"{slug}.md"
