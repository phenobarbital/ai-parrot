"""parrot login / logout and LoginStore (FEAT-774 M1)."""

import asyncio
import os
import time
from types import SimpleNamespace
from typing import Any, Dict, Optional

import pytest
from click.testing import CliRunner

from parrot.auth.oauth2 import device_code
from parrot.cli import cli
from parrot.cli import login as login_module
from parrot.cli.login import LoginExpired, LoginFileError, LoginRecord, LoginStore, login, logout, refresh_login


class _FakeResponse:
    """Minimal aiohttp response context manager for the in-memory fake AS."""

    def __init__(self, status: int, payload: Optional[Dict[str, Any]] = None) -> None:
        self.status = status
        self.payload = payload or {}

    async def __aenter__(self) -> "_FakeResponse":
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        return None

    async def json(self) -> Dict[str, Any]:
        """Return the configured JSON body."""
        return self.payload

    async def read(self) -> bytes:
        """Consume the configured body."""
        return b""


class _FakeAuthorizationServer:
    """In-memory authorization server exercised through the aiohttp session API."""

    def __init__(self) -> None:
        self.base_url = "https://auth.example.test"
        self.include_device_endpoint = True
        self.reject_client = False
        self.expected_client = "parrot-cli"
        self.expected_scope = "default read"
        self.granted_scope = "default read"
        self.reject_scope = False
        self.device_requests = 0
        self.polls = 0
        self.refreshes = 0
        self.revocations = 0
        self.fail_revocation = False

    def session_factory(self, **_kwargs) -> "_FakeSession":
        """Return a new session bound to this fake server."""
        return _FakeSession(self)

    def get(self, url: str, headers: Optional[Dict[str, str]] = None) -> _FakeResponse:
        """Handle discovery and userinfo requests."""
        if url.endswith("/.well-known/oauth-authorization-server"):
            metadata = {
                "token_endpoint": f"{self.base_url}/token",
                "userinfo_endpoint": f"{self.base_url}/userinfo",
                "revocation_endpoint": f"{self.base_url}/revoke",
            }
            if self.include_device_endpoint:
                metadata["device_authorization_endpoint"] = f"{self.base_url}/device"
            return _FakeResponse(200, metadata)
        if url == f"{self.base_url}/userinfo":
            assert headers == {"Authorization": "Bearer access-secret"}
            return _FakeResponse(200, {"sub": "1042", "email": "jlara@example.com"})
        raise AssertionError(f"unexpected GET {url}")

    def post(self, url: str, data: Dict[str, str]) -> _FakeResponse:
        """Handle device, token, refresh, and revocation requests."""
        if url == f"{self.base_url}/device":
            self.device_requests += 1
            assert data["client_id"] == self.expected_client
            assert data["scope"] == self.expected_scope
            assert data["code_challenge"]
            assert data["code_challenge_method"] == "S256"
            if self.reject_client:
                return _FakeResponse(400, {"error": "invalid_client"})
            if self.reject_scope:
                return _FakeResponse(400, {"error": "invalid_scope"})
            return _FakeResponse(
                200,
                {
                    "device_code": "device-secret",
                    "user_code": "ABCD-EFGH",
                    "verification_uri": f"{self.base_url}/verify",
                    "expires_in": 120,
                    "interval": 1,
                },
            )
        if url == f"{self.base_url}/token" and data["grant_type"] == "urn:ietf:params:oauth:grant-type:device_code":
            assert data["client_id"] == self.expected_client
            assert data["device_code"] == "device-secret"
            assert data["code_verifier"]
            self.polls += 1
            if self.polls <= 2:
                return _FakeResponse(400, {"error": "authorization_pending"})
            if self.polls == 3:
                return _FakeResponse(400, {"error": "slow_down"})
            return _FakeResponse(
                200,
                {
                    "access_token": "access-secret",
                    "refresh_token": "refresh-secret",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "scope": self.granted_scope,
                },
            )
        if url == f"{self.base_url}/token" and data["grant_type"] == "refresh_token":
            assert data == {"grant_type": "refresh_token", "refresh_token": "rt", "client_id": "parrot-cli"}
            self.refreshes += 1
            if self.refreshes == 1:
                return _FakeResponse(200, {"access_token": "new-at", "refresh_token": "new-rt", "expires_in": 7200})
            return _FakeResponse(400, {"error": "invalid_grant"})
        if url == f"{self.base_url}/revoke":
            assert data == {"token": "rt", "client_id": "parrot-cli"}
            self.revocations += 1
            return _FakeResponse(500 if self.fail_revocation else 200)
        raise AssertionError(f"unexpected POST {url}")


class _FakeSession:
    """Minimal aiohttp ClientSession bound to an in-memory fake AS."""

    def __init__(self, server: _FakeAuthorizationServer) -> None:
        self.server = server

    async def __aenter__(self) -> "_FakeSession":
        return self

    async def __aexit__(self, exc_type, exc, traceback) -> None:
        return None

    def get(self, url: str, headers: Optional[Dict[str, str]] = None) -> _FakeResponse:
        """Dispatch a GET to the fake server."""
        return self.server.get(url, headers)

    def post(self, url: str, data: Dict[str, str]) -> _FakeResponse:
        """Dispatch a POST to the fake server."""
        return self.server.post(url, data)


def _poll_without_wait(sleep):
    """Wrap the real polling engine with a no-delay asyncio facade."""

    async def poll(*args, **kwargs):
        original_asyncio = device_code.asyncio
        device_code.asyncio = SimpleNamespace(sleep=sleep)
        try:
            return await device_code.poll_device_token(*args, **kwargs)
        finally:
            device_code.asyncio = original_asyncio

    return poll


@pytest.fixture
def login_record() -> LoginRecord:
    """Return a complete login record with non-expired tokens."""
    return LoginRecord(
        server_url="http://parrot.test",
        access_token="at",
        refresh_token="rt",
        expires_at=time.time() + 3600,
        user_id="1042",
        email="jlara@example.com",
        tenant_id="troc",
        roles=["agents:use"],
        cache_key="k" * 43,
        issued_at=time.time(),
    )


def test_login_store_roundtrip_0600_and_lock(tmp_path, login_record):
    """LoginStore writes 0600 and rejects symlinks, loose modes, and wrong owners."""
    store = LoginStore(tmp_path / "nested" / "login.json")
    assert store.load_optional() is None

    store.save(login_record)

    assert store.path.stat().st_mode & 0o777 == 0o600
    assert store.lock_path.exists()
    assert store.lock_path.stat().st_mode & 0o777 == 0o600
    assert store.load_optional(expected_uid=os.getuid()) == login_record

    symlink_store = LoginStore(tmp_path / "linked-login.json")
    symlink_store.path.symlink_to(store.path)
    with pytest.raises(LoginFileError, match="opened safely"):
        symlink_store.load_optional()

    store.path.chmod(0o644)
    with pytest.raises(LoginFileError, match="group or other"):
        store.load_optional()
    store.path.chmod(0o600)

    with pytest.raises(LoginFileError, match="owned by uid"):
        store.load_optional(expected_uid=os.getuid() + 1)


@pytest.mark.parametrize(
    ("client_id", "scope_option", "expected_scope", "granted_scope", "reject_scope"),
    [
        pytest.param(None, None, "default read", "default read", False, id="default-scopes"),
        pytest.param("registered-client", "read", "read", "read", False, id="explicit-client-and-scope"),
        pytest.param(None, None, "default read", "default read", True, id="invalid-scope"),
        pytest.param(None, None, "default read", "read", False, id="reduced-grant"),
    ],
)
def test_login_device_grant_happy_path(
    monkeypatch,
    tmp_path,
    client_id: Optional[str],
    scope_option: Optional[str],
    expected_scope: str,
    granted_scope: str,
    reject_scope: bool,
) -> None:
    """Exercise device requests, PKCE polling, and persistence of granted scopes."""
    server = _FakeAuthorizationServer()
    if client_id is not None:
        server.expected_client = client_id
    server.expected_scope = expected_scope
    server.granted_scope = granted_scope
    server.reject_scope = reject_scope
    store = LoginStore(tmp_path / "login.json")
    args = ["--server", server.base_url, "--no-browser"]
    if scope_option is not None:
        args.extend(["--scopes", scope_option])

    async def no_wait(_delay: float) -> None:
        """Let the polling loop advance without waiting between requests."""
        return None

    monkeypatch.setattr(login_module.aiohttp, "ClientSession", server.session_factory)
    monkeypatch.setattr(login_module, "poll_device_token", _poll_without_wait(no_wait))
    result = CliRunner().invoke(
        login,
        args,
        env={"PARROT_LOGIN_FILE": str(store.path), "PARROT_CLI_CLIENT_ID": client_id},
    )

    assert server.device_requests == 1
    if reject_scope:
        assert result.exit_code == 2, result.output
        assert "invalid_scope" in result.output
        assert server.polls == 0
        assert not store.path.exists()
        return

    assert result.exit_code == 0, result.output
    assert server.polls == 4
    assert "ABCD-EFGH" in result.output
    saved = store.load_optional()
    assert saved is not None
    assert saved.client_id == server.expected_client
    assert saved.scopes == granted_scope.split()
    assert saved.user_id == "1042"
    assert saved.email == "jlara@example.com"
    assert saved.cache_key != "k" * 43
    assert saved.roles == []
    assert saved.tenant_id is None


def test_login_fails_loudly_without_device_endpoint(monkeypatch, tmp_path):
    """Missing device support and unregistered clients fail with command status 2."""
    server = _FakeAuthorizationServer()
    monkeypatch.setattr(login_module.aiohttp, "ClientSession", server.session_factory)
    server.include_device_endpoint = False
    missing_result = CliRunner().invoke(
        login,
        ["--server", server.base_url, "--no-browser"],
        env={"PARROT_LOGIN_FILE": str(tmp_path / "login.json")},
    )
    assert missing_result.exit_code == 2
    assert "device_authorization_endpoint" in missing_result.output

    server.include_device_endpoint = True
    server.reject_client = True
    client_result = CliRunner().invoke(
        login,
        ["--server", server.base_url, "--no-browser"],
        env={"PARROT_LOGIN_FILE": str(tmp_path / "login.json")},
    )
    assert client_result.exit_code == 2
    assert "parrot-cli public client" in client_result.output
    assert not (tmp_path / "login.json").exists()


async def test_refresh_login_rotation_and_invalid_grant(login_record):
    """Refresh accepts token rotation and maps invalid_grant to LoginExpired."""
    server = _FakeAuthorizationServer()
    record = login_record.model_copy(update={"server_url": server.base_url})
    session = _FakeSession(server)
    refreshed = await refresh_login(record, session)
    assert refreshed.access_token == "new-at"
    assert refreshed.refresh_token == "new-rt"
    assert refreshed.expires_at > time.time() + 7100
    with pytest.raises(LoginExpired, match="run `parrot login` again"):
        await refresh_login(record, session)


def test_logout_revokes_and_wipes(monkeypatch, tmp_path, login_record):
    """Logout attempts revocation and always removes the login and cache files."""
    server = _FakeAuthorizationServer()
    monkeypatch.setattr(login_module.aiohttp, "ClientSession", server.session_factory)

    def run() -> object:
        store = LoginStore(tmp_path / "login.json")
        store.save(login_record.model_copy(update={"server_url": server.base_url}))
        store.cache_path.write_text("encrypted-cache", encoding="utf-8")
        result = CliRunner().invoke(logout, env={"PARROT_LOGIN_FILE": str(store.path)})
        assert not store.path.exists()
        assert not store.cache_path.exists()
        return result

    first_result = run()
    assert first_result.exit_code == 0, first_result.output
    assert server.revocations == 1

    server.fail_revocation = True
    second_result = run()
    assert second_result.exit_code == 0, second_result.output
    assert server.revocations == 2


def test_cli_help_lists_connection_commands():
    """The top-level help exposes all six FEAT-774 lazy commands."""
    result = CliRunner().invoke(cli, ["--help"])

    assert result.exit_code == 0, result.output
    for command in ("login", "logout", "whoami", "connect", "connections", "disconnect"):
        assert command in result.output


# ── TASK-5084 (issue:73db45b2286a): insecure http server + discovery origin ──


@pytest.mark.parametrize(
    ("url", "insecure"),
    [
        ("http://parrot.example.com", True),
        ("http://10.0.0.5:5000", True),
        ("https://parrot.example.com", False),
        ("http://localhost:5000", False),
        ("http://127.0.0.1:5000", False),
        ("http://[::1]:5000", False),
    ],
)
def test_is_insecure_remote_http(url, insecure):
    """Only plaintext http:// to a non-loopback host counts as insecure."""
    assert login_module.is_insecure_remote_http(url) is insecure


def test_login_refuses_insecure_http_server(monkeypatch, tmp_path):
    """A non-loopback http:// --server exits 2 before any network call, unless explicitly allowed."""

    def no_session(**_kwargs):
        raise AssertionError("no network call may happen for a refused server")

    monkeypatch.setattr(login_module.aiohttp, "ClientSession", no_session)
    result = CliRunner().invoke(
        login,
        ["--server", "http://parrot.example.com", "--no-browser"],
        env={"PARROT_LOGIN_FILE": str(tmp_path / "login.json")},
    )
    assert result.exit_code == 2
    assert "--allow-insecure-http" in result.output
    assert not (tmp_path / "login.json").exists()


def test_login_allows_loopback_and_explicit_insecure_http(monkeypatch, tmp_path):
    """Loopback http is accepted silently; --allow-insecure-http accepts a remote http server with a warning."""
    server = _FakeAuthorizationServer()

    async def no_wait(_delay):
        return None

    monkeypatch.setattr(login_module.aiohttp, "ClientSession", server.session_factory)
    monkeypatch.setattr(login_module, "poll_device_token", _poll_without_wait(no_wait))
    server.base_url = "http://localhost:5000"
    loopback = CliRunner().invoke(
        login,
        ["--server", server.base_url, "--no-browser"],
        env={"PARROT_LOGIN_FILE": str(tmp_path / "a.json")},
    )
    assert loopback.exit_code == 0, loopback.output
    assert "Warning" not in loopback.output

    server.base_url = "http://parrot.example.com"
    server.polls = 0
    allowed = CliRunner().invoke(
        login,
        ["--server", server.base_url, "--no-browser", "--allow-insecure-http"],
        env={"PARROT_LOGIN_FILE": str(tmp_path / "b.json")},
    )
    assert allowed.exit_code == 0, allowed.output
    assert "plaintext http://" in allowed.output


def test_metadata_endpoint_must_share_server_origin():
    """Endpoints on the server origin pass; another host, scheme or port is rejected."""
    server = "https://auth.example.test"
    meta = {
        "token_endpoint": "https://auth.example.test:443/token",
        "userinfo_endpoint": "https://evil.example.test/userinfo",
        "revocation_endpoint": "http://auth.example.test/revoke",
        "device_authorization_endpoint": "https://auth.example.test:8443/device",
    }
    assert login_module.metadata_endpoint(meta, "token_endpoint", server) == meta["token_endpoint"]
    assert login_module.metadata_endpoint(meta, "missing_endpoint", server) is None
    for key in ("userinfo_endpoint", "revocation_endpoint", "device_authorization_endpoint"):
        with pytest.raises(device_code.DeviceCodeError) as excinfo:
            login_module.metadata_endpoint(meta, key, server)
        assert excinfo.value.code == "invalid_metadata"


class _CrossOriginServer(_FakeAuthorizationServer):
    """Fake AS whose metadata advertises a token endpoint on another origin."""

    def get(self, url: str, headers: Optional[Dict[str, str]] = None) -> _FakeResponse:
        """Return metadata with a foreign token endpoint."""
        if url.endswith("/.well-known/oauth-authorization-server"):
            return _FakeResponse(
                200,
                {
                    "device_authorization_endpoint": f"{self.base_url}/device",
                    "token_endpoint": "https://attacker.example.test/token",
                    "userinfo_endpoint": f"{self.base_url}/userinfo",
                },
            )
        return super().get(url, headers)


def test_login_rejects_cross_origin_token_endpoint(monkeypatch, tmp_path):
    """Login never polls a token endpoint outside the --server origin."""
    server = _CrossOriginServer()

    async def no_wait(_delay):
        return None

    monkeypatch.setattr(login_module.aiohttp, "ClientSession", server.session_factory)
    monkeypatch.setattr(login_module, "poll_device_token", _poll_without_wait(no_wait))
    result = CliRunner().invoke(
        login,
        ["--server", server.base_url, "--no-browser"],
        env={"PARROT_LOGIN_FILE": str(tmp_path / "login.json")},
    )
    assert result.exit_code == 2
    assert "token_endpoint" in result.output
    assert server.polls == 0
    assert not (tmp_path / "login.json").exists()


async def test_refresh_rejects_cross_origin_token_endpoint(login_record):
    """A refresh never sends the refresh token to a token endpoint on another origin."""
    server = _CrossOriginServer()
    record = login_record.model_copy(update={"server_url": server.base_url})
    with pytest.raises(device_code.DeviceCodeError) as excinfo:
        await refresh_login(record, _FakeSession(server))
    assert excinfo.value.code == "invalid_metadata"
    assert server.refreshes == 0
