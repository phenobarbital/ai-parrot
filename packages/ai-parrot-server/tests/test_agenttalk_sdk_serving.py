"""Regression coverage for independent AgentTalk SDK serving."""

from __future__ import annotations

import logging

import pytest
from aiohttp import web
from parrot.server.ui import serving


SDK_ROUTE = "/sdk/agenttalk/v1/agenttalk.js"


@pytest.mark.asyncio
async def test_sdk_asset_without_admin_ui(tmp_path, monkeypatch, aiohttp_client):
    """The SDK mount works with only its packaged JavaScript present."""
    monkeypatch.setenv("ENABLE_UI_ADMIN", "false")
    monkeypatch.setattr(serving, "_dist_dir", lambda: tmp_path)
    asset = tmp_path / "agenttalk.js"
    asset.write_text("window.ParrotAgentTalk = {};", encoding="utf-8")

    @web.middleware
    async def auth_middleware(request, handler):
        """Reject every route except entries registered in the auth exclusion list."""
        if request.path not in request.app[serving.AUTH_EXCLUDE_LIST_KEY]:
            raise web.HTTPUnauthorized()
        return await handler(request)

    app = web.Application(middlewares=[auth_middleware])
    app[serving.AUTH_EXCLUDE_LIST_KEY] = []

    async def protected_chat(request):
        """Represent a neighboring protected chat endpoint."""
        return web.Response(text="protected")

    app.router.add_get("/api/v1/chat", protected_chat)
    assert serving.setup_agenttalk_sdk(app) is True
    assert app[serving.AUTH_EXCLUDE_LIST_KEY] == []

    client = await aiohttp_client(app)
    assert app[serving.AUTH_EXCLUDE_LIST_KEY] == [SDK_ROUTE]

    response = await client.get(SDK_ROUTE)
    assert response.status == 200
    assert await response.text() == "window.ParrotAgentTalk = {};"
    assert response.headers["Content-Type"] == "application/javascript"
    assert response.headers["Cache-Control"] == "no-cache"
    assert response.headers["X-Content-Type-Options"] == "nosniff"

    head_response = await client.head(SDK_ROUTE)
    assert head_response.status == 200
    assert await head_response.read() == b""

    conditional_response = await client.get(SDK_ROUTE, headers={"If-None-Match": response.headers["ETag"]})
    assert conditional_response.status == 304
    assert conditional_response.headers["Cache-Control"] == "no-cache"

    assert (await client.get("/sdk/agenttalk/v1/")).status == 401
    assert (await client.get("/api/v1/chat")).status == 401


@pytest.mark.asyncio
async def test_missing_sdk_asset_skips_mount(tmp_path, monkeypatch, caplog):
    """A missing SDK asset is logged and does not add a public route."""
    monkeypatch.setattr(serving, "_dist_dir", lambda: tmp_path)
    app = web.Application()

    with caplog.at_level(logging.INFO, logger=serving.__name__):
        assert serving.setup_agenttalk_sdk(app) is False

    assert not app.router.routes()
    assert "AgentTalk SDK asset not found" in caplog.text
