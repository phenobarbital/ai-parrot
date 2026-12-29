"""Public standalone auth SDK routes and capability config (FEAT-1069, M4).

Covers ``setup_auth_sdk()``: exact GET/HEAD asset and config routes, no
catch-all, independence from ``ENABLE_UI_ADMIN`` and ``index.html``, precise
startup auth exclusions, missing-bundle behaviour, and the non-secret config
document (methods, device profiles, login base, fail-closed probes).
"""

from __future__ import annotations

import pytest
from aiohttp import web
from navigator_auth.conf import AUTH_EXCLUDE_LIST_KEY
from parrot.server.ui import serving

SDK_ENV_KEYS = (
    "PARROT_AUTH_DEVICE_CLIENT_ID",
    "PARROT_AUTH_DEVICE_SCOPE",
    "PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID",
    "PARROT_AUTH_NATIVE_DEVICE_SCOPE",
    "PARROT_AUTH_LOGIN_BASE",
    "OAUTH_UPSTREAM_IDP_BACKENDS",
    "ENABLE_UI_ADMIN",
)

BUNDLE_BODY = "/* parrot-auth fixture */ window.ParrotAuth = {};"


@pytest.fixture(autouse=True)
def clean_sdk_env(monkeypatch):
    """Start every test from unset SDK settings, whatever the developer's ``env/.env`` holds.

    navconfig answers from its in-memory copy of ``.env`` before the environment, so the keys
    leave both; monkeypatch restores them.
    """
    for key in SDK_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
        monkeypatch.delitem(serving.config._mapping_, key, raising=False)


@pytest.fixture
def fake_dist(tmp_path, monkeypatch):
    """Fake ``dist/`` with the SDK bundle and an SPA ``index.html``."""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "parrot-auth.js").write_text(BUNDLE_BODY)
    (dist / "index.html").write_text("<html>spa</html>")
    monkeypatch.setattr(serving, "_dist_dir", lambda: dist)
    return dist


class _FakeAuth:
    """Stand-in for navigator-auth's ``AuthHandler`` exposing ``backends``."""

    def __init__(self, backends: dict[str, object]):
        self.backends = backends


def _make_app(
    *,
    backends: tuple[str, ...] = ("BasicAuth",),
    device_route: bool = False,
    auth: object | None = None,
) -> web.Application:
    """Build an app with a fake AuthHandler and optionally the device route."""
    app = web.Application()
    app["auth"] = auth if auth is not None else _FakeAuth({name: object() for name in backends})
    if device_route:

        async def _device_authorization(request: web.Request) -> web.Response:
            return web.json_response({})

        app.router.add_post(
            "/oauth2/device_authorization",
            _device_authorization,
            name="nav_oauth2_device_authorization",
        )
    return app


async def _get_config(aiohttp_client, app: web.Application) -> dict:
    client = await aiohttp_client(app)
    resp = await client.get("/sdk/auth/v1/config.json")
    assert resp.status == 200
    return await resp.json()


class TestRoutesAndAsset:
    async def test_asset_exact_get_and_head(self, fake_dist, aiohttp_client):
        app = web.Application()
        assert serving.setup_auth_sdk(app) is True
        client = await aiohttp_client(app)

        resp = await client.get("/sdk/auth/v1/parrot-auth.js")
        assert resp.status == 200
        assert await resp.text() == BUNDLE_BODY
        assert resp.headers["Content-Type"].startswith("text/javascript")
        assert resp.headers["X-Content-Type-Options"] == "nosniff"
        assert resp.headers["Cache-Control"] == "no-cache"

        head = await client.head("/sdk/auth/v1/parrot-auth.js")
        assert head.status == 200
        assert await head.read() == b""

    async def test_served_independent_of_admin_flag_and_index_html(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("ENABLE_UI_ADMIN", "false")
        (fake_dist / "index.html").unlink()
        app = web.Application()
        assert serving.setup_auth_sdk(app) is True
        client = await aiohttp_client(app)

        assert (await client.get("/sdk/auth/v1/parrot-auth.js")).status == 200
        assert (await client.get("/sdk/auth/v1/config.json")).status == 200

    async def test_missing_bundle_registers_nothing(self, tmp_path, monkeypatch, aiohttp_client):
        dist = tmp_path / "dist"
        dist.mkdir()
        (dist / "index.html").write_text("<html>spa</html>")
        monkeypatch.setattr(serving, "_dist_dir", lambda: dist)

        app = web.Application()
        assert serving.setup_auth_sdk(app) is False
        canonicals = {r.resource.canonical for r in app.router.routes()}
        assert "/sdk/auth/v1/parrot-auth.js" not in canonicals
        assert "/sdk/auth/v1/config.json" not in canonicals

        client = await aiohttp_client(app)
        assert (await client.get("/sdk/auth/v1/parrot-auth.js")).status == 404
        assert (await client.get("/sdk/auth/v1/config.json")).status == 404

    async def test_bundle_removed_after_startup_returns_404(self, fake_dist, aiohttp_client):
        app = web.Application()
        serving.setup_auth_sdk(app)
        client = await aiohttp_client(app)
        (fake_dist / "parrot-auth.js").unlink()

        assert (await client.get("/sdk/auth/v1/parrot-auth.js")).status == 404

    async def test_wrong_methods_and_paths_are_not_served(self, fake_dist, aiohttp_client):
        app = web.Application()
        serving.setup_auth_sdk(app)
        client = await aiohttp_client(app)

        assert (await client.post("/sdk/auth/v1/config.json")).status == 405
        assert (await client.post("/sdk/auth/v1/parrot-auth.js")).status == 405
        assert (await client.get("/sdk/auth/v1/")).status == 404
        assert (await client.get("/sdk/auth/v1/other.js")).status == 404
        assert (await client.get("/sdk/auth/v1/parrot-auth.js/extra")).status == 404

    async def test_no_catch_all_routes_added(self, fake_dist):
        app = web.Application()
        serving.setup_auth_sdk(app)
        canonicals = {r.resource.canonical for r in app.router.routes()}
        assert canonicals == {"/sdk/auth/v1/parrot-auth.js", "/sdk/auth/v1/config.json"}


class TestStartupExclusions:
    async def test_exact_patterns_only(self, fake_dist, aiohttp_client):
        app = web.Application()
        app[AUTH_EXCLUDE_LIST_KEY] = ["/some/other/excluded/path"]
        serving.setup_auth_sdk(app)
        await aiohttp_client(app)  # starts the app -> fires on_startup

        excluded = app[AUTH_EXCLUDE_LIST_KEY]
        assert "/sdk/auth/v1/parrot-auth.js" in excluded
        assert "/sdk/auth/v1/config.json" in excluded
        assert "/some/other/excluded/path" in excluded
        assert not any("*" in pattern for pattern in excluded if pattern.startswith("/sdk"))
        assert "/sdk/auth/v1/*" not in excluded
        assert "/sdk/*" not in excluded

    async def test_no_crash_without_auth_handler(self, fake_dist, aiohttp_client):
        app = web.Application()
        assert serving.setup_auth_sdk(app) is True
        await aiohttp_client(app)


class TestConfigDocument:
    async def test_config_is_no_store_and_allow_listed(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        monkeypatch.setenv("PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID", "native-client")
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        client = await aiohttp_client(app)

        resp = await client.get("/sdk/auth/v1/config.json")
        assert resp.status == 200
        assert resp.headers["Cache-Control"] == "no-store"
        body = await resp.json()
        assert set(body) == {"methods", "loginBase", "hasLocalLogin", "standaloneDevice", "nativeDevice"}
        assert "secret" not in (await resp.text()).lower()

    async def test_config_served_without_cookies_or_bearer(self, fake_dist, aiohttp_client):
        app = _make_app()
        serving.setup_auth_sdk(app)
        client = await aiohttp_client(app)
        resp = await client.get("/sdk/auth/v1/config.json", headers={"Authorization": "Bearer x"})
        assert resp.status == 200

    async def test_basic_only_works_without_oauth_config(self, fake_dist, aiohttp_client):
        app = _make_app(backends=("BasicAuth",))
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body == {
            "methods": ["basic"],
            "loginBase": None,
            "hasLocalLogin": False,
            "standaloneDevice": None,
            "nativeDevice": None,
        }

    async def test_methods_follow_backends_and_upstream_intersection(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        monkeypatch.setenv("OAUTH_UPSTREAM_IDP_BACKENDS", "azure")
        app = _make_app(backends=("BasicAuth", "AzureAuth", "ADFSAuth"), device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)

        # adfs backend is installed but not in OAUTH_UPSTREAM_IDP_BACKENDS -> absent.
        assert body["methods"] == ["basic", "device", "azure"]
        assert body["standaloneDevice"] == {"clientId": "public-device-client", "scope": "default read"}

    async def test_azure_adfs_disabled_without_upstream_backend(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        monkeypatch.setenv("OAUTH_UPSTREAM_IDP_BACKENDS", "azure,adfs")
        app = _make_app(backends=("BasicAuth",), device_route=True)  # no AzureAuth/ADFSAuth installed
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["methods"] == ["basic", "device"]

    async def test_adfs_enabled_when_both_configured(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        monkeypatch.setenv("OAUTH_UPSTREAM_IDP_BACKENDS", "adfs")
        app = _make_app(backends=("ADFSAuth",), device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["methods"] == ["device", "adfs"]

    async def test_device_disabled_without_route(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        monkeypatch.setenv("OAUTH_UPSTREAM_IDP_BACKENDS", "azure")
        app = _make_app(backends=("BasicAuth", "AzureAuth"), device_route=False)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["standaloneDevice"] is None
        assert body["methods"] == ["basic"]

    async def test_device_disabled_without_client_id(self, fake_dist, aiohttp_client):
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["standaloneDevice"] is None
        assert body["nativeDevice"] is None
        assert "device" not in body["methods"]

    async def test_offline_access_rejected_for_standalone_scope(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        monkeypatch.setenv("PARROT_AUTH_DEVICE_SCOPE", "read offline_access")
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["standaloneDevice"] is None

    async def test_offline_access_rejected_for_native_scope(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID", "native-client")
        monkeypatch.setenv("PARROT_AUTH_NATIVE_DEVICE_SCOPE", "read offline_access")
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["nativeDevice"] is None

    @pytest.mark.parametrize(("client_id", "published"), [("tenant:client~1", True), ("c" * 201, False)])
    async def test_client_id_rule_matches_the_sdk(
        self, fake_dist, aiohttp_client, monkeypatch, client_id, published
    ):
        monkeypatch.setenv("PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID", client_id)
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert (body["nativeDevice"] is not None) is published

    async def test_scope_is_normalised_and_defaulted(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        monkeypatch.setenv("PARROT_AUTH_DEVICE_SCOPE", "  read   profile read ")
        monkeypatch.setenv("PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID", "native-client")
        monkeypatch.setenv("PARROT_AUTH_NATIVE_DEVICE_SCOPE", "  read   read ")
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["standaloneDevice"]["scope"] == "read profile"
        assert body["nativeDevice"]["scope"] == "read"

    async def test_native_profile_published(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID", "native-client")
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["nativeDevice"] == {"clientId": "native-client", "scope": "default read"}
        assert body["standaloneDevice"] is None

    async def test_native_only_advertises_enabled_upstream_providers(self, fake_dist, aiohttp_client, monkeypatch):
        """Federated sign-in needs no standalone client; generic ``device`` stays standalone-only."""
        monkeypatch.setenv("PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID", "native-client")
        monkeypatch.setenv("OAUTH_UPSTREAM_IDP_BACKENDS", "azure,adfs")
        app = _make_app(backends=("BasicAuth", "AzureAuth"), device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["standaloneDevice"] is None
        assert body["methods"] == ["basic", "azure"]

    async def test_native_only_without_upstream_advertises_basic_only(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID", "native-client")
        app = _make_app(backends=("BasicAuth", "AzureAuth"), device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["methods"] == ["basic"]

    async def test_native_profile_disabled_on_insecure_base(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID", "native-client")
        monkeypatch.setenv("PARROT_AUTH_LOGIN_BASE", "http://ui.example.test")
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["nativeDevice"] is None
        assert body["standaloneDevice"] is None

    async def test_native_profile_disabled_without_route(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_NATIVE_DEVICE_CLIENT_ID", "native-client")
        app = _make_app(device_route=False)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["nativeDevice"] is None

    async def test_invalid_client_id_ignored(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "bad client id with spaces")
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["standaloneDevice"] is None


class TestLoginBase:
    async def test_local_login_advertised_when_spa_mounted(self, fake_dist, aiohttp_client):
        app = _make_app()
        serving.setup_auth_sdk(app)
        serving.setup_admin_ui(app, mount_root=False)
        body = await _get_config(aiohttp_client, app)
        assert body["hasLocalLogin"] is True

    async def test_https_login_base_normalised_to_origin(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        monkeypatch.setenv("PARROT_AUTH_LOGIN_BASE", "https://login.example.com/")
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["loginBase"] == "https://login.example.com"
        assert body["standaloneDevice"] is not None

    @pytest.mark.parametrize(
        "value",
        [
            "http://login.example.com",
            "https://user:pw@login.example.com",
            "https://login.example.com/login",
            "https://login.example.com/?next=/x",
            "https://login.example.com/#frag",
            "ftp://login.example.com",
            "login.example.com",
        ],
    )
    async def test_invalid_login_base_disables_standalone_device(self, fake_dist, aiohttp_client, monkeypatch, value):
        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        monkeypatch.setenv("PARROT_AUTH_LOGIN_BASE", value)
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["loginBase"] is None
        assert body["standaloneDevice"] is None
        assert "device" not in body["methods"]

    async def test_loopback_http_login_base_allowed(self, fake_dist, aiohttp_client, monkeypatch):
        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        monkeypatch.setenv("PARROT_AUTH_LOGIN_BASE", "http://localhost:8080")
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body["loginBase"] == "http://localhost:8080"
        assert body["standaloneDevice"] is not None

    async def test_unset_login_base_secure_only_for_secure_request(self, fake_dist, aiohttp_client, monkeypatch):
        """Unset base: the request's own origin must be HTTPS or loopback for C2.

        The test client connects over plain HTTP to 127.0.0.1 (loopback), so C2
        is enabled; a non-loopback plain-HTTP request must not enable it.
        """
        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        client = await aiohttp_client(app)

        loopback = await (await client.get("/sdk/auth/v1/config.json")).json()
        assert loopback["loginBase"] is None
        assert loopback["standaloneDevice"] is not None

        insecure = await (await client.get("/sdk/auth/v1/config.json", headers={"Host": "agents.example.com"})).json()
        assert insecure["standaloneDevice"] is None


class TestFailClosed:
    async def test_backend_probe_error_disables_only_that_capability(self, fake_dist, aiohttp_client, monkeypatch):
        class _Broken:
            @property
            def backends(self):
                raise RuntimeError("backend registry unavailable")

        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        monkeypatch.setenv("OAUTH_UPSTREAM_IDP_BACKENDS", "azure")
        app = _make_app(auth=_Broken(), device_route=True)
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)

        assert body["methods"] == ["device"]
        assert body["standaloneDevice"] is not None

    async def test_no_auth_handler_gives_empty_methods_without_error(self, fake_dist, aiohttp_client):
        app = web.Application()
        serving.setup_auth_sdk(app)
        body = await _get_config(aiohttp_client, app)
        assert body == {
            "methods": [],
            "loginBase": None,
            "hasLocalLogin": False,
            "standaloneDevice": None,
            "nativeDevice": None,
        }

    async def test_settings_read_per_request(self, fake_dist, aiohttp_client, monkeypatch):
        app = _make_app(device_route=True)
        serving.setup_auth_sdk(app)
        client = await aiohttp_client(app)

        before = await (await client.get("/sdk/auth/v1/config.json")).json()
        assert before["standaloneDevice"] is None

        monkeypatch.setenv("PARROT_AUTH_DEVICE_CLIENT_ID", "public-device-client")
        after = await (await client.get("/sdk/auth/v1/config.json")).json()
        assert after["standaloneDevice"] == {"clientId": "public-device-client", "scope": "default read"}
