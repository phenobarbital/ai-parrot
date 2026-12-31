"""Unit tests for RFC 9728 protected-resource metadata + 401 `resource_metadata`
(FEAT-477, TASK-2608).
"""

from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from navigator_auth import conf as auth_conf
from navigator_auth.exclusions import is_excluded
from parrot.handlers.navigator_access import guard_navigator_credentials
from parrot.mcp.agent_mount import AgentMCPMount
from parrot.mcp.config import AgentMCPMountConfig, AuthMethod, MCPServerConfig
from parrot.mcp.oauth_server import (
    WELL_KNOWN_PRM_PATH,
    ExternalOAuthValidator,
    _build_protected_resource_metadata,
)
from parrot.mcp.transports.streamable_http import StreamableHttpMCPServer


def _make_app(*, resource_server_url=None, issuer_url="https://auth.example.com", scopes=None):
    app = web.Application()
    config = MCPServerConfig(
        name="test-prm",
        auth_method=AuthMethod.OAUTH2_EXTERNAL,
        oauth2_introspection_endpoint="https://auth.example.com/introspect",
        oauth2_client_id="client",
        oauth2_client_secret="secret",
        oauth2_issuer_url=issuer_url,
        oauth2_resource_server_url=resource_server_url,
        oauth_scope=scopes,
        base_path="/mcp",
    )
    server = StreamableHttpMCPServer(config, parent_app=app)
    server._register_routes(app.router, config.base_path)
    server._add_oauth_routes(app.router)
    return app, server


@pytest.fixture
async def client():
    app, _ = _make_app(resource_server_url="https://h/mcp")
    test_server = TestServer(app)
    test_client = TestClient(test_server)
    await test_client.start_server()
    yield test_client
    await test_client.close()


@pytest.fixture
async def client_no_scopes():
    app, _ = _make_app(resource_server_url="https://h/mcp", scopes=None)
    test_server = TestServer(app)
    test_client = TestClient(test_server)
    await test_client.start_server()
    yield test_client
    await test_client.close()


class TestPRM:
    @pytest.mark.parametrize("auth_method", [AuthMethod.BEARER, AuthMethod.OAUTH2_EXTERNAL])
    async def test_mount_metadata_registration(self, auth_method: AuthMethod, monkeypatch: pytest.MonkeyPatch) -> None:
        """Follow mount-specific challenges from the outer middleware and the transport."""
        issuer = "https://identity.example/issuer"
        monkeypatch.setattr(auth_conf, "AUTH_ISSUER_URL", issuer)
        monkeypatch.setattr(auth_conf, "AUTH_TOKEN_ISSUER", "urn:navigator:jwt")
        config = MCPServerConfig(
            auth_method=auth_method,
            oauth2_issuer_url=issuer if auth_method == AuthMethod.OAUTH2_EXTERNAL else None,
            oauth2_introspection_endpoint=f"{issuer}/introspect",
            oauth_scope=["read", "write"],
        )
        upstream_challenges = [
            ("WWW-Authenticate", 'Basic realm="navigator"'),
            (
                "WWW-Authenticate",
                'Bearer error="invalid_token", resource_metadata="https://identity.example/old", '
                'Digest realm="one,two"',
            ),
        ]

        @web.middleware
        async def navigator_boundary(
            request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
        ) -> web.StreamResponse:
            """Model the returned and raised 401s from the downstream authentication boundary."""
            if is_excluded(request) or request.method == "DELETE":
                return await handler(request)
            if request.method == "GET":
                raise web.HTTPUnauthorized(text="Navigator rejected the request", headers=upstream_challenges)
            return web.json_response({"error": "invalid_token"}, status=401, headers=upstream_challenges)

        app = web.Application(middlewares=[guard_navigator_credentials, navigator_boundary])
        mount_config = AgentMCPMountConfig(
            agents=["finance"], resource_server_url="https://public.example/edge/mcp", aggregate_enabled=True
        )
        AgentMCPMount(
            SimpleNamespace(get_bots=lambda: {"finance": SimpleNamespace()}), mount_config, auth_template=config
        ).setup(app)
        untrusted_headers = {"Host": "untrusted.example", "X-Forwarded-Host": "also-untrusted.example"}

        async with TestClient(TestServer(app)) as client:
            for path in ("/mcp/agents/finance", "/mcp"):
                url = f"https://public.example/edge{path}{WELL_KNOWN_PRM_PATH}"
                link = f'resource_metadata="{url}"'
                for method in ("GET", "POST", "DELETE"):
                    rejected = await client.request(method, path, headers=untrusted_headers)
                    assert rejected.status == 401
                    challenges = rejected.headers.getall("WWW-Authenticate")
                    linked = next(challenge for challenge in challenges if link in challenge)
                    assert "https://identity.example/old" not in linked
                    if method != "DELETE":
                        assert 'Basic realm="navigator"' in challenges
                        assert 'error="invalid_token"' in linked
                        assert 'Digest realm="one,two"' in linked
                    if method == "GET":
                        assert await rejected.text() == "Navigator rejected the request"
                    elif method == "POST":
                        assert await rejected.json() == {"error": "invalid_token"}

                # The local test client sits behind the proxy, which removes /edge.
                advertised = linked.split('resource_metadata="', 1)[1].split('"', 1)[0]
                metadata = await client.get(urlsplit(advertised).path.removeprefix("/edge"), headers=untrusted_headers)
                assert metadata.status == 200
                document = await metadata.json()
                expected_resource = f"https://public.example/edge{path}"
                if auth_method == AuthMethod.OAUTH2_EXTERNAL:
                    expected_resource = mount_config.resource_server_url
                assert document["resource"] == expected_resource
                assert document["authorization_servers"] == [issuer]
                assert document["scopes_supported"] == ["read", "write"]

    async def test_prm_document_shape(self, client):
        r = await client.get("/mcp/.well-known/oauth-protected-resource")
        assert r.status == 200
        doc = await r.json()
        assert doc["resource"] and doc["bearer_methods_supported"] == ["header"]
        assert doc["authorization_servers"] == ["https://auth.example.com"]

    async def test_scopes_omitted_when_empty(self, client_no_scopes):
        doc = await (await client_no_scopes.get(f"/mcp{WELL_KNOWN_PRM_PATH}")).json()
        assert "scopes_supported" not in doc

    async def test_scopes_included_when_configured(self):
        app, _ = _make_app(resource_server_url="https://h/mcp", scopes=["mcp:read", "mcp:write"])
        test_server = TestServer(app)
        test_client = TestClient(test_server)
        await test_client.start_server()
        try:
            doc = await (await test_client.get(f"/mcp{WELL_KNOWN_PRM_PATH}")).json()
            assert doc["scopes_supported"] == ["mcp:read", "mcp:write"]
        finally:
            await test_client.close()

    async def test_401_carries_resource_metadata(self, client):
        r = await client.post("/mcp", json={})
        assert r.status == 401
        assert "resource_metadata=" in r.headers["WWW-Authenticate"]
        assert WELL_KNOWN_PRM_PATH in r.headers["WWW-Authenticate"]

    async def test_audience_rejects_foreign_token(self, monkeypatch):
        validator_for_agent_a = ExternalOAuthValidator(
            introspection_endpoint="https://auth.example.com/introspect",
            client_id="c",
            client_secret="s",
            resource_server_url="https://h/mcp/agents/a",
        )

        async def fake_get_token_info(self, token):
            return {"active": True, "sub": "user-1", "aud": ["https://h/mcp/agents/b"]}

        monkeypatch.setattr(ExternalOAuthValidator, "get_token_info", fake_get_token_info)
        assert await validator_for_agent_a.validate_token("token-for-agent-b") is None

    def test_fallback_matches_builder_shape(self):
        doc = _build_protected_resource_metadata("https://h/x", ["https://a"], [])
        assert set(doc) == {"resource", "authorization_servers", "bearer_methods_supported"}

    async def test_rfc8414_route_unchanged(self, client):
        r = await client.get("/mcp/.well-known/oauth-authorization-server")
        assert r.status == 200
        doc = await r.json()
        assert "issuer" in doc and "authorization_endpoint" in doc
