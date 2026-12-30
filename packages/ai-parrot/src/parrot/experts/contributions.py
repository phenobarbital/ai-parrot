"""Expert contribution models and JSON I/O (FEAT-890 M8)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from parrot.sdd.scripts.worktree_environment import _directory_components_valid, research_root


class Finding(BaseModel):
    """One expert finding about a document."""

    id: str
    severity: Literal["info", "minor", "major", "critical"]
    section: str
    statement: str
    evidence: list[str] = Field(default_factory=list)
    status: Literal["pending", "confirm", "reject", "escalate"] = "pending"
    reason: str = ""


class Contribution(BaseModel):
    """The findings one expert produced for one document."""

    expert: str
    tier: str
    doc_path: str
    doc_digest: str
    feature_id: str | None = None
    created_at: str
    knowledge_degraded: bool = False
    stale: bool = False
    findings: list[Finding] = Field(default_factory=list)


def contribution_dir(repo_root: Path, *, feature_id: str | None, doc_slug: str) -> Path:
    """Return the parent of the consultation runs for a feature or, lacking one, a document.

    The parent lives under the research root of the primary checkout, so every linked worktree
    resolves the same one. Nothing is created; each run gets its own directory beneath it.

    Args:
        repo_root: Any directory of the repository, including a linked worktree.
        feature_id: Feature id (``FEAT-NNN``) or ``None``.
        doc_slug: Slug of the document, used when there is no feature id.

    Returns:
        ``.parrot/research/<FEAT>/contributions`` or ``.parrot/research/.contributions/<doc-slug>``.

    Raises:
        ValueError: If a name is not a single path component, or an existing parent is a symlink,
            is not a directory or resolves elsewhere.
    """
    name = feature_id or doc_slug
    if name in {"", ".", ".."} or Path(name).name != name:
        raise ValueError(f"Unsafe contribution path component: {name!r}")
    state = research_root(repo_root)
    parent = state / feature_id / "contributions" if feature_id else state / ".contributions" / doc_slug
    # ``state`` is ``<primary checkout>/.parrot/research``: check every component below the checkout.
    if not _directory_components_valid(state.parents[1], parent, allow_missing=True):
        raise ValueError(f"Redirected or non-directory contribution parent: {parent}")
    return parent


def load_contribution(path: Path) -> Contribution:
    """Load a contribution from a JSON file."""
    return Contribution.model_validate_json(Path(path).read_text(encoding="utf-8"))


def save_contribution(path: Path, c: Contribution) -> None:
    """Write a contribution as JSON, creating parent directories."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(c.model_dump_json(indent=2) + "\n", encoding="utf-8")
