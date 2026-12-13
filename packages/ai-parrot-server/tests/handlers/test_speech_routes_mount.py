"""BotManager._register_speech_routes (FEAT-941, AC10)."""

from __future__ import annotations

import sys
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web


def _manager():
    """Build a minimal manager suitable for route-registration tests."""
    from parrot.manager.manager import BotManager

    manager = BotManager.__new__(BotManager)
    manager.logger = MagicMock()
    return manager


@pytest.mark.asyncio
async def test_speech_routes_registered(monkeypatch):
    """Register all speech routes and close shared synthesizers during cleanup."""
    from parrot.voice.tts import synthesizer

    close_shared_synthesizers = AsyncMock()
    monkeypatch.setattr(synthesizer, "close_shared_synthesizers", close_shared_synthesizers)
    app = web.Application()
    cleanup_callbacks_before = len(app.on_cleanup)

    assert _manager()._register_speech_routes(app.router, app) is True

    paths = {route.resource.canonical for route in app.router.routes()}
    assert {"/api/v1/agents/speak/{agent_id}", "/ws/transcribe/{agent_id}", "/ws/speak/{agent_id}"} <= paths
    assert len(app.on_cleanup) == cleanup_callbacks_before + 1
    await app.on_cleanup[-1](app)
    close_shared_synthesizers.assert_awaited_once()


def test_speech_routes_warn_when_voice_stack_is_missing(monkeypatch):
    """Without the voice extra the routes still mount (they answer 'unavailable'), but boot logs a warning."""
    app = web.Application()
    manager = _manager()
    monkeypatch.setitem(sys.modules, "parrot.voice.tts.synthesizer", None)

    assert manager._register_speech_routes(app.router, app) is True

    manager.logger.warning.assert_called_once()
    assert "ai-parrot-integrations[voice]" in manager.logger.warning.call_args.args[0]


def test_speech_routes_import_error_skips(monkeypatch):
    """Skip every speech route when a lazily imported handler is unavailable."""
    app = web.Application()
    manager = _manager()
    monkeypatch.setitem(sys.modules, "parrot.handlers.speak_ws", None)

    assert manager._register_speech_routes(app.router, app) is False

    assert not tuple(app.router.routes())
    manager.logger.warning.assert_called_once()
    assert "ai-parrot-integrations[voice]" in manager.logger.warning.call_args.args[0]
