"""ChatbotHandler._post_registry re-registers remote (squawk/a2a) agents without a local factory."""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from parrot.handlers.bots import ChatbotHandler
from parrot.registry import AgentKind, AgentRegistry, BotConfig


def _fake(registry: AgentRegistry, responses: list, manager=None) -> SimpleNamespace:
    return SimpleNamespace(
        _registry=registry,
        _manager=manager,
        logger=logging.getLogger("test"),
        json_response=lambda body, status=200: responses.append((body, status)) or body,
        error=lambda response, status: responses.append((response, status)) or response,
    )


class _Manager:
    """Records BotManager calls; add_bot must never be reached for a remote entry."""

    def __init__(self) -> None:
        self.removed: list[str] = []
        self.added: list[object] = []

    def remove_bot(self, name: str) -> None:
        self.removed.append(name)

    def add_bot(self, bot: object) -> None:
        self.added.append(bot)


def _registry_with_remote(tmp_path: Path) -> AgentRegistry:
    registry = AgentRegistry(agents_dir=tmp_path)
    registry.register_remote(BotConfig(name="hr", kind="squawk", endpoint="squawk://old:7470"))
    return registry


@pytest.mark.asyncio
async def test_post_registry_refreshes_remote_entry(tmp_path) -> None:
    """New endpoint/categories land in the runtime entry; file_path is the YAML; 200 with kind."""
    registry = _registry_with_remote(tmp_path)
    responses: list[tuple[dict, int]] = []
    payload = {"endpoint": "squawk://new:7470", "contract_categories": ["hr.reports"]}

    await ChatbotHandler._post_registry(_fake(registry, responses), "hr", payload)

    body, status = responses[-1]
    assert status == 200
    assert body["kind"] == "squawk"
    meta = registry.get_metadata("hr")
    assert meta.kind == AgentKind.SQUAWK
    assert meta.factory is None
    assert meta.endpoint == "squawk://new:7470"
    assert meta.contract_categories == ["hr.reports"]
    assert meta.file_path == Path(body["file_path"])
    assert meta.file_path.is_file()


@pytest.mark.asyncio
async def test_post_registry_reports_failed_remote_registration(tmp_path) -> None:
    """register_remote raising → 500 carrying file_path, never a false 200."""
    registry = _registry_with_remote(tmp_path)

    def boom(_config):
        raise RuntimeError("index unavailable")

    registry.register_remote = boom  # type: ignore[method-assign]
    responses: list[tuple[dict, int]] = []

    await ChatbotHandler._post_registry(_fake(registry, responses), "hr", {"endpoint": "squawk://new:7470"})

    body, status = responses[-1]
    assert status == 500
    assert "file_path" in body
    assert registry.get_metadata("hr").endpoint == "squawk://old:7470"


@pytest.mark.asyncio
async def test_post_registry_local_to_remote_drops_hosted_instance(tmp_path) -> None:
    """With a BotManager attached, the remote branch removes the hosted name and never adds a bot."""
    registry = _registry_with_remote(tmp_path)
    manager = _Manager()
    responses: list[tuple[dict, int]] = []

    await ChatbotHandler._post_registry(_fake(registry, responses, manager), "hr", {"endpoint": "squawk://new:7470"})

    assert responses[-1][1] == 200
    assert manager.removed == ["hr"]
    assert manager.added == []
