"""Identity rebuilding preserves skills regardless of mixin/configuration order."""

import os
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.bots.data import PandasAgent
from parrot.bots.mixins import IdentityMixin
from parrot.skills.mixin import SkillRegistryMixin
from parrot.skills.tenancy import bind_skill_tenant, reset_skill_tenant


def _write_skill(path: Path, name: str) -> None:
    """Create a local skill without requiring an embedding service."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\nname: {name}\ndescription: Analyze $amount with {name}\ntriggers: [/{name}]\n---\n\nAnalyze the data.\n",
        encoding="utf-8",
    )


def _change_role(path: Path, role: str) -> None:
    """Change identity and advance mtime deterministically for the loader cache."""
    previous_mtime = path.stat().st_mtime
    path.write_text(role, encoding="utf-8")
    os.utime(path, (previous_mtime + 5, previous_mtime + 5))


@pytest.mark.asyncio
@pytest.mark.parametrize("identity_first_in_mro", [True, False])
@pytest.mark.parametrize("identity_first_in_configure", [True, False])
@pytest.mark.parametrize("tenant_based", [False, True])
async def test_identity_preserves_current_skill_layers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    identity_first_in_mro: bool,
    identity_first_in_configure: bool,
    tenant_based: bool,
) -> None:
    """Both orders retain skills, including updates/removals across identity reloads."""
    assets = tmp_path / "analyst"
    identity_dir = assets / "identity"
    identity_dir.mkdir(parents=True)
    role_path = identity_dir / "role.md"
    role_path.write_text("original analyst role", encoding="utf-8")
    _write_skill(assets / "skills" / "global_analysis.md", "global_analysis")
    if tenant_based:
        _write_skill(assets / "tenants" / "acme" / "skills" / "tenant_analysis.md", "tenant_analysis")

    registry = MagicMock()
    registry.configure = AsyncMock()
    monkeypatch.setattr("parrot.skills.mixin.create_skill_registry", MagicMock(return_value=registry))
    mixins = (IdentityMixin, SkillRegistryMixin) if identity_first_in_mro else (SkillRegistryMixin, IdentityMixin)
    agent_class = type(
        "IdentitySkillAgent",
        (*mixins, PandasAgent),
        {"enable_identity": True, "skill_registry_expose_tools": False, "skill_paths": []},
    )
    agent = agent_class(
        name="IdentitySkillAgent",
        agent_id="analyst",
        agents_dir=tmp_path,
        llm="google:gemini-2.5-flash",
        from_database=False,
        injection_detection=False,
        tenant_based=tenant_based,
        prompt_caching=False,
    )
    # Exercise the real prompt configuration seam without booting external services.
    await agent._configure_prompt_builder()
    configure_hooks = [agent._configure_identity, agent._configure_skill_registry]
    if not identity_first_in_configure:
        configure_hooks.reverse()
    for configure_hook in configure_hooks:
        await configure_hook()

    global_prompt = agent._build_prompt()
    assert "original analyst role" in global_prompt
    assert '<skill name="global_analysis">' in global_prompt
    assert '<skill name="tenant_analysis">' not in global_prompt
    assert "$amount" in global_prompt
    assert agent.tool_manager.get_tool("load_skill") is not None

    token = bind_skill_tenant("acme" if tenant_based else None)
    try:
        name = "available_skills:acme" if tenant_based else "available_skills"
        original_layer = agent._prompt_builder.get(name)
        assert original_layer is not None
        if tenant_based:
            assert '<skill name="tenant_analysis">' in agent._build_prompt()

        await agent._configure_identity()
        assert agent._prompt_builder.get(name) == original_layer
        assert agent._identity_pristine.get(name) is None

        updated_layer = replace(original_layer, template=original_layer.template + "\nUpdated skill index")
        agent._prompt_builder.add(updated_layer)
        _change_role(role_path, "updated analyst role")
        updated_prompt = agent._build_prompt()
        assert "updated analyst role" in updated_prompt
        assert "original analyst role" not in updated_prompt
        assert "Updated skill index" in updated_prompt
        assert agent._prompt_builder.get(name) == updated_layer

        agent._prompt_builder.remove(name)
        _change_role(role_path, "final analyst role")
        final_prompt = agent._build_prompt()
        assert "final analyst role" in final_prompt
        assert "Updated skill index" not in final_prompt
        assert agent._prompt_builder.get(name) is None
    finally:
        reset_skill_tenant(token)
