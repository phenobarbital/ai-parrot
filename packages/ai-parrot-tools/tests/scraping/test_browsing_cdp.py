"""Synthetic tests for externally owned browser sessions."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot_tools.scraping import driver_context
from parrot_tools.scraping.driver_context import _PlaywrightSetup
from parrot_tools.scraping.drivers import playwright_driver
from parrot_tools.scraping.drivers.playwright_config import PlaywrightConfig
from parrot_tools.scraping.drivers.playwright_driver import PlaywrightDriver
from parrot_tools.scraping.toolkit import WebScrapingToolkit
from parrot_tools.scraping.toolkit_models import DriverConfig


class _FakeContent:
    """Stream a fixed response body through aiohttp's chunk interface."""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    async def iter_chunked(self, _: int) -> AsyncIterator[bytes]:
        """Yield the configured chunks without buffering additional data."""
        for chunk in self._chunks:
            yield chunk


class _FakeResponse:
    """Minimal async response context manager for discovery tests."""

    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.content_length = len(body)
        self.content = _FakeContent([body])

    async def __aenter__(self) -> _FakeResponse:
        """Enter the response context."""
        return self

    async def __aexit__(self, *_: object) -> None:
        """Leave the response context."""


class _FakeSession:
    """Minimal aiohttp session that records the discovery request."""

    def __init__(self, response: _FakeResponse, calls: list[tuple[str, bool]]) -> None:
        self._response = response
        self._calls = calls

    async def __aenter__(self) -> _FakeSession:
        """Enter the session context."""
        return self

    async def __aexit__(self, *_: object) -> None:
        """Leave the session context."""

    def get(self, url: str, *, allow_redirects: bool) -> _FakeResponse:
        """Return the configured response and capture redirect policy."""
        self._calls.append((url, allow_redirects))
        return self._response


def _attach_config(endpoint: str = "http://127.0.0.1:9222") -> PlaywrightConfig:
    """Build the smallest valid external-attachment configuration."""
    return PlaywrightConfig(connection_mode="attach", cdp_endpoint_url=endpoint)


def _install_discovery_response(
    monkeypatch: pytest.MonkeyPatch, status: int, body: bytes
) -> list[tuple[str, bool]]:
    """Install one synthetic CDP discovery response and return request calls."""
    calls: list[tuple[str, bool]] = []
    response = _FakeResponse(status, body)
    monkeypatch.setattr(
        playwright_driver.aiohttp,
        "ClientSession",
        lambda **_: _FakeSession(response, calls),
    )
    return calls


def _install_playwright(monkeypatch: pytest.MonkeyPatch, browser: MagicMock) -> MagicMock:
    """Install a lazy Playwright client whose Chromium launcher returns *browser*."""
    playwright = MagicMock()
    playwright.stop = AsyncMock()
    playwright.chromium = MagicMock()
    playwright.chromium.connect_over_cdp = AsyncMock(return_value=browser)
    factory = MagicMock()
    factory.start = AsyncMock(return_value=playwright)
    monkeypatch.setattr("playwright.async_api.async_playwright", lambda: factory)
    monkeypatch.setattr(playwright_driver, "_playwright_supports_no_defaults", lambda: True)
    return playwright


@pytest.mark.asyncio
async def test_attach_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject unsafe configuration and discovery responses before browser effects."""
    attach_args = {
        "connection_mode": "attach",
        "cdp_endpoint_url": "http://127.0.0.1:9222",
        "session_based": True,
    }
    for incompatible in (
        {"driver_type": "selenium"},
        {"browser": "firefox"},
        {"mobile": True},
        {"record_video": True},
        {"session_based": False},
    ):
        with pytest.raises(ValueError, match="invalid_config"):
            WebScrapingToolkit(**(attach_args | incompatible))

    with pytest.raises(ValueError):
        PlaywrightConfig(
            connection_mode="attach",
            cdp_endpoint_url="http://127.0.0.1:9222",
            user_data_dir="/tmp/profile",
        )
    with pytest.raises(ValueError):
        DriverConfig(connection_mode="attach", cdp_endpoint_url="http://127.0.0.1:9222").merge(
            {"cdp_endpoint_url": "http://127.0.0.1:9333"}
        )

    driver = PlaywrightDriver(_attach_config())
    for endpoint in (
        "https://127.0.0.1:9222",
        "http://localhost:9222",
        "http://127.0.0.1",
        "http://127.0.0.1:9222/path",
        "http://user:pass@127.0.0.1:9222",
        "http://127.0.0.1:9222?query=yes",
    ):
        with pytest.raises(ValueError, match="invalid_config"):
            await driver._validated_websocket(endpoint)

    redirect_calls = _install_discovery_response(monkeypatch, 302, b"")
    with pytest.raises(RuntimeError, match="cdp_unavailable"):
        await driver._validated_websocket("http://127.0.0.1:9222")
    assert redirect_calls == [("http://127.0.0.1:9222/json/version", False)]

    for websocket_url in (
        "ws://192.0.2.1:9222/devtools/browser/id",
        "ws://127.0.0.1:9333/devtools/browser/id",
    ):
        response_body = json.dumps({"webSocketDebuggerUrl": websocket_url}).encode()
        _install_discovery_response(monkeypatch, 200, response_body)
        with pytest.raises(RuntimeError, match="cdp_unavailable"):
            await driver._validated_websocket("http://127.0.0.1:9222")

    _install_discovery_response(monkeypatch, 200, b"x" * (64 * 1024 + 1))
    with pytest.raises(RuntimeError, match="cdp_unavailable"):
        await driver._validated_websocket("http://127.0.0.1:9222")

    valid_websocket = json.dumps({"webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/id"}).encode()
    _install_discovery_response(monkeypatch, 200, valid_websocket)
    assert await driver._validated_websocket("http://127.0.0.1:9222") == "ws://127.0.0.1:9222/devtools/browser/id"

    config = DriverConfig(
        connection_mode="attach",
        cdp_endpoint_url="http://127.0.0.1:9222",
        browser_binary="/should/not/resolve",
    )
    monkeypatch.setattr(
        driver_context,
        "resolve_browser_binary",
        lambda *_: (_ for _ in ()).throw(AssertionError("attach must not resolve a binary")),
    )

    class _Driver:
        """Capture the registry's Playwright configuration."""

        def __init__(self, config: PlaywrightConfig) -> None:
            self.config = config

        async def start(self) -> None:
            """Satisfy the registry lifecycle contract."""

    monkeypatch.setattr("parrot_tools.scraping.drivers.playwright_driver.PlaywrightDriver", _Driver)
    registry_driver = await _PlaywrightSetup(config).get_driver()
    assert registry_driver.config.connection_mode == "attach"
    assert registry_driver.config.cdp_endpoint_url == "http://127.0.0.1:9222"
    assert registry_driver.config.executable_path is None


@pytest.mark.asyncio
async def test_attach_cleanup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Release partial attach clients without closing external Chrome resources."""
    browser = MagicMock()
    browser.close = AsyncMock()
    browser.new_context = AsyncMock()
    playwright = _install_playwright(monkeypatch, browser)
    driver = PlaywrightDriver(_attach_config())
    driver._validated_websocket = AsyncMock(return_value="ws://127.0.0.1:9222/devtools/browser/id")

    await driver.start()
    connect = playwright.chromium.connect_over_cdp
    connect.assert_awaited_once()
    assert connect.call_args.args == ("ws://127.0.0.1:9222/devtools/browser/id",)
    assert connect.call_args.kwargs["no_defaults"] is True
    assert connect.call_args.kwargs["timeout"] > 0
    browser.new_context.assert_not_awaited()
    assert driver._context is None
    assert driver._page is None

    await driver.quit()
    await driver.quit()
    browser.close.assert_awaited_once()
    playwright.stop.assert_awaited_once()
    assert driver._browser is None
    assert driver._playwright is None

    partial_browser = MagicMock()
    partial_browser.close = AsyncMock()
    partial_playwright = _install_playwright(monkeypatch, partial_browser)
    partial_playwright.chromium.connect_over_cdp.side_effect = RuntimeError("connection failed")
    partial = PlaywrightDriver(_attach_config())
    partial._validated_websocket = AsyncMock(return_value="ws://127.0.0.1:9222/devtools/browser/id")
    with pytest.raises(RuntimeError, match="cdp_unavailable"):
        await partial.start()
    partial_playwright.stop.assert_awaited_once()
    assert partial._browser is None
    assert partial._playwright is None

    timeout_browser = MagicMock()
    timeout_browser.close = AsyncMock()
    timeout_playwright = _install_playwright(monkeypatch, timeout_browser)
    timeout_playwright.chromium.connect_over_cdp.side_effect = asyncio.TimeoutError()
    timed_out = PlaywrightDriver(_attach_config())
    timed_out._validated_websocket = AsyncMock(return_value="ws://127.0.0.1:9222/devtools/browser/id")
    with pytest.raises(TimeoutError, match="cdp_timeout"):
        await timed_out.start()
    timeout_playwright.stop.assert_awaited_once()

    cancelled_browser = MagicMock()
    cancelled_browser.close = AsyncMock()
    cancelled_playwright = _install_playwright(monkeypatch, cancelled_browser)
    cancelled = PlaywrightDriver(_attach_config())
    cancelled._validated_websocket = AsyncMock(side_effect=asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        await cancelled.start()
    cancelled_playwright.stop.assert_awaited_once()

    unsupported = PlaywrightDriver(_attach_config())
    monkeypatch.setattr(playwright_driver, "_playwright_supports_no_defaults", lambda: False)
    monkeypatch.setattr(
        "playwright.async_api.async_playwright",
        lambda: (_ for _ in ()).throw(AssertionError("unsupported clients must not retry")),
    )
    with pytest.raises(RuntimeError, match="requires Playwright >= 1.60.0"):
        await unsupported.start()
