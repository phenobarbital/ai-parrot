"""BotConfigHandler put/patch register remote (squawk/a2a) agents via register_remote."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Optional

import pytest

from parrot.handlers.config_handler import BotConfigHandler
from parrot.registry import AgentKind, AgentRegistry, BotConfig


class _Storage:
    """In-memory stand-in for BotConfigStorage (Redis)."""

    def __init__(self) -> None:
        self.items: dict[str, BotConfig] = {}

    async def insert(self, config: BotConfig, registered_agents=None) -> None:
        self.items[config.name] = config

    async def get(self, name: str) -> Optional[BotConfig]:
        return self.items.get(name)

    async def save(self, config: BotConfig) -> None:
        self.items[config.name] = config

    async def delete(self, name: str) -> bool:
        return self.items.pop(name, None) is not None


def _fake(
    registry: AgentRegistry,
    storage: _Storage,
    body: dict,
    responses: list,
    name: Optional[str] = None,
) -> SimpleNamespace:
    async def _json() -> dict:
        return body

    return SimpleNamespace(
        registry=registry,
        storage=storage,
        request=SimpleNamespace(json=_json),
        logger=logging.getLogger("test"),
        _agent_name_from_request=lambda: name,
        json_response=lambda body, status=200: responses.append((body, status)) or body,
        error=lambda response, status: responses.append((response, status)) or response,
    )


_REMOTE = {"name": "hr", "kind": "a2a", "endpoint": "http://hr:8080", "contract_categories": ["hr.reports"]}


async def _put_remote(registry: AgentRegistry, storage: _Storage, responses: list) -> None:
    await BotConfigHandler.put(_fake(registry, storage, dict(_REMOTE), responses))


@pytest.mark.asyncio
async def test_config_put_registers_remote_agent(tmp_path) -> None:
    """Remote PUT → 201 with kind; runtime entry is remote with file_path 'redis'."""
    registry, storage, responses = AgentRegistry(agents_dir=tmp_path), _Storage(), []

    await _put_remote(registry, storage, responses)

    body, status = responses[-1]
    assert status == 201
    assert body["kind"] == "a2a"
    meta = registry.get_metadata("hr")
    assert meta.kind == AgentKind.A2A
    assert meta.factory is None
    assert meta.endpoint == "http://hr:8080"
    assert meta.contract_categories == ["hr.reports"]
    assert str(meta.file_path) == "redis"


@pytest.mark.asyncio
async def test_config_put_reports_failed_remote_registration(tmp_path) -> None:
    """register_remote raising → 500."""
    registry, storage, responses = AgentRegistry(agents_dir=tmp_path), _Storage(), []

    def boom(_config):
        raise RuntimeError("index unavailable")

    registry.register_remote = boom  # type: ignore[method-assign]

    await _put_remote(registry, storage, responses)

    assert responses[-1][1] == 500
    assert registry.get_metadata("hr") is None


@pytest.mark.asyncio
async def test_config_patch_refreshes_remote_entry(tmp_path) -> None:
    """PATCH endpoint on a registered remote entry → endpoint updated, file_path kept."""
    registry, storage, responses = AgentRegistry(agents_dir=tmp_path), _Storage(), []
    await _put_remote(registry, storage, responses)

    await BotConfigHandler.patch(_fake(registry, storage, {"endpoint": "http://hr2:8080"}, responses, name="hr"))

    assert responses[-1][1] == 200
    meta = registry.get_metadata("hr")
    assert meta.kind == AgentKind.A2A
    assert meta.endpoint == "http://hr2:8080"
    assert str(meta.file_path) == "redis"


@pytest.mark.asyncio
async def test_config_patch_reports_failed_remote_reregistration(tmp_path) -> None:
    """A registered remote entry whose re-registration raises → 500."""
    registry, storage, responses = AgentRegistry(agents_dir=tmp_path), _Storage(), []
    await _put_remote(registry, storage, responses)

    def boom(_config):
        raise RuntimeError("index unavailable")

    registry.register_remote = boom  # type: ignore[method-assign]

    await BotConfigHandler.patch(_fake(registry, storage, {"endpoint": "http://hr2:8080"}, responses, name="hr"))

    assert responses[-1][1] == 500


@pytest.mark.asyncio
async def test_config_delete_accepts_remote_redis_entry(tmp_path) -> None:
    """A remote agent PUT through this handler can be deleted (file_path guard holds)."""
    registry, storage, responses = AgentRegistry(agents_dir=tmp_path), _Storage(), []
    await _put_remote(registry, storage, responses)

    await BotConfigHandler.delete(_fake(registry, storage, {}, responses, name="hr"))

    assert responses[-1][1] == 200
    assert registry.get_metadata("hr") is None
    assert "hr" not in storage.items
