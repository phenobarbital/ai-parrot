"""Where glossary planes live (FEAT-917)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from parrot.knowledge.wiki.glossary.bank import BANK_NAME  # noqa: F401 — re-exported; bank.py owns the value
from parrot.utils.paths import secure_path, validate_path_segment

#: Deployment layer names (the same values as models.GlossaryLayer minus "repo"); declared locally so this
#: module does not depend on the pydantic models.
DeploymentLayer = Literal["agent_tenant", "agent", "shared_tenant", "shared"]

DB_NAME = "glossary.db"
SHARED_DIRNAME = "_glossary"  # AGENTS_DIR/_glossary
AGENT_DIRNAME = "glossary"  # AGENTS_DIR/{agent_id}/glossary
TENANTS_DIRNAME = "tenants"


def layer_dirs(agents_dir: Path, agent_id: str, tenant: str | None) -> list[tuple[DeploymentLayer, Path]]:
    """Return plane directories in precedence order, highest first.

    ``agent_id`` is trusted configuration and may contain spaces, but it must
    still be a single, non-empty path component. ``tenant`` is request input
    and is validated as an untrusted path segment. Directories are returned
    whether or not they exist.

    Args:
        agents_dir: Root directory holding agent and shared glossary planes.
        agent_id: Configured bot or agent name.
        tenant: Optional request tenant identifier.

    Returns:
        Deployment layers and their canonical directories in precedence order.

    Raises:
        ValueError: If ``agent_id`` or ``tenant`` is unsafe.
    """
    if (
        not isinstance(agent_id, str)
        or not agent_id
        or agent_id in {".", ".."}
        or "/" in agent_id
        or "\\" in agent_id
    ):
        raise ValueError(f"Unsafe agent_id for path construction: {agent_id!r}")

    agents_root = agents_dir.expanduser().resolve()
    agent_root = (agents_root / agent_id).resolve()
    try:
        agent_root.relative_to(agents_root)
    except ValueError as exc:
        raise ValueError(f"Unsafe agent_id for path construction: {agent_id!r}") from exc

    agent_dir = secure_path(agent_root, AGENT_DIRNAME)
    shared_root = (agents_root / SHARED_DIRNAME).resolve()
    try:
        shared_root.relative_to(agents_root)
    except ValueError as exc:
        raise ValueError(f"Shared glossary directory escapes agents_dir: {shared_root}") from exc
    if tenant is None:
        return [("agent", agent_dir), ("shared", shared_root)]

    safe_tenant = validate_path_segment(tenant, name="tenant")
    return [
        ("agent_tenant", secure_path(agent_root, TENANTS_DIRNAME, safe_tenant, AGENT_DIRNAME)),
        ("agent", agent_dir),
        ("shared_tenant", secure_path(shared_root, TENANTS_DIRNAME, safe_tenant)),
        ("shared", shared_root),
    ]
