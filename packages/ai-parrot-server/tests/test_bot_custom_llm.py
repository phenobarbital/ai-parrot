"""Database opt-in and caller-specific chat capability regressions for FEAT-958."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from parrot.handlers.bots import ChatbotHandler
from parrot.manager.manager import BotManager
from parrot.models.bots import BotModel


@pytest.mark.parametrize("allow", [False, True])
def test_model_roundtrip(allow: bool) -> None:
    """The persistent setting reaches constructor kwargs without an effective grant."""
    row = BotModel(name="bot", allow_custom_llm=allow)
    loaded = BotModel(**row.to_dict())
    assert loaded.to_bot_config()["allow_custom_llm"] is allow
    assert "can_override_llm" not in loaded.to_bot_config()
    assert BotModel(name="default").allow_custom_llm is False


@pytest.mark.asyncio
@pytest.mark.parametrize("allow", [False, True])
async def test_cold_database_load(monkeypatch: pytest.MonkeyPatch, allow: bool) -> None:
    """Startup/reload passes the persisted setting into the actual constructor path."""
    captured = MagicMock(return_value=SimpleNamespace(configure=AsyncMock(), store=None))
    manager = BotManager.__new__(BotManager)
    manager.logger = MagicMock()
    manager._resolve_database_bot_class = MagicMock(return_value=captured)
    manager._normalize_database_bot_permissions = MagicMock(return_value={})
    manager._apply_prompt_config = MagicMock()
    manager.registry = MagicMock()
    manager.registry.register_db_bot_policies.return_value = 0
    monkeypatch.setattr("parrot.manager.manager.create_reranker", MagicMock(return_value=None))
    monkeypatch.setattr("parrot.manager.manager.create_parent_searcher", MagicMock(return_value=None))
    await manager._build_database_bot(BotModel(name="bot", allow_custom_llm=allow), app=MagicMock())
    assert captured.call_args.kwargs["allow_custom_llm"] is allow


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["database", "registry"])
@pytest.mark.parametrize("allow,superuser,expected", [(False, False, False), (True, False, True), (False, True, True)])
async def test_detail_capability(source: str, allow: bool, superuser: bool, expected: bool) -> None:
    """Detail permission follows the existing policy without mutating the stored flag."""
    row = BotModel(name="bot", allow_custom_llm=allow)
    resolver = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(is_superuser=superuser)))
    view = SimpleNamespace(
        request=SimpleNamespace(app={"scope_resolver": resolver}),
        _get_pbac_evaluator=lambda: None,
        _get_db_agent=AsyncMock(return_value=row if source == "database" else None),
        _bot_model_to_dict=lambda bot: bot.to_dict(),
        _registry=SimpleNamespace(get_metadata=lambda name: SimpleNamespace(name=name)),
        _registry_agent_to_dict=lambda name, meta: {"name": name},
        _manager=SimpleNamespace(get_bot=AsyncMock(return_value=SimpleNamespace(allow_custom_llm=allow))),
        json_response=lambda data: data,
        logger=MagicMock(),
    )
    data = await ChatbotHandler._get_one(view, "bot")
    assert data["can_override_llm"] is expected
    assert row.allow_custom_llm is allow


@pytest.mark.asyncio
async def test_registry_lookup_failure_does_not_grant() -> None:
    """Neither a failed bot load nor a failed resolver can enable model controls."""
    view = SimpleNamespace(
        request=SimpleNamespace(app={"scope_resolver": SimpleNamespace(resolve=AsyncMock(side_effect=RuntimeError))}),
        _get_pbac_evaluator=lambda: None,
        _get_db_agent=AsyncMock(return_value=None),
        _registry=SimpleNamespace(get_metadata=lambda name: SimpleNamespace(name=name)),
        _registry_agent_to_dict=lambda name, meta: {"name": name},
        _manager=SimpleNamespace(get_bot=AsyncMock(side_effect=RuntimeError)),
        json_response=lambda data: data,
        logger=MagicMock(),
    )
    assert (await ChatbotHandler._get_one(view, "bot"))["can_override_llm"] is False
