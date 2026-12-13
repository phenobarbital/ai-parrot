"""Unit tests for AbstractBot.agents_dir, AbstractBot.assets_dir, default agent_id, and mixin integration."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from parrot.bots.agent import BasicAgent
from parrot.bots.mixins import IdentityMixin
from parrot.clients.base import AbstractClient
from parrot.conf import AGENTS_DIR


class _DummyClient(AbstractClient):
    """Minimal offline LLM client for instantiating BasicAgent without provider I/O."""

    client_type = "dummy"
    supported_models = ["stub"]

    def __init__(self) -> None:
        super().__init__(model="stub")

    async def get_client(self) -> "_DummyClient":
        return self

    async def ask(self, prompt: str, **kwargs: Any) -> Any:
        return "ok"

    async def ask_stream(self, prompt: str, **kwargs: Any) -> Any:
        yield "ok"

    async def resume(self, session_id: str, user_input: str, state: Any) -> Any:
        return "ok"

    async def invoke(self, prompt: str, **kwargs: Any) -> Any:
        return "ok"

    async def close(self) -> None:
        return None


def test_default_agent_id_resolution() -> None:
    """Subclasses slugify their class name; named generic bots slugify name; anonymous bots get unique IDs."""

    class BillingForecastAgent(BasicAgent):
        pass

    class ExplicitClassAgent(BasicAgent):
        agent_id = "explicit_cls_id"

    sub = BillingForecastAgent(llm=_DummyClient(), from_database=False)
    assert sub.agent_id == "billing_forecast_agent"
    assert sub.assets_dir == Path(AGENTS_DIR) / "billing_forecast_agent"

    cls_id = ExplicitClassAgent(llm=_DummyClient(), from_database=False)
    assert cls_id.agent_id == "explicit_cls_id"

    kw_override = ExplicitClassAgent(agent_id="kwarg_override", llm=_DummyClient(), from_database=False)
    assert kw_override.agent_id == "kwarg_override"
    assert kw_override.assets_dir == Path(AGENTS_DIR) / "kwarg_override"

    named = BasicAgent(name="Invoice Helper", llm=_DummyClient(), from_database=False)
    assert named.agent_id == "invoice_helper"
    assert named.assets_dir == Path(AGENTS_DIR) / "invoice_helper"

    anon_a = BasicAgent(llm=_DummyClient(), from_database=False)
    anon_b = BasicAgent(llm=_DummyClient(), from_database=False)
    assert anon_a.agent_id.startswith("basic_agent_")
    assert anon_b.agent_id.startswith("basic_agent_")
    assert anon_a.agent_id != anon_b.agent_id


def test_agents_dir_and_assets_dir_overrides(tmp_path: Path) -> None:
    """Explicit agents_dir/assets_dir kwargs and setters override AGENTS_DIR cleanly."""
    bot = BasicAgent(
        agent_id="finance_bot",
        agents_dir=tmp_path,
        llm=_DummyClient(),
        from_database=False,
    )
    assert bot.agents_dir == tmp_path
    assert bot.assets_dir == tmp_path / "finance_bot"
    assert bot.skills_dir == tmp_path / "finance_bot" / "skills"
    assert bot._get_agent_kb_directory() == tmp_path / "finance_bot" / "kb"

    custom_assets = tmp_path / "custom_bundle"
    bot.assets_dir = custom_assets
    assert bot.assets_dir == custom_assets
    assert bot.skills_dir == custom_assets / "skills"
    assert bot._get_agent_kb_directory() == custom_assets / "kb"

    custom_skills = tmp_path / "shared_skills"
    bot.skills_dir = custom_skills
    assert bot.skills_dir == custom_skills

    bot_with_assets_kwarg = BasicAgent(
        agent_id="ignored_for_path",
        assets_dir=custom_assets,
        skills_dir=custom_skills,
        llm=_DummyClient(),
        from_database=False,
    )
    assert bot_with_assets_kwarg.assets_dir == custom_assets
    assert bot_with_assets_kwarg.skills_dir == custom_skills


@pytest.mark.parametrize("bad_id", ["..", "../escape", "a/b", "a\\b", "foo\x00bar"])
def test_assets_dir_rejects_unsafe_agent_id(bad_id: str) -> None:
    """Path-traversal agent IDs are rejected before joining onto AGENTS_DIR."""
    bot = BasicAgent(agent_id="safe_bot", llm=_DummyClient(), from_database=False)
    bot.agent_id = bad_id
    with pytest.raises(ValueError, match="Unsafe agent_id"):
        _ = bot.assets_dir


def test_identity_mixin_uses_abstract_bot_assets_dir(tmp_path: Path) -> None:
    """IdentityMixin resolves self.assets_dir / 'identity' automatically without hardcoding identity_dir."""
    identity_dir = tmp_path / "my_domain_agent" / "identity"
    identity_dir.mkdir(parents=True)
    (identity_dir / "role.md").write_text("domain specialist role", encoding="utf-8")
    (identity_dir / "goal.md").write_text("domain specialist goal", encoding="utf-8")

    class MyDomainAgent(IdentityMixin, BasicAgent):
        enable_identity = True

    agent = MyDomainAgent(agents_dir=tmp_path, llm=_DummyClient(), from_database=False)
    assert agent.agent_id == "my_domain_agent"
    assert agent.assets_dir == tmp_path / "my_domain_agent"
    assert agent.skills_dir == tmp_path / "my_domain_agent" / "skills"
    assert agent._identity_dir_resolved == identity_dir
    assert agent.role == "domain specialist role"
    assert agent.goal == "domain specialist goal"


@pytest.mark.asyncio
async def test_skill_registry_mixin_reuses_abstract_bot_skills_dir(tmp_path: Path) -> None:
    """SkillRegistryMixin loads skills from AbstractBot.skills_dir (including explicit overrides)."""
    from parrot.skills.mixin import SkillRegistryMixin

    skills_root = tmp_path / "custom_skills_tree"
    skills_root.mkdir(parents=True)
    (skills_root / "demo.md").write_text(
        "---\nname: demo\ndescription: demo skill\ntriggers:\n  - /demo\n---\n\nDemo body\n",
        encoding="utf-8",
    )

    class SkillfulBot(SkillRegistryMixin, BasicAgent):
        agent_id = "skillful_bot"
        enable_skill_registry = False

    bot = SkillfulBot(
        name="Human Friendly Display Name",
        agents_dir=tmp_path,
        skills_dir=skills_root,
        llm=_DummyClient(),
        from_database=False,
    )
    assert bot.skills_dir == skills_root
    await bot._configure_skill_file_registry()
    assert bot._skill_file_registry is not None
    assert [s.name for s in bot._skill_file_registry.list_skills()] == ["demo"]
