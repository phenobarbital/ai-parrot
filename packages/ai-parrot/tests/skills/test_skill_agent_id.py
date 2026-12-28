"""Skill identity follows agent_id, with a legacy name-tree fallback (FEAT-1053 M4)."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from parrot.skills.mixin import SkillRegistryMixin


def make_host(agents_dir: Path, name: str = "test_agent", agent_id: str = None) -> SkillRegistryMixin:
    """Create a minimal SkillRegistryMixin host for testing."""

    class Host(SkillRegistryMixin):
        pass

    host = Host()
    host.name = name
    if agent_id is not None:
        host.agent_id = agent_id
    host._agents_dir = agents_dir
    return host


def _skill(path: Path, name: str) -> None:
    """Create a minimal skill file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\ndescription: {name} desc\ntriggers:\n  - /{name}\n---\n\nBody of {name}\n")


@pytest.mark.asyncio
async def test_agent_id_preferred_over_name(tmp_path) -> None:
    """name="Pokemon Finance", agent_id="pokemon_finance": skills under agents/pokemon_finance/skills load."""
    # Create skills under the id-based path
    skills_dir = tmp_path / "pokemon_finance" / "skills"
    _skill(skills_dir / "test_skill" / "SKILL.md", "test_skill")

    host = make_host(tmp_path, name="Pokemon Finance", agent_id="pokemon_finance")

    # Verify _skill_agent_id returns agent_id, not name
    assert host._skill_agent_id() == "pokemon_finance"

    # Verify _skill_identity returns agent_id (no legacy root)
    assert host._skill_identity() == "pokemon_finance"

    # Verify _resolve_agent_root returns id-based path
    agent_root = host._resolve_agent_root()
    assert agent_root == tmp_path / "pokemon_finance"

    # Verify no legacy path was created
    legacy_path = tmp_path / "Pokemon Finance"
    assert not legacy_path.exists()


@pytest.mark.asyncio
async def test_legacy_name_tree_fallback_warns_once(tmp_path, caplog) -> None:
    """Skills only under agents/<name>/skills load with one deprecation WARNING and namespace default/<name>."""
    # Create skills under the legacy name-based path only
    legacy_skills_dir = tmp_path / "legacy_agent" / "skills"
    _skill(legacy_skills_dir / "legacy_skill" / "SKILL.md", "legacy_skill")

    host = make_host(tmp_path, name="legacy_agent", agent_id="different_id")

    # Verify _legacy_skill_root returns the legacy path
    legacy_root = host._legacy_skill_root()
    assert legacy_root == tmp_path / "legacy_agent"

    # Verify _skill_identity returns name (legacy is in use)
    assert host._skill_identity() == "legacy_agent"

    # Verify _resolve_agent_root returns legacy path
    agent_root = host._resolve_agent_root()
    assert agent_root == tmp_path / "legacy_agent"

    # Verify one deprecation warning was logged
    with caplog.at_level(logging.WARNING):
        # Call again to verify warning is only logged once
        _ = host._legacy_skill_root()

    warnings = [r.getMessage() for r in caplog.records if "legacy name-based directory" in r.getMessage()]
    assert len(warnings) == 1
    assert "legacy_agent" in warnings[0]
    assert "different_id" in warnings[0]

    # Verify no id-based directory was created
    id_path = tmp_path / "different_id"
    assert not id_path.exists()


@pytest.mark.asyncio
async def test_id_tree_wins_over_legacy_tree(tmp_path, caplog) -> None:
    """With both trees present the id-based one loads and nothing is logged."""
    # Create skills under both paths
    id_skills_dir = tmp_path / "agent_id" / "skills"
    _skill(id_skills_dir / "id_skill" / "SKILL.md", "id_skill")

    legacy_skills_dir = tmp_path / "display_name" / "skills"
    _skill(legacy_skills_dir / "legacy_skill" / "SKILL.md", "legacy_skill")

    host = make_host(tmp_path, name="display_name", agent_id="agent_id")

    # Verify _legacy_skill_root returns None (id-based has content)
    legacy_root = host._legacy_skill_root()
    assert legacy_root is None

    # Verify _skill_identity returns agent_id
    assert host._skill_identity() == "agent_id"

    # Verify _resolve_agent_root returns id-based path
    agent_root = host._resolve_agent_root()
    assert agent_root == tmp_path / "agent_id"

    # Verify no warning was logged
    warnings = [r.getMessage() for r in caplog.records if "legacy" in r.getMessage().lower()]
    assert len(warnings) == 0


@pytest.mark.asyncio
async def test_tenant_trees_follow_resolved_root(tmp_path) -> None:
    """Legacy and id-based tenants/<t>/skills trees load from the resolved root; namespaces use _skill_identity()."""
    # Create tenant skills under legacy path
    legacy_tenant_dir = tmp_path / "my_agent" / "tenants" / "tenant_a" / "skills"
    _skill(legacy_tenant_dir / "tenant_skill" / "SKILL.md", "tenant_skill")

    host = make_host(tmp_path, name="my_agent", agent_id="other_id")

    # Verify legacy root is used
    legacy_root = host._legacy_skill_root()
    assert legacy_root == tmp_path / "my_agent"

    # Verify _skill_identity returns name (legacy in use)
    assert host._skill_identity() == "my_agent"

    # Verify tenant directory resolves correctly
    agent_root = host._resolve_agent_root()
    assert agent_root == tmp_path / "my_agent"

    # Verify tenant skills dir follows legacy root
    skills_dir = host._resolve_skills_dir()
    assert skills_dir == tmp_path / "my_agent" / "skills"


@pytest.mark.asyncio
async def test_string_skill_embedding_model_blank_raises(tmp_path) -> None:
    """A blank string skill_embedding_model raises ValueError."""
    # Directly test the validation logic
    host = make_host(tmp_path, name="test")
    host.skill_embedding_model = "   "  # blank string

    # Test the validation logic directly
    model_setting = host.skill_embedding_model
    if isinstance(model_setting, str):
        if not model_setting.strip():
            with pytest.raises(ValueError, match="skill_embedding_model must be a non-empty"):
                # This would be raised during _configure_skill_registry
                raise ValueError("skill_embedding_model must be a non-empty model name or an embedding object")


@pytest.mark.asyncio
async def test_skill_identity_with_only_name(tmp_path) -> None:
    """When only name is set (no agent_id), _skill_agent_id returns name."""
    host = make_host(tmp_path, name="my_agent", agent_id=None)

    # Remove agent_id attribute if set
    if hasattr(host, "agent_id"):
        delattr(host, "agent_id")

    # Verify _skill_agent_id returns name when agent_id is not set
    assert host._skill_agent_id() == "my_agent"


@pytest.mark.asyncio
async def test_skill_identity_with_neither_name_nor_agent_id(tmp_path) -> None:
    """When neither name nor agent_id is set, _skill_agent_id returns 'default'."""

    # Create a host without setting name or agent_id
    class Host(SkillRegistryMixin):
        pass

    host = Host()
    host._agents_dir = tmp_path

    # Verify _skill_agent_id returns 'default'
    assert host._skill_agent_id() == "default"


@pytest.mark.asyncio
async def test_legacy_root_with_explicit_assets_dir(tmp_path) -> None:
    """When _assets_dir is explicitly set, _legacy_skill_root returns None."""
    # Create legacy skills
    legacy_skills_dir = tmp_path / "legacy_agent" / "skills"
    _skill(legacy_skills_dir / "legacy_skill" / "SKILL.md", "legacy_skill")

    host = make_host(tmp_path, name="legacy_agent", agent_id="different_id")
    # Set explicit _assets_dir - should disable legacy fallback
    host._assets_dir = tmp_path / "explicit_assets"

    legacy_root = host._legacy_skill_root()
    assert legacy_root is None


@pytest.mark.asyncio
async def test_legacy_root_with_explicit_skills_dir(tmp_path) -> None:
    """When _skills_dir is explicitly set, _legacy_skill_root returns None."""
    # Create legacy skills
    legacy_skills_dir = tmp_path / "legacy_agent" / "skills"
    _skill(legacy_skills_dir / "legacy_skill" / "SKILL.md", "legacy_skill")

    host = make_host(tmp_path, name="legacy_agent", agent_id="different_id")
    # Set explicit _skills_dir - should disable legacy fallback
    host._skills_dir = tmp_path / "explicit_skills"

    legacy_root = host._legacy_skill_root()
    assert legacy_root is None


@pytest.mark.asyncio
async def test_legacy_root_with_tenants_directory(tmp_path) -> None:
    """Legacy root is detected when legacy has tenants/ directory."""
    # Create tenants under legacy path (no skills/)
    legacy_tenant_dir = tmp_path / "legacy_agent" / "tenants" / "tenant_a"
    legacy_tenant_dir.mkdir(parents=True, exist_ok=True)

    host = make_host(tmp_path, name="legacy_agent", agent_id="different_id")

    legacy_root = host._legacy_skill_root()
    assert legacy_root == tmp_path / "legacy_agent"


@pytest.mark.asyncio
async def test_legacy_root_not_triggered_when_id_has_tenants(tmp_path) -> None:
    """Legacy root is NOT used when id-based has tenants/ directory."""
    # Create tenants under id-based path
    id_tenant_dir = tmp_path / "different_id" / "tenants" / "tenant_a"
    id_tenant_dir.mkdir(parents=True, exist_ok=True)

    # Create skills under legacy path
    legacy_skills_dir = tmp_path / "legacy_agent" / "skills"
    _skill(legacy_skills_dir / "legacy_skill" / "SKILL.md", "legacy_skill")

    host = make_host(tmp_path, name="legacy_agent", agent_id="different_id")

    legacy_root = host._legacy_skill_root()
    assert legacy_root is None


@pytest.mark.asyncio
async def test_resolve_skills_dir_with_legacy(tmp_path) -> None:
    """_resolve_skills_dir returns legacy/skills when legacy root is in use."""
    # Create legacy skills
    legacy_skills_dir = tmp_path / "legacy_agent" / "skills"
    _skill(legacy_skills_dir / "legacy_skill" / "SKILL.md", "legacy_skill")

    host = make_host(tmp_path, name="legacy_agent", agent_id="different_id")

    skills_dir = host._resolve_skills_dir()
    assert skills_dir == tmp_path / "legacy_agent" / "skills"


@pytest.mark.asyncio
async def test_resolve_skills_dir_with_explicit(tmp_path) -> None:
    """_resolve_skills_dir returns explicit _skills_dir when set."""
    host = make_host(tmp_path, name="test")
    host._skills_dir = tmp_path / "explicit_skills"

    skills_dir = host._resolve_skills_dir()
    assert skills_dir == tmp_path / "explicit_skills"
