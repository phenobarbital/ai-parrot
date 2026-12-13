"""FEAT-889 M1 — brain scope and registry."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from parrot.memory.dream.scope import (
    TENANTS_DIRNAME,
    WIKI_FILENAME,
    BrainRegistry,
    BrainScope,
    has_legacy_brain,
    scope_dir,
)


@pytest.fixture
def brain_root(tmp_path: Path) -> Path:
    """Return an empty per-agent brain root."""
    return tmp_path / "brains" / "agent-a"


def test_scope_dir_contained(brain_root: Path) -> None:
    """Unsafe, reserved and traversal ids raise; valid ids stay contained."""
    assert scope_dir(brain_root, "acme") == brain_root.resolve() / TENANTS_DIRNAME / "acme"

    for tenant_id in ("../x", "a/b", "", ".hidden", "tenants", "skills"):
        with pytest.raises(ValueError):
            scope_dir(brain_root, tenant_id)

    assert not brain_root.exists()


async def test_registry_isolates_tenants(brain_root: Path) -> None:
    """A page remembered for tenant A is unavailable from tenant B."""
    registry = BrainRegistry(brain_root, "agent-a")
    await registry.get("acme").remember("pgvector JSONB merge rule", title="JSONB")

    assert "pgvector JSONB merge rule" in await registry.get("acme").search("JSONB")
    assert await registry.get("globex").search("JSONB") == ""


def test_registry_known_tenants_survive_restart(brain_root: Path) -> None:
    """A fresh registry discovers valid tenant directories from disk."""
    registry = BrainRegistry(brain_root, "agent-a")
    registry.get("acme")
    registry.get("globex")
    (brain_root / TENANTS_DIRNAME / ".hidden").mkdir()

    restarted = BrainRegistry(brain_root, "agent-a")
    assert restarted.known_tenants() == ["acme", "globex"]


async def test_legacy_brain_ignored(brain_root: Path) -> None:
    """A legacy root-level database is detected but not modified."""
    legacy_path = brain_root / WIKI_FILENAME
    legacy_path.parent.mkdir(parents=True)
    legacy_path.write_bytes(b"legacy-brain")
    legacy_mtime = legacy_path.stat().st_mtime_ns

    registry = BrainRegistry(brain_root, "agent-a")
    await registry.get("acme").remember("scoped knowledge", title="Scoped")

    assert has_legacy_brain(brain_root)
    assert legacy_path.read_bytes() == b"legacy-brain"
    assert legacy_path.stat().st_mtime_ns == legacy_mtime


def test_invalid_tenant_creates_no_directory(brain_root: Path) -> None:
    """Resolving an unsafe tenant creates no tenant directory."""
    registry = BrainRegistry(brain_root, "agent-a")

    with pytest.raises(ValueError):
        registry.get("../escape")

    assert not (brain_root / TENANTS_DIRNAME).exists()


def test_brain_scope_frozen() -> None:
    """BrainScope instances are immutable."""
    scope = BrainScope(tenant_id="tenant", agent_id="agent")

    with pytest.raises(ValidationError):
        scope.tenant_id = "other"
